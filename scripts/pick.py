"""'오늘 할 것'과 '강력추천' 고르기: 보상 방식(pay)·순서 점수(pick)·대상 조건(only)·강력추천(must)을 매긴다.
원문 확인이 끝난 이벤트만 대상으로 하며 토큰을 쓰지 않는다. 강력추천은 텔레그램 알림이 가는 유일한 조건이고, 받을 금액이 `worth.FLOOR`원 이상이어야 한다."""
from __future__ import annotations

import datetime as dt
import re

import worth
from base import DATA, load_json, now_kst
from wrapup import ended

FAR = 45      # 이보다 오래 남았거나 상시인 혜택은 '오늘 할 것'에 넣지 않음
SHOW = 30     # 이 점수 아래는 넣지 않음
PAY = [("나눠 받기", r"나눠|균등|비례|비율대로|배분|참여자가 늘면"), ("확정", r"누구나|전원|100% 당첨"),
       ("추첨", r"추첨|랜덤|럭키|뽑기|당첨"), ("순위", r"순위|상위 ?\d|리더보드|랭킹|\d위"), ("선착순", r"선착순|선착 ?\d|소진")]
POINT = {"확정": 30, "나눠 받기": 20, "선착순": 10, "추첨": 5, "순위": -20}
FREE = re.compile(r"무료|돈이 들지 않|비용(?:이|은)? ?(?:거의 )?(?:없|0)|거의 0원")
ONLY = re.compile(r"한 번도 .{0,12}(?:안|않|없)|휴면|신규 (?:회원|가입|이용)|처음 (?:가입|이용|거래)|첫 (?:이용|거래|가입)|(?:거래|이력)[^,.]{0,14}(?:없는|없고)|복귀")
# '적은 돈으로, 보상이 확실한' 것이 아닌 이벤트: 원금을 잃을 수 있거나, 돈이 묶이거나, 큰 금액을 거래·입금해야 함
RISKY = re.compile(r"손실 ?가능|손실은 내 돈|원금 ?비보장|원금 보장 아님|락업|묶임|순입금|현금화[^.]{0,8}안 ?(?:되|됨)")
BIG = re.compile(r"(?<![\d.])(?:[1-9]\d{2,}|[1-9],\d{3}|[1-9]\d,\d{3})만 ?원|\d ?억 ?원|(?<![\d,.])(?:[5-9],\d{3}|\d{2,3},\d{3}|\d{1,3}(?:,\d{3}){2,}) ?(?:USDT|USDC|USD|달러)[^.→·]{0,8}(?:이상|초과|거래|부터)")
CLUB = re.compile(r"VIP|제휴사|스트리머|리드 트레이더|초대|추천인|선착")


def pay_of(e: dict) -> str:
    """보상을 받는 방식. 과제가 여럿이면 정리본의 결론(가장 작은 과제) 기준."""
    s = e.get("strategy") or {}
    head = " ".join([e.get("title_ko") or e.get("title", ""), e.get("reward") or ""])
    if re.search(r"수수료 (?:0%|무료)", head):
        return "확정"
    t = f"{head} {s.get('summary') or ''}"
    return next((name for name, pat in PAY if re.search(pat, t)), "확정")


def plan(e: dict) -> str:
    """할 일과 드는 돈. 결론 문장은 '순입금 경쟁은 건너뛰기'처럼 하지 말라는 말이, 제목은 보상 총액이 섞이므로 보지 않는다."""
    return f"{e.get('how') or ''} {(e.get('strategy') or {}).get('capital') or ''}"


def risky(e: dict) -> bool:
    return bool(RISKY.search(f"{e.get('title_ko') or e.get('title', '')} {plan(e)}"))


def only_of(e: dict) -> bool:
    """신규·휴면 고객처럼 아무나 할 수 없는 이벤트인지."""
    if re.search(r"신규[·,/ ]+(?:복귀[·,/ ]+)?기존", e.get("eligibility") or ""):  # '신규·복귀·기존'은 누구나 되는 것
        return False
    return bool(ONLY.search(f"{e.get('title_ko') or ''} {e.get('eligibility') or ''}"))


def strong(e: dict) -> str:
    """강력추천이면 그 이유, 아니면 빈 문자열. 기존 회원 누구나 · 비용이 거의 없음 · 조건만 채우면 받음 · 받을 금액이 적혀 있음."""
    s, t = e.get("strategy") or {}, plan(e)
    reward = f"{e.get('title_ko') or e.get('title', '')} {e.get('reward') or ''}"
    if s.get("verdict") not in ("추천", "강력추천") or only_of(e) or CLUB.search(f"{reward} {e.get('eligibility') or ''} {t}") or risky(e) or BIG.search(t):
        return ""
    apr = [float(x) for x in re.findall(r"연 ?(\d+(?:\.\d+)?) ?%", reward)]
    if apr and max(apr) >= 8 and re.search(r"USDT|USDC|USD1|FDUSD|RLUSD", reward) and e.get("cat") in ("예치·Earn", "에어드롭·보유", "런치풀"):
        return f"달러 코인을 언제든 뺄 수 있게 맡기고 최대 연 {max(apr):g}%"
    sure = pay_of(e) == "확정" or (pay_of(e) == "나눠 받기" and re.search(r"1인당? ?(?:최대|최소|약|당)?\s?[\d$]", reward))
    return "누구나 · 비용 거의 없음 · 조건만 채우면 받음" if sure and FREE.search(f"{s.get('summary') or ''} {s.get('capital') or ''}") and re.search(r"\d", reward) else ""


def score(e: dict, today: dt.date) -> int:
    s = e.get("strategy") or {}
    left = (dt.date.fromisoformat(min(e["end"], e.get("reg_end") or e["end"])) - today).days
    t = " ".join([e.get("title_ko") or e.get("title", ""), s.get("summary") or "", s.get("capital") or ""])
    return ((100 if s.get("must") else 40 if s.get("verdict") == "추천" else 0) + POINT[pay_of(e)] + (15 if FREE.search(t) else 0)
            - (50 if only_of(e) else 0) - (40 if risky(e) else 0) - (30 if BIG.search(plan(e)) else 0)
            + (15 if left <= 3 else 8 if left <= 7 else 0) + (10 if e["ex"] in ("upbit", "bithumb", "coinone", "korbit", "gopax") else 0))


def floor(e: dict, why: str, won: dict) -> None:
    """강력추천을 매기거나 내린다. 어느 규칙으로 올라왔든 1인당 받을 금액이 하한보다 적거나 적혀 있지 않으면 '추천'까지만."""
    s = e["strategy"]
    own = [x for x in s.get("reasons") or [] if not x.startswith(("강력추천 기준 충족", "알림 기준"))]
    shared = pay_of(e) == "나눠 받기"
    n, say = worth.worth(e, won, shared)
    melts = shared and say.startswith("1인 최대")  # 상금을 나눠 받으면 '최대'는 참여자가 적을 때의 금액이라 하한을 넘는다고 볼 수 없음
    if n is not None and n >= worth.FLOOR and not melts:
        was = next((x.split(": ", 1)[-1].split(" · 1인 ")[0].split(" · 100만 원까지")[0] for x in s.get("reasons") or [] if x.startswith("강력추천 기준 충족")), "")
        s.update(must=True, verdict="강력추천", worth=say, reasons=[f"강력추천 기준 충족: {why or was} · {say}"] + own[:3])
    else:
        low = f"{say} — {worth.FLOOR:,}원보다 적어" if say and n < worth.FLOOR else f"{say}이지만 참여자가 늘면 줄어 {worth.FLOOR:,}원을 넘는다고 보기 어려워" if say else "1인당 받을 금액이 확인되지 않아"
        s.update(must=False, verdict="추천", reasons=own[:3] + [f"알림 기준: {low} 텔레그램으로는 알리지 않음"])


def mark(events: list) -> None:
    today, won = now_kst().date(), worth.rates()
    shut = {k for k, v in load_json(DATA / "ex_status.json", {}).items() if v.get("level") == "stop"}  # 거래가 멈춘 거래소
    for e in events:
        s = e.get("strategy") or {}
        for k in ("pay", "pick", "only"):
            e.pop(k, None)
        checked = e.get("curated") or s.get("api") or s.get("note") in ("ok", "more")
        near = bool(e.get("end")) and not ended(e) and (e.get("start") or "") <= today.isoformat() <= e["end"] <= (today + dt.timedelta(days=FAR)).isoformat()
        why = strong(e) if checked and near and s.get("note") != "more" and not e.get("kr") and e["ex"] not in shut else ""
        s.pop("worth", None)
        if why or s.get("must"):
            floor(e, why, won)
        if e.get("kr") or s.get("verdict") not in ("강력추천", "추천", "소액만") or not checked:
            continue
        e["pay"] = pay_of(e)
        if not near or e["ex"] in shut:
            continue
        if only_of(e):
            e["only"] = True
        p = score(e, today)
        if p >= SHOW:
            e["pick"] = p
