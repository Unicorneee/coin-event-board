"""해가 바뀌는 때의 날짜, 알림 전송 실패, 강력추천 표시 되돌리기 — 네트워크 없이."""
import json, os, tempfile
from pathlib import Path
from harness import C
import alerts, requests


def end_of(text, posted):
    e = {"ex": "upbit", "title": "이벤트", "posted": posted}
    C.fill_period(e, text)
    return e.get("start"), e.get("end")


# 연도 없는 국문 날짜는 공지일에 가까운 해로 본다
assert end_of("이벤트 기간: 1월 2일 ~ 1월 9일", "2026-12-30") == ("2027-01-02", "2027-01-09")
assert end_of("이벤트 기간: 12월 20일 ~ 1월 9일", "2027-01-03") == ("2026-12-20", "2027-01-09")
assert end_of("이벤트 기간: 12월 28일 ~ 12월 31일", "2027-01-03") == ("2026-12-28", "2026-12-31")
assert end_of("이벤트 기간: 12월 20일 ~ 2027년 1월 9일", "2027-01-03") == ("2026-12-20", "2027-01-09")
assert end_of("이벤트 기간: 12월 20일 ~ 1월 9일", "") == ("2026-12-20", "2027-01-09")
assert end_of("이벤트 기간: 2월 29일 ~ 3월 5일", "2027-02-20")[1] in (None, "", "2028-03-05")  # 없는 날짜에 멈추지 않음

# 텔레그램 전송이 실패하면 '보냄'으로 적지 않고 다음 회차에 다시 보낸다
alerts.STATE_FILE = Path(tempfile.mkdtemp()) / "s.json"
alerts.STATE_FILE.write_text('{"new": [], "d1": [], "d1_day": ""}', encoding="utf-8")
os.environ.update(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
state = lambda: json.loads(alerts.STATE_FILE.read_text(encoding="utf-8"))
must = {"must": True, "verdict": "강력추천"}
evs = [{"id": "a", "ex": "okx", "title": "A", "url": "u", "end": "2099-01-01", "strategy": must}, {"id": "b", "ex": "okx", "title": "B", "url": "u", "end": "2026-12-26", "strategy": must}]


class Res:
    text = ""
    def __init__(self, code): self.status_code = code


def cut(*a, **k):
    raise requests.ConnectionError("끊김")


for bad in (lambda *a, **k: Res(429), cut):
    alerts.notify(evs, [], post=bad)
    assert state() == {"new": [], "d1": [], "d1_day": ""}, state()
assert len(alerts.notify(evs, [], post=lambda *a, **k: Res(200))) == 2
assert state() == {"new": ["a", "b"], "d1": ["b"], "d1_day": "2026-12-25"} and alerts.notify(evs, [], post=lambda *a, **k: Res(200)) == []

# 수동 정리본: 강력추천 근거 줄이 쌓이지 않고, 끝나면 표시가 내려간다
old = "강력추천 기준 충족: 무자본 퀴즈"
c = [{"id": "q", "ex": "binance", "title": "Word of the Day quiz", "cat": "퀴즈·출석", "url": "u", "curated": True, "end": "2026-12-20", "strategy": {"verdict": "강력추천", "must": True, "reasons": [old, old, "원금 없음"]}}]
C._settle_curated(c)
assert c[0]["strategy"] == {"verdict": "추천", "must": False, "reasons": ["원금 없음"]}, c
c[0].update(end="2099-01-01", reward="Answer and get 1 USDT", strategy={"verdict": "추천", "reasons": [old, old, "원금 없음"]})
for _ in range(2):
    C._settle_curated(c)
r = c[0]["strategy"]
assert r["must"] and len(r["reasons"]) == 2 and r["reasons"][1] == "원금 없음", r
print("연말·알림·강력추천 표시 통과")
