"""공지 정리 누락 알림 — 네트워크 없이."""
import datetime as dt, json, os, tempfile
from pathlib import Path
from harness import C
import alerts

at = lambda s: dt.datetime.fromisoformat(f"2026-12-{s}:00+09:00")
ev = [{"id": "a", "ex": "okx", "title": "RLUSD", "end": "2027-01-28", "wait_from": "2026-12-28T12:08:27+09:00"},
      {"id": "b", "ex": "upbit", "title": "ICNT", "end": "2027-01-01", "wait_from": "2026-12-28T21:00:00+09:00"}]
q = {"notes": [{"id": "a"}, {"id": "b"}]}
old, ok = {"at": "2026-12-25T20:46:51+09:00"}, {"at": "2026-12-28T20:49:00+09:00"}
f = lambda now, r=old, queue=q: alerts.tidy_missed(ev, queue, r, at(now))
assert f("28T21:29") == ("", "")                                    # 아직 기다리는 중
day, text = f("28T21:31")
assert day == "2026-12-28" and "RLUSD" in text and "ICNT" not in text  # 예정 시각 뒤에 들어온 공지는 세지 않음
assert f("29T08:00")[0] == "2026-12-28"                             # 아이맥이 꺼져 있었으면 다음 날에라도
assert f("28T21:31", ok) == ("", "") and f("28T21:31", old, {}) == ("", "")  # 정리했거나 할 일이 없던 날

# notify: 하루 한 번만, 전송 실패면 다음 회차에 다시
tmp = Path(tempfile.mkdtemp())
for n in ("STATE_FILE", "QUEUE_FILE", "STATUS_FILE"):
    setattr(C, n, tmp / getattr(C, n).name)
C.STATE_FILE.write_text(json.dumps({"new": [], "d1": [], "d1_day": "2026-12-28"}))
C.QUEUE_FILE.write_text(json.dumps(q)); C.STATUS_FILE.write_text(json.dumps({"reader": old}))
os.environ.update(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
C.now_kst = lambda: at("28T21:45")
sent, good = [], [False]
C.tg_send = lambda m, **k: sent.append(m) or good[0]
C.notify(ev, []); good[0] = True; C.notify(ev, []); C.notify(ev, [])
assert len(sent) == 2 and "공지 정리 누락" in sent[1], sent
print("공지 정리 누락 알림 통과")
