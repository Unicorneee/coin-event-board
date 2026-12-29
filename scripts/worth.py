"""1인당 받을 금액을 원화로 셈하기 — 강력추천(텔레그램 알림)의 최소 금액 판단용. 토큰을 쓰지 않는다.
시세는 업비트(안 되면 빗썸) 공개 시세를 12시간에 한 번 읽어 docs/data/rates.json에 둔다."""
from __future__ import annotations

import datetime as dt
import re

from base import DATA, http_get, load_json, now_kst, save_json

FLOOR = 5_000         # 이보다 적게 받는 이벤트는 알리지 않음 (사용자가 정한 값, 2026-12-29)
DEPOSIT = 1_000_000   # 예치 이벤트는 이만큼 맡겼을 때의 이자로 셈 (1인 한도가 더 작으면 한도로)
DOLLAR = 1_400        # 시세를 한 번도 못 읽었을 때만 쓰는 1달러 값
STABLE = r"USDT|USDC|USD1|FDUSD|RLUSD|USDG|USDGO|USD|달러"

NUM = r"\d[\d,]*(?:\.\d+)?"
MONEY = re.compile(rf"(?P<d>\$)?(?<![A-Za-z\d.,])(?P<a>{NUM})(?P<m>천|만|억)? ?(?:~ ?\$?{NUM}(?:천|만|억)? ?)?(?P<u>원|달러|P(?![A-Za-z])|[A-Z][A-Z0-9]{{1,9}}(?![A-Za-z0-9]))?")
# 받을 돈이 아닌 숫자: 거래·입금 조건, 한도, 이율의 기준 금액
COND = re.compile(r"^ ?(?:상당 ?|어치 ?)?(?:이상|이하|미만|초과|부터|까지|한도|마다|거래|매수|매도|구매|입금|예치|순입금|결제|투자|보유|전환|or more|or above)")
# 현금처럼 쓸 수 없는 보상
COUPON = re.compile(r"^ ?(?:상당(?:의)? ?)?(?:[가-힣]+ ){0,2}(?:포지션|체험금|수수료|할인|환급권|쿠폰)")
NOTCASH = re.compile(r"포지션 ?바우처|체험금|대출|이자 ?(?:면제|할인)")  # 보상 전체가 거래에만 쓰이는 이벤트
TOTAL = re.compile(r"총|전체|상금 ?풀|규모|합계 풀|\bpool\b|\btotal\b|\bshare\b|\bsplit\b", re.I)
SOME = re.compile(r"추첨|순위|상위|선착|\d위|\d+명|신규|복귀|휴면|초대|추천인|럭키|1위")
SHARED = re.compile(r"나눠|나눔|풀(?:을|에서|의)|균등|비례|비율|배분|똑같이")
EACH = re.compile(r"1인|인당|누구나|전원|\beach\b|\bper user\b", re.I)
MAXI = re.compile(r"최대|up to", re.I)


def refresh(get=http_get) -> None:
    """시세를 새로 읽는다. 둘 다 못 읽으면 지난 값을 그대로 둔다."""
    p, now = DATA / "rates.json", now_kst()
    old = load_json(p, {})
    if old.get("at") and now - dt.datetime.fromisoformat(old["at"]) < dt.timedelta(hours=12):
        return
    def upbit():
        return {r["market"][4:]: float(r["trade_price"]) for r in get("https://api.upbit.com/v1/ticker/all", params={"quote_currencies": "KRW"}).json() if r["market"].startswith("KRW-")}
    def bithumb():
        return {k: float(v["closing_price"]) for k, v in get("https://api.bithumb.com/public/ticker/ALL_KRW").json()["data"].items() if isinstance(v, dict)}
    for name, read in (("업비트", upbit), ("빗썸", bithumb)):
        try:
            won = read()
            if 500 < won.get("USDT", 0) < 5000:  # 엉뚱한 값이면 쓰지 않음
                save_json(p, {"at": now.isoformat(timespec="seconds"), "src": name, "won": {k: float(f"{v:.4g}") for k, v in sorted(won.items()) if v > 0}})
                return
        except Exception as e:  # noqa: BLE001 — 시세가 없어도 수집은 계속
            print(f"[시세] {name} 읽기 실패: {type(e).__name__}: {str(e)[:80]}")


def rates() -> dict:
    return load_json(DATA / "rates.json", {}).get("won") or {}


def price(unit: str, won: dict):
    if unit in ("원", "P"):
        return 1.0
    if re.fullmatch(STABLE, unit):
        return won.get("USDT") or DOLLAR
    return won.get(unit)


def each_of(text: str, won: dict, shared: bool = False, title: bool = False):
    """글에서 한 사람이 받을 금액 → (원, '최대'인지). 모르면 None.
    총상금·추첨·순위·거래 조건·수수료 쿠폰은 세지 않는다. 받을 금액이 여럿이면 가장 작은 것, '최대 얼마'만 있으면 그 금액.
    제목의 금액은 총상금일 때가 많아 '1인·최대·get'처럼 한 사람 몫이라는 말이 있을 때만 쓴다."""
    fixed, most, per, text = [], [], [], re.sub(r"(\d+)만 ?(\d)천 ?원", lambda m: f"{m[1]}{m[2]}000원", text or "")
    if NOTCASH.search(text):
        return None
    for seg in re.split(r"\s*[·+();→]\s*|, |—|\n", re.sub(r"1 ?P ?= ?1 ?원\S*", "", text)):
        for m in MONEY.finditer(seg):
            before, after = seg[:m.start()], seg[m.end():]
            unit = m["u"] or ("달러" if m["d"] else "")
            if not unit or COND.match(after) or COUPON.match(after) or re.search(r"연 ?$", before) or re.search(r"\d위 밖", seg):
                continue
            each = bool(EACH.search(seg))
            if (not each and (TOTAL.search(seg) or SHARED.search(seg))) or SOME.search(re.sub(r"1인", "", seg)):
                continue
            if title and not each and not MAXI.search(before) and not re.search(r"\b(?:get|earn|receive|claim) (?:a |an )?\$?$", before, re.I):
                continue
            p = price(unit, won)
            if p is None:
                return None  # 시세를 모르는 코인이 섞여 있으면 짐작하지 않음
            v = float(m["a"].replace(",", "")) * {"천": 1e3, "만": 1e4, "억": 1e8}.get(m["m"], 1) * p
            if not v:
                continue
            row = (v, bool(MAXI.search(before)))
            (per if each else most if row[1] else fixed).append(row)
    if per:
        return min(per)
    if shared:
        return None  # 나눠 받는 이벤트는 1인당 금액이 따로 적혀 있어야 함
    return min(fixed) if fixed else max(most) if most else None


def interest(e: dict, reward: str, won: dict):
    """예치 이벤트: 100만 원(1인 한도가 더 작으면 한도)을 끝날 때까지 맡겼을 때의 이자 → (원, '최대'인지)."""
    apr = [float(x) for x in re.findall(r"연 ?(\d+(?:\.\d+)?) ?%", reward)]
    if not apr or not e.get("end"):
        return None
    seed = float(DEPOSIT)
    for a, k, u in re.findall(rf"({NUM})(만)? ?([A-Z][A-Z0-9]+|달러|원) ?(?:까지|한도)", f"{reward} {e.get('how') or ''}") + re.findall(rf"한도 ?({NUM})(만)? ?([A-Z][A-Z0-9]+|달러|원)", reward):
        p = price(u.strip(), won)
        if p is None:
            return None
        seed = min(seed, float(a.replace(",", "")) * (1e4 if k else 1) * p)
    a = max(e.get("start") or "", (e.get("addedAt") or "")[:10]) or now_kst().date().isoformat()  # 날마다 줄지 않게 처음 본 날부터 셈
    days = max((dt.date.fromisoformat(e["end"]) - dt.date.fromisoformat(a)).days, 0)
    return seed * max(apr) / 100 * days / 365, True


def worth(e: dict, won: dict, shared: bool = False):
    """(원, 화면에 적을 말). 금액을 모르면 (None, '')."""
    title, reward = e.get("title_ko") or e.get("title", ""), e.get("reward") or ""
    if e.get("cat") in ("예치·Earn", "에어드롭·보유", "런치풀") and re.search(r"연 ?\d", f"{title} {reward}"):
        r, head = interest(e, f"{title} {reward}", won), "100만 원까지 맡겼을 때 이자"
    else:
        r, head = each_of(reward, won, shared) or each_of(title, won, shared, title=True), "1인"
    if not r:
        return None, ""
    n = round(r[0], -2) if r[0] >= 10_000 else round(r[0], -1)
    return r[0], f"{head} {'최대 ' if r[1] else ''}약 {n:,.0f}원"
