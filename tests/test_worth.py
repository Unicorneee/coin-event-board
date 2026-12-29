"""강력추천(텔레그램 알림)의 최소 금액 5,000원 — 원화 환산, 셈하지 않을 금액, 올리고 내리기, 시세 읽기 (네트워크 없이)."""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pick
import worth

W = {"USDT": 1500.0, "BNB": 1_000_000.0}
each = lambda t, **k: (worth.each_of(t, W, **k) or (None,))[0]
# 1) 원화 환산과 셈하는 금액
for text, won in {"1인 5,000원 지급": 5000, "누구나 5천 원": 5000, "1만 5천 원 지급": 15000, "총 25,000 USDC 균등 배분 · 1인 최대 1.71 USDC": 2565, "총 14 BNB(퀴즈 4 BNB 균등 + 거래 조건 10 BNB, 1인 최대 0.01 BNB)": 10000,
                  "최소 5,000원 상당 가상자산 + 추첨 1명 1 ETH": 5000, "10만 원 이상 매수하면 3,000원 지급": 3000, "등록 $4 · 출석 10~50 USDT": 6000, "최대 30,000P (1P = 1원으로 교환)": 30000, "Get 5 USDT": 7500}.items():
    assert each(text) == won, (text, each(text))
# 2) 받을 금액으로 보지 않는 것: 총상금, 추첨·순위·선착순, 거래 조건, 거래에만 쓰는 쿠폰, 시세를 모르는 코인
for text in ("총 14 BNB", "총 20,000 USDT를 예치 비율로 배분", "추첨 100명 50 USDT", "상위 30명 100 USDT", "선착순 500명 10 USDT", "10만 원 이상 거래", "수수료 무료 · 5 USDT 수수료 쿠폰", "1인 최대 10,000 USDT (선물 그리드 봇용 포지션 바우처)", "1인 100 ZZZ", "거래 수수료 0원", "1,000,000 USDC 풀을 나눔", ""):
    assert each(text) is None, (text, each(text))
assert each("NBA 예측, 30,000 USDT", title=True) is None and each("퀴즈 — 최대 5 USDC", title=True) == 7500 and each("100 USDT", shared=True) is None

# 3) 어느 규칙으로 올라왔든 5,000원보다 적거나 금액을 모르면 추천까지만, 시세에 따라 다시 오르내려도 이유 줄이 쌓이지 않는다
worth.rates = pick.worth.rates = lambda: W
today = pick.now_kst().date()
d = lambda n: (today + dt.timedelta(days=n)).isoformat()


def ev(reward, end=5, must=False, cat="기타", title="인증", **k):
    return {"id": "x", "ex": "coinone", "title": title, "title_ko": title, "url": "u", "cat": cat, "reward": reward, "eligibility": "본인확인을 마친 회원", "how": "신청", "start": d(-1), "end": d(end),
            "strategy": {"verdict": "강력추천" if must else "추천", "must": must, "summary": "비용이 거의 없음", "capital": "무료", "note": "ok", "reasons": (["강력추천 기준 충족: 무자본 퀴즈"] if must else []) + ["근거"]}, **k}


def run(e):
    pick.mark([e])
    pick.mark([e])
    return e["strategy"]


s = run(ev("1인 최대 1.71 USDC"))
assert not s["must"] and s["verdict"] == "추천" and s["reasons"] == ["근거", "알림 기준: 1인 최대 약 2,560원 — 5,000원보다 적어 텔레그램으로는 알리지 않음"] and "worth" not in s, s
s = run(ev("총 14 BNB 나눠 받기 · 1인 최대 0.01 BNB"))
assert not s["must"] and "참여자가 늘면 줄어" in s["reasons"][-1], s  # 나눠 받는 상금의 '최대'는 장담할 수 없음
assert run(ev("총 1,000 USDC 균등 배분 · 1인 최소 4 USDC"))["must"]
s = run(ev("1인 최대 4 USDC"))
assert s["must"] and s["worth"] == "1인 최대 약 6,000원" and len(s["reasons"]) == 2 and s["reasons"][0].endswith("받음 · 1인 최대 약 6,000원"), s
s = run(ev("1인 5,000원"))
assert s["must"], s  # 딱 5,000원은 알림
assert not run(ev("1 USDT", must=True))["must"] and not run(ev("퀴즈 정답자 보상", must=True))["must"]
s = run(ev("5 USDT", must=True, note="무자본"))
assert s["must"] and s["reasons"] == [f"강력추천 기준 충족: {pick.strong(ev('5 USDT'))} · 1인 약 7,500원", "근거"], s

# 4) 예치는 100만 원(1인 한도가 더 작으면 한도)을 끝날 때까지 맡겼을 때의 이자로 본다
dep = lambda r, end: run(ev(r, end, cat="예치·Earn", title="USDT 자유 예치"))
assert dep("최대 연 9% (USDT)", 30)["must"] and not dep("최대 연 9% (USDT)", 5)["must"] and not dep("100 USDT까지 연 9%", 40)["must"]

# 5) 시세: 업비트가 막히면 빗썸, 둘 다 막히면 지난 값을 둔다. 12시간 안에는 다시 읽지 않는다
worth.DATA = Path(tempfile.mkdtemp())
R = lambda x: type("R", (), {"json": lambda s: x})()
calls = []


def get(u, **k):
    calls.append(u)
    if "upbit" in u:
        raise ConnectionError("막힘")
    return R({"data": {"USDT": {"closing_price": "1450"}, "BNB": {"closing_price": "1234567"}, "date": "1"}})


worth.refresh(get)
f = lambda: json.loads((worth.DATA / "rates.json").read_text(encoding="utf-8"))
assert f()["src"] == "빗썸" and f()["won"] == {"BNB": 1235000.0, "USDT": 1450.0} and len(calls) == 2, f()
worth.refresh(get)
assert len(calls) == 2
(worth.DATA / "rates.json").write_text(json.dumps({**f(), "at": "2026-01-01T00:00:00+09:00"}), encoding="utf-8")
worth.refresh(lambda u, **k: R([{"market": "KRW-USDT", "trade_price": 1}] if "upbit" in u else {"data": {}}))  # 엉뚱한 값
assert f()["at"].startswith("2026-01-01")
worth.refresh(lambda u, **k: R([{"market": "KRW-USDT", "trade_price": 1460}, {"market": "BTC-ETH", "trade_price": 1}]))
assert f()["src"] == "업비트" and f()["won"] == {"USDT": 1460.0}
print("알림 최소 금액·원화 환산 통과")
