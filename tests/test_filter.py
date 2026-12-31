"""이벤트 제목 거르기·끝난 이벤트 판단 — 네트워크 없이."""
import datetime as dt, json
from pathlib import Path
from harness import C
import audit, pick, words, wrapup

yes = ["총 10,236,480 HAEDAL 경품! 해달프로토콜(HAEDAL) KRW 마켓 추가 기념 거래 미션 & TOP 트레이딩 이벤트", "닐리온(NIL) 원화 마켓 추가 기념 이벤트", "보안 강화 챌린지: OTP 등록하고 쿠폰 받아가세요",
       "New Spot Trading Pairs: Trade to Share 50,000 USDT", "Earn Up to 8% APR", "Lucky Draw: Win an iPhone"]
no = ["닐리온(NIL) 원화 마켓 추가 안내", "신규 거래지원 안내", "보안 보이스피싱 주의 안내", "Withdrawal Fee Schedule Notice", "Learn About Web3 Wallet", "Notice of April Service Hours", "Shareholder Token Conversion Notice",
      "총 80,000 LIT 경품 받아가세요! (이벤트 종료)", "New Listing: ABC"]
assert [t for t in yes if not words.is_event(t)] == [] and [t for t in no if words.is_event(t)] == []

at = lambda s: dt.datetime.fromisoformat(s + "+09:00")
C.now_kst = lambda: at("2026-12-29T13:00:00"); pick.now_kst = C.now_kst
ev = lambda p, **k: {"id": "a", "ex": "bitget", "title": "T", "url": "u", "start": "2026-12-22", "end": "2026-12-29", "period_kst": f"2026-12-22 01:00 ~ {p} (KST)", "reward": "전원 5 USDT",
                     "strategy": {"verdict": "추천", "note": "ok", "summary": "무료", "reasons": []}, **k}
done, live = ev("2026-12-29 12:59"), ev("2026-12-29 13:01")
assert wrapup.ended(done) and not wrapup.ended(live) and wrapup.ended(ev("2027-01-05 09:00", end="2027-01-05", closed="2026-12-29"))
pick.mark([done, live]); assert "pick" not in done and "pick" in live
r = audit.run([done, live], {"sources": {}}, {}, "2026-12-29T13:00:00+09:00"); assert r["live"] == 1, r

# 거래소가 제목을 '(이벤트 종료)'로 바꾸면 기간이 남아 있어도 끝난 것으로 본다
o = ev("2027-01-05 09:00", end="2027-01-05", ex="upbit", url="https://upbit.com/service_center/notice?id=1", title="총 100 A 경품 받아가세요!")
st = {"sources": {}}
C._gather({"upbit": lambda: [{"ex": "upbit", "title": o["title"] + " (이벤트 종료)", "url": o["url"], "posted": "2026-12-22"}, {"ex": "upbit", "title": "입출금 중단 안내", "url": "https://upbit.com/service_center/notice?id=2"}]}, [o], {o["url"]: o}, {}, {}, st)
assert st["sources"]["upbit"]["out"] == ["입출금 중단 안내"]  # 끝난 이벤트는 '이벤트가 아니라고 본 제목'에 넣지 않는다
assert o["closed"] == "2026-12-29" and o["end"] == "2026-12-29"
assert pick.only_of({"eligibility": "카드 구매를 한 번도 안 한 회원"})
print("제목 거르기·종료 판단 통과")

# 업비트 비용을 해외 요율로 계산한 정리본은 돌려보낸다
import notes
src = {"id": "x", "ex": "upbit", "title": "T", "text": "1,000만 원 거래 100 A", "key": "k"}
n = {"title": "업비트 거래 미션", "reward": "100 A", "who": "회원", "how": "거래", "summary": "소액만 해 볼 만함", "verdict": "소액만", "why": ["보상이 있음"], "risks": [], "capital": "약 1,000만 원 × {} 가정"}
say = lambda f: [x for x in notes.check(src, {**n, "capital": n["capital"].format(f)}) if "업비트" in x]
assert say("0.1%") and not say("0.05%")
assert not pick.only_of({"eligibility": "선물 이용 가능 회원(신규·복귀·기존)"}) and pick.only_of({"eligibility": "휴면 고객"})
