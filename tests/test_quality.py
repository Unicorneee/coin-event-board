"""걸러야 할 공지, 새로 읽는 날짜 형식, 강력추천·오늘 할 것 고르기, 알림 글, 화면 버전 — 네트워크 없이 (2026-12-29 점검에서 나온 것)."""
import datetime as dt, json, os, requests, tempfile
from pathlib import Path
from harness import C
import alerts, analyze as AZ, dev, pick, words as W

# 1) 이벤트가 아닌 것: 혜택이 끝난다는 안내, 이벤트를 다룬 세금·소송 기사
assert not W.is_event("[Important] Notice on the Discontinuation of Bitget Card (Asia Pacific users) Cashback")
assert W.is_event("Bitget Wallet Card: Unwrap an Extra 10% Cashback")
assert not W.is_news_event("[단독] 빗썸, ‘이벤트 보상’ 과세 잇단 패소에 항소장 제출")
assert W.is_news_event("빗썸, API 거래 수수료 무료 이벤트") and W.is_news_event("디지털엑스, RWA 섹션 출시 기념 금 토큰 지급 이벤트")

# 2) 날짜: '28 Dec 2026 00:00 UTC to …'(연도 오타 포함), 신청 기간이 먼저 적힌 국문 공지
k = AZ.kst_period("Campaign period: 28 Dec 2026 00:00 UTC to 28 Jan 2026 00:00 UTC How it works")
assert k.startswith("2026-12-28 09:00 ~ 2027-01-28 09:00 (KST)") and "오타" in k, k
ko = "이벤트 안내입니다. 참여 신청 기간 : 2026-12-01(화) 16:00:00 ~ {} 이벤트 기간 : 2026-12-01(화) 16:00:00 ~ 2027-01-19(화) 15:59:59 자세한 내용은 아래를 봐 주세요"
assert AZ.kst_period(ko.format("2027-01-09(토) 12:59:59")).startswith("2026-12-01 16:00 ~ 2027-01-19 15:59")  # 신청이 먼저 끝나도 이벤트는 계속
assert AZ.kst_period(ko.format("2027-01-19(화) 12:59:59")).startswith("2026-12-01 16:00 ~ 2027-01-19 12:59")  # 같은 날이면 먼저 닫히는 시각

# 3) 유형·큰 금액 조건
assert W.classify("[Announcement] RLUSD yield boost campaign, earn up to 8%") == "예치·Earn"
r = AZ.build_strategy({"title": "RLUSD yield boost campaign, earn up to 8%", "cat": "예치·Earn", "ex": "okx", "end": "2099-01-01"},
                      "Users who complete a net deposit of at least 100,000 USD equivalent can earn up to 8% APY on eligible RLUSD balances.")
assert r["verdict"] == "비추천" and not r["must"], r

# 4) 지난 회차의 한글 제목 이어 쓰기
P = [("Candybomb Carnival (Episode 25): Trade to share 110,000 USDT", "캔디봄 카니발 25회 — 거래하고 11만 USDT 나눠 받기")]
assert W.next_title("Candybomb Carnival (Episode 26): Trade to share 110,000 USDT", P) == "캔디봄 카니발 26회 — 거래하고 11만 USDT 나눠 받기"
assert W.next_title("Candybomb Carnival (Episode 26): Trade to share 90,000 USDT", P) == ""  # 금액이 다르면 쓰지 않음

# 5) 강력추천: 누구나 · 비용 거의 없음 · 받을 금액이 적힘. 큰돈·손실·신규 전용·추첨은 아님
d = lambda n: (C.now_kst() + dt.timedelta(days=n)).strftime("%Y-%m-%d")
pick.DATA = Path(tempfile.mkdtemp())


def ev(id, title, reward, who="본인확인을 마친 회원", how="신청", cap="수수료가 거의 없음", s="비용이 거의 없음", v="추천", note="ok", ex="coinone", **k):
    return {"id": id, "ex": ex, "title": title, "title_ko": title, "url": f"https://x/{id}", "cat": "기타", "reward": reward, "eligibility": who, "how": how, "start": d(-1), "end": d(5),
            "strategy": {"verdict": v, "must": False, "summary": s, "capital": cap, "note": note, "reasons": ["근거"]}, **k}


L = [ev("yes", "USDC 10만 원 매수 인증", "총 25,000 USDC 균등 배분 · 1인 최대 5 USDC"), ev("pool", "퀴즈", "총 14 BNB 나눠 받기"), ev("new", "가입 미션", "1만 원", who="신규 회원만"),
     ev("lot", "무료 퀴즈", "추첨 100명 5 USDT"), ev("big", "거래 인증", "1인 5 USDC", how="1,000만 원 이상 거래"), ev("loss", "AI 전략 체험", "1인 5 USDT", cap="무료지만 투입 100 USDT(손실 가능)"),
     ev("wait", "USDC 인증", "1인 5 USDC", note="wait"), ev("dep", "USDT 자유 예치 최대 연 9%", "최대 연 9% (USDT)", cat="예치·Earn", s="언제든 뺄 수 있음", cap="예치금", end=d(30)),
     ev("lock", "USDT 락업 예치 최대 연 9%", "최대 연 9% (USDT)", cat="예치·Earn")]
pick.mark(L)
assert [e["id"] for e in L if e["strategy"]["must"]] == ["yes", "dep"], [(e["id"], e["strategy"]) for e in L]
assert L[0]["strategy"]["verdict"] == "강력추천" and L[0]["strategy"]["reasons"][0].startswith("강력추천 기준 충족") and L[0]["pick"] > 100
assert L[2]["only"] and "only" not in L[0]
assert all((L[1]["pick"]) > (e.get("pick") or 0) for e in L if e["id"] in ("big", "loss", "new")), {e["id"]: e.get("pick") for e in L}
(pick.DATA / "ex_status.json").write_text(json.dumps({"coinone": {"level": "stop"}}), encoding="utf-8")
L = [ev("yes", "USDC 10만 원 매수 인증", "1인 최대 5 USDC")]
pick.mark(L)
assert not L[0]["strategy"]["must"] and "pick" not in L[0]  # 거래가 멈춘 거래소는 권하지 않음

# 6) 알림: 하루 한 번 정리하므로 한 차례는 기다린다. 글에는 보상·대상·할 일이 들어간다
w = {"strategy": {"note": "wait"}, "end": d(9), "addedAt": (C.now_kst() - dt.timedelta(hours=20)).isoformat(timespec="seconds")}
assert not C.alert_ready(w) and C.alert_ready({**w, "addedAt": (C.now_kst() - dt.timedelta(hours=27)).isoformat(timespec="seconds")}) and C.alert_ready({**w, "end": d(1)})
C.STATE_FILE = Path(tempfile.mkdtemp()) / "s.json"
C.STATE_FILE.write_text(json.dumps({"new": [], "d1": [], "d1_day": ""}), encoding="utf-8")
os.environ.update(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
m = ev("yes", "USDC 10만 원 매수 인증", "1인 최대 1.71 USDC", how="코드 등록 → 매수")
m["strategy"]["must"] = True
sent = C.notify([m], [], post=lambda *a, **k: type("R", (), {"status_code": 200})())
assert len(sent) == 1 and all(x in sent[0] for x in ("[코인원]", "보상: 1인 최대 1.71 USDC", "대상: 본인확인을", "할 일: 코드 등록 → 매수", "https://x/yes")), sent

# 7) 오래전에 올라온 상시 이벤트가 회차마다 지워졌다 새로 들어오지 않는다
for n in ("EVENTS_FILE", "STATUS_FILE", "SKIP_FILE", "QUEUE_FILE", "GATE_NEED_FILE", "BODIES_FILE"):
    setattr(C, n, C.STATE_FILE.parent / f"{n}.json")
C.DATA, C.ensure_logos = C.STATE_FILE.parent, lambda: {}
src = {"bitget_promo": lambda: [{**C.item("bitget", "USDGO holdings interest-free loan reward program", "https://www.bitget.com/en/support/articles/1", d(-75)), "api_event": True, "end": ""}]}
body = lambda u, x="": "Start time: October 23, 2026, 12:00 AM (UTC+8) End time: until further notice. Users who hold USDGO get an interest-free loan reward every day. " * 2
C.collect({"bitget": lambda: [{**i, "posted": d(-3)} for i in src["bitget_promo"]()]}, body)
e1 = json.loads(C.EVENTS_FILE.read_text(encoding="utf-8"))
assert len(e1) == 1 and e1[0]["seen"] == C.today_str(), e1
e1[0]["posted"] = d(-75)  # 본문의 게시일로 바로잡힌 뒤
C.EVENTS_FILE.write_text(json.dumps(e1), encoding="utf-8")
_, fresh, _ = C.collect(src, body)
assert not fresh and json.loads(C.EVENTS_FILE.read_text(encoding="utf-8"))[0]["addedAt"] == e1[0]["addedAt"], fresh

# 8) 바이낸스 런치풀·에어드롭은 신규 상장·에어드롭 분류에서 가져온다 (일반 상장 공지는 빼고, 한쪽이 막혀도 다른 쪽은 쓴다)
import ex_global as G
def got(u, headers=None, params=None):
    if params["catalogId"] == 128:
        raise requests.ConnectionError("막힘")
    rows = [("Introducing ABC (ABC) on Binance Launchpool! Farm ABC by Locking BNB and USDC", "a" * 32), ("Binance Will List XYZ (XYZ)", "b" * 32), ("Introducing DEF on Binance HODLer Airdrops! Earn DEF With Retroactive BNB Simple Earn Subscriptions", "c" * 32)]
    return type("R", (), {"json": lambda s: {"data": {"catalogs": [{"articles": [{"title": t, "code": c, "releaseDate": 1798500000000} for t, c in rows]}]}}})()
G.http_get = got
new = G.src_binance_new()
assert [W.classify(i["title"]) for i in new] == ["런치풀", "에어드롭·보유"] and all(W.is_event(i["title"]) for i in new), new

# 10) 규칙이 바뀌어 본문을 다시 읽어도, 거래소 데이터로 알던 시작일이 사라지지 않는다 (코인원 본문에는 종료일만 있음)
old = {"id": "c", "ex": "coinone", "title": "USDC 거래 인증 이벤트", "url": "https://coinone.co.kr/info/notice/1", "posted": d(-5), "src": "공식 공지", "cat": "기타", "start": d(-5), "end": d(3), "tries": 6,
       "period_kst": f"{d(-5)} 10:00 ~ {d(3)} 23:59 (KST)", "period_basis": "코인원 공지 데이터 (시각 포함)", "detail": [{"h": "기간", "items": ["x"]}], "strategy": {"v": 1}}
e2 = dict(old)
C._refill([e2], {"detail": 5, "ai": 0}, lambda u, x="": f"USDC 거래 인증 글을 {d(3).replace('-', '.')} 23:59까지 작성해 주세요. 조건을 채운 회원에게 보상을 드립니다. " * 2)
assert all(e2.get(k) == old[k] for k in ("start", "end", "period_kst", "period_basis")), e2

# 9) 화면을 고치고 버전을 안 바꾸면 켜 둔 앱이 새 화면을 못 받는다
assert not dev.stamp(write=False), "python3 scripts/dev.py stamp"
print("공지 거르기·날짜·강력추천·알림 글·화면 버전 통과")
