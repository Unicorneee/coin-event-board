"""한국 이용 조건(korea.py)과 '오늘 할 것'(pick.py) — 네트워크 없이."""
import datetime as dt, json, os, tempfile
from pathlib import Path
from harness import C
import audit, korea, pick

d = lambda n: (C.now_kst() + dt.timedelta(days=n)).strftime("%Y-%m-%d")


def ev(id, ex="bitget", verdict="소액만", end=5, note="ok", title="Event", st=None, **k):
    return {"id": id, "ex": ex, "title": title, "url": f"https://x/{id}", "cat": "기타", "posted": d(-1), "start": d(-1), "end": None if end is None else d(end), "src": "공식 공지",
            "addedAt": C.now_kst().isoformat(timespec="seconds"), "nkey": "k", "ntext": "원문 " * 40, **k,
            "strategy": {"verdict": verdict, "must": False, "summary": "요약", "note": note, "rule": note == "wait", **(st or {})}}


# 1) 표시: 게이트는 전부, OKX는 파생상품·P2P만. 제한이 풀리면 표시도 사라진다
a = [ev("g1", "gate"), ev("o1", "okx", title="Futures grid bot carnival"), ev("o2", "okx", title="Onchain Earn USDT reward"), ev("o3", "okx", title="Year Finale — 현물·파생 리더보드"), ev("b1")]
korea.mark(a)
assert [bool(e.get("kr")) for e in a] == [True, True, False, False, False]
a[0]["ex"] = "bitget"
korea.mark(a)
assert "kr" not in a[0]

# 2) 정리 대기열·한글 제목·본문 읽기에서 빠진다
tmp = Path(tempfile.mkdtemp())
for n in ("QUEUE_FILE", "BODIES_FILE", "STATE_FILE"):
    setattr(C, n, tmp / getattr(C, n).name)
C.DATA = tmp
(tmp / "notes.json").write_text("{}", encoding="utf-8")
L = [ev("g1", "gate", note=None, url="https://www.gate.com/announcements/article/1", src="공식 API (Gate 공지)"), ev("b1", note=None)]
korea.mark(L)
C.apply_notes(L)
C.write_fetch_queue(L)
q = json.loads(C.QUEUE_FILE.read_text(encoding="utf-8"))
assert [i["id"] for i in q["notes"]] == ["b1"] and not q["titles"] and C.gate_need(L) == [] and L[0]["strategy"]["note"] != "wait"

# 3) 강력추천이어도 알리지 않는다
os.environ.update(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
C.STATE_FILE.write_text(json.dumps({"new": [], "d1": [], "d1_day": ""}), encoding="utf-8")
sent = []
C.tg_send = lambda m, **k: sent.append(m) or True
M = [ev("g9", "gate", "강력추천", 1, st={"must": True}), ev("b9", "bitget", "강력추천", st={"must": True}, title="비트겟 행사")]
korea.mark(M)
C.notify(M, [])
assert len(sent) == 1 and "비트겟 행사" in sent[0] and "x/g9" not in sent[0], sent

# 4) 자동 점검: 숨긴 이벤트와 게이트 수집 실패는 문제로 세지 않는다
r = audit.run([ev("g1", "gate", note="wait", kr="x"), ev("b1")], {"sources": {"gate": {"ok": False, "error": "x", "fails": 9}, "okx": {"ok": True, "seen": 5}}}, {}, C.now_kst().isoformat(timespec="seconds"))
assert r["ok"] and r["live"] == 1 and r["hidden"] == 1, r

# 5) 오늘 할 것: 원문 확인이 끝난 추천·소액만 가운데 곧 끝나는 것. 휴면·신규 전용은 뒤로, 순위 보상·상시·시작 전은 제외
p = [ev("1", "coinone", "추천", 3, reward="총 100 균등 배분", st={"summary": "무료 퀴즈"}), ev("2", reward="상위 10명 순위 보상"), ev("3", verdict="추천", note="wait"), ev("4", "gate", "추천", kr="x"),
     ev("5", "okx", "추천", 300), ev("6", "bithumb", "추천", eligibility="최근 1년간 거래가 없고 휴면인 고객"), ev("7", verdict="비추천"), ev("8", "coinone", "추천", None), ev("9", verdict="추천", start=d(2))]
pick.mark(p)
got = {e["id"]: e.get("pick") for e in p}
assert got["1"] > got["6"] and all(got[i] is None for i in "2345789"), got
pay = lambda t, r="", s="": pick.pay_of({"title_ko": t, "reward": r, "strategy": {"summary": s}})
assert [pay("5천 원 거래하면 전원 보상", "순위 보상도 있음"), pay("랭킹전", "순위별 상금", "수수료 무료 바우처를 먼저"), pay("퀴즈 추첨"), pay("USDC 인증", "균등 배분"), pay("쿠폰", "선착순 500명"),
        pay("전 종목 거래", "거래 수수료 0%"), pay("USDT 예치", "보너스 연 6%", "보너스는 참여자가 늘면 줄어듦")] == ["확정", "순위", "추첨", "나눠 받기", "선착순", "확정", "나눠 받기"]
print("한국 이용 조건·오늘 할 것 통과")
