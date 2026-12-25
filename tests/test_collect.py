"""네트워크 없이 수집기 로직을 검증하는 테스트: python tests/test_collect.py"""
import json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from harness import C
import korea; korea.KR = {}  # 여기서는 게이트를 읽는 규칙 자체를 시험하므로 한국 제한을 끈다 (켠 상태는 test_korea.py)

tmp = Path(tempfile.mkdtemp())
C.DATA = tmp; C.EVENTS_FILE = tmp / "events.json"; C.STATUS_FILE = tmp / "status.json"; C.STATE_FILE = tmp / "notify_state.json"; C.SKIP_FILE = tmp / "skip.json"; C.QUEUE_FILE = tmp / "fetch_queue.json"; C.GATE_NEED_FILE = tmp / "gate_need.json"
today = C.today_str()
C.ensure_logos = lambda: {}  # 테스트에서는 아이콘 다운로드 안 함

# 1) 필터
assert C.is_event("Spot Trading Tournament Season 16: Trade to Share Up to 400 BNB Token Vouchers")
assert C.is_event("Initial Listing: Gate to List Genlayer (GEN) Spot Trading, Convert Trading and Launch Launchpool")
assert not C.is_event("Gate Will Delist PNUT, LYN and GUA Perpetual Futures Trading Markets")
assert not C.is_event("[MENA exclusive] New VIPs: Unlock a 50% APR Boost and Earn Up to 1,000 USDT Extra")
assert not C.is_event("South Asia Convert Go: Swap and Earn Up to 150 USDT")
assert C.is_event("Precision Trading Challenge: Share 10,000 USDT")      # 'cis' 오탐 없음
assert C.is_event("Holiday Season Referral Rush: Share 25,000 USDT in Airdrops!")  # 'sea' 오탐 없음
assert not C.is_event("Bitget spot copy trade now supports rIMMX/USDT")
assert C.is_event("[이벤트] 익절 더블업 — 수익 나면 포인트 드립니다")
assert not C.is_event("[점검] 지갑 점검 안내")
assert not C.is_event("Gate CFD Update: Zero-Fee Mode Now Live With Self-Service Switching Between Zero-Fee and ECN Modes")  # 기능 안내
assert C.is_event("Rewards Hub Update: Win Up to 100 USDT")  # 보상이 있으면 유지
assert C.is_event("Spot Trading Launch Promotion | Zero Fees on USDG/USDT")
# 2) 분류
assert C.classify("Binance Earn: Enjoy Up to 5% APR with USDC Flexible Products") == "예치·Earn"
assert C.classify("Word of the Day: Test Your Knowledge") == "퀴즈·출석"
assert C.classify("CandyDrop 196th: Trade and Invite Friends") == "거래량 이벤트"
assert C.classify("Launchpool: GEN 예치하고 GEN 받기") == "런치풀"
assert C.classify("Binance Launchpad: Subscribe to ABC Token Sale") == "런치패드·청약"
assert C.classify("Bitget PoolX is listing Ethereum (ETH): Lock ETH to get 50,000 USDT airdrop") == "런치풀"
assert C.classify("Spot Trading Tournament Season 17") == "거래대회(순위)"
assert C.classify("OKX Flash Earn Hold to Earn: Hold ZETA") == "에어드롭·보유"
assert C.classify("[이벤트] 총 2.7억원 상당, 파이트(FIGHT) 순입금 에어드랍") == "에어드롭·보유"
import analyze as AZ
_q = AZ.build_strategy({"title": "Word of the Day: Test Your Knowledge", "cat": "퀴즈·출석", "ex": "binance", "end": "2099-01-01"},
                       "Answer the quiz to get 5 USDT token voucher.")
assert _q["must"] and _q["verdict"] == "강력추천", _q
_l = AZ.build_strategy({"title": "Earn 6% on ZETA", "cat": "예치·Earn", "ex": "okx", "end": "2099-01-01"}, "Enjoy up to 6% APR")
assert not _l["must"], _l
print("카테고리·강력추천 통과")
# 3) 기간 추출
assert C.extract_period("Promotion Period: 2026-12-10 08:00 (UTC) to 2026-12-23 23:59 (UTC)") == ("2026-12-10", "2026-12-23")
assert C.extract_period("기간: 2026.12.14 ~ 2027.1.10") == ("2026-12-14", "2027-01-10")
assert C.extract_period("Period: Dec 9 to Dec 31, 2026.") == ("2026-12-09", "2026-12-31")
assert C.extract_period("신청 기간 12월 1일 ~ 1월 9일", 2026) == ("2026-12-01", "2027-01-09")
assert C.extract_period("no dates here") == ("", "")
assert C.extract_period("이벤트 기간: 2026년 12월 10일(수) 15:00 ~ 12월 24일(수) 23:59") == ("2026-12-10", "2026-12-24")
# 바이낸스 리치텍스트 본문 파싱
parts = []; C._rich_text({"node": "root", "child": [{"node": "p", "child": [{"node": "text", "text": "Promotion Period: 2026-12-10 08:00 (UTC) to 2026-12-23 23:59 (UTC)"}]}]}, parts)
assert C.extract_period(" ".join(parts)) == ("2026-12-10", "2026-12-23")

# 4) 수집·병합 (가짜 소스)
def fake_bybit():
    return [C.item("bybit", "Stock Buzz AI Season: Share up to 500,000 USDT", "https://x/bybit/1", today, "2026-12-09", "2026-12-31"),
            C.item("bybit", "[MENA exclusive] VIP Rewards", "https://x/bybit/2", today)]
def fake_gate():
    return [C.item("gate", "CandyDrop 196th: CandyDrop x Extended (XTEN)", "https://x/gate/1"),
            C.item("gate", "Gate Will Delist PNUT", "https://x/gate/2")]
def broken():
    raise ConnectionError("blocked")
def fake_detail(url, ex=''):
    return "Period: Dec 16, 2026, 4:00 to Dec 30, 2026, 4:00 (UTC)"

events, fresh, status = C.collect({"bybit": fake_bybit, "gate": fake_gate, "upbit": broken}, fetch_detail=fake_detail)
assert len(fresh) == 2, fresh
assert status["sources"]["upbit"]["ok"] is False and status["sources"]["bybit"]["events"] == 1
g = next(e for e in events if e["ex"] == "gate")
assert g["end"] == "2026-12-30" and g["cat"] == "거래량 이벤트" and g["strategy"]["auto"], g
# 재실행: 중복 추가 없음
events2, fresh2, _ = C.collect({"bybit": fake_bybit, "gate": fake_gate}, fetch_detail=fake_detail)
assert not fresh2 and len(events2) == len(events)

# 5) 알림: 첫 실행은 조용히, 다음 새 이벤트만 알림
sent = []
class R: status_code = 200; text = ""
def post(url, **kw): sent.append(kw["json"]["text"]); return R()
import os; os.environ["TELEGRAM_BOT_TOKEN"] = "t"; os.environ["TELEGRAM_CHAT_ID"] = "c"
C.notify(events2, [], post=post)
assert not any("새 이벤트" in s for s in sent)
def fake_more():
    return [C.item("bybit", "Legends Trading Challenge", "https://x/bybit/3", today),
            C.item("bybit", "Word of the Day Quiz: Answer to get 1 USDT", "https://x/bybit/4", today)]
events3, fresh3, _ = C.collect({"bybit": fake_more}, fetch_detail=lambda u, ex="": "Answer the quiz. Period: 2099-01-01 08:00 (UTC) to 2099-01-03 08:00 (UTC)")
C.notify(events3, fresh3, post=post)
assert not any("강력추천 이벤트" in m for m in sent), sent  # 원문을 읽고 정리하기 전에는 보내지 않음
for _e in events3:
    if (_e.get("strategy") or {}).get("note") == "wait":
        _e["strategy"]["note"] = "ok"
C.notify(events3, fresh3, post=post)
assert any("강력추천 이벤트 1건" in s and "Word of the Day" in s and "Legends" not in s for s in sent), sent  # 강력추천만 알림
C.notify(events3, [], post=post)
assert sum("강력추천 이벤트" in s for s in sent) == 1   # 같은 이벤트 재알림 없음

# 기간 비어 있는 기존 이벤트 보강
import json as _j
evs = _j.loads(C.EVENTS_FILE.read_text()); evs.append({"id": "binance-x", "ex": "binance", "title": "Earn campaign", "url": "https://b/x", "posted": today, "end": "", "src": "공식 공지"})
C.EVENTS_FILE.write_text(_j.dumps(evs))
events4, _, _ = C.collect({}, fetch_detail=lambda u, ex="": "Promotion Period: 2026-12-10 08:00 (UTC) to 2026-12-23 23:59 (UTC)")
b = next(e for e in events4 if e["id"] == "binance-x")
assert b["end"] == "2026-12-24" and "08:59 (KST)" in b["period_kst"], b  # UTC 23:59 → KST 다음날 08:59
shutil.rmtree(tmp)
print("모든 테스트 통과")

# 게이트 공지 목록 파서: 상대 주소 → 절대 주소, 런치풀·상장 공지 제외
_g = C._gate_ann_items({"data": {"list": [
    {"id": 1, "title": "CandyDrop 197th: Trade to share", "url": "/announcements/article/1", "brief": "x" * 100},
    {"id": 2, "title": "Gate Launchpool Project #390: ABC"},
    {"id": 3, "title": "Initial Listing: Gate to List XYZ"}]}})
assert [g["url"] for g in _g] == ["https://www.gate.com/announcements/article/1"], _g
print("게이트 공지 파서 통과")
assert C.title_sim("Spot Trading Tournament Season 17", "현물 트레이딩 토너먼트 시즌16") == 0
assert C.title_sim("CandyDrop 196th: CandyDrop x Extended (XTEN)", "CandyDrop 196 — XTEN 거래로 분배") >= 0.5
print("회차 번호 중복 판별 통과")
# 규칙 버전이 바뀌면 이미 여러 번 시도한 자동 이벤트도 다시 분석
import analyze as AZ2
_ev = [{"id": "x1", "ex": "bybit", "title": "Old event Trade to share 100 USDT", "url": "https://x/bybit/old", "posted": today,
        "cat": "기타", "src": "공식 공지", "tries": 9, "end": "2099-01-01", "detail": [{"h": "a", "items": ["b"]}],
        "period_kst": "2099-01-01 00:00 ~ 2099-01-02 00:00 (KST)", "strategy": {"v": 1, "verdict": "선택"}}]
C.save_json(C.EVENTS_FILE, {"events": _ev} if False else _ev)
_e2, _, _ = C.collect({}, fetch_detail=lambda u, ex="": "Trade at least 100 USDT to share the pool.")
assert [e for e in _e2 if e["id"] == "x1"][0]["strategy"].get("v") == AZ2.VERSION, "버전 재분석 안 됨"
print("규칙 버전 재분석 통과")
import audit
_a = audit.run([{"id": "a", "ex": "x", "url": "u1", "title": "Earn Up to 5 USDT", "end": "2099-01-02", "period_kst": "2099-01-01 00:00 ~ 2099-01-03 00:00 (KST)",
                 "strategy": {"summary": "해당 카드·결제 수단을 이미 쓰는 경우에만 의미 있는 캐시백", "verdict": "선택"}}], {"sources": {}}, {}, "2026-12-18T09:00:00+09:00")
assert not _a["ok"] and any("불일치" in i for i in _a["issues"]) and any("캐시백" in i for i in _a["issues"]), _a
print("자동 점검 통과")
# 바이빗 런치풀·스플래시: 코인마다 주소가 같아도 서로 다른 이벤트로 (번호 충돌·누락 회귀 방지)
_p = "https://www.bybit.com/en/trade/spot/token-splash"
def _splash(c, s):
    i = C.item("bybit", f"Token Splash: {c} 거래하고 {c} 나눠 받기", C.spotx_url(_p, c, s), today, s, "2099-01-01", src="공식 API (Bybit Token Splash)")
    i.update(api_event=True, api_detail=True, cat="거래량 이벤트")
    return i
_old = {"id": "bybit-old", "ex": "bybit", "title": "Token Splash: AAA 거래하고 AAA 나눠 받기", "url": _p, "posted": today, "start": today,
        "end": "2099-01-01", "cat": "거래량 이벤트", "src": "공식 API (Bybit Token Splash)", "api_detail": True}
C.save_json(C.EVENTS_FILE, [_old])
for _ in range(2):  # 두 번 돌려도 중복이 생기지 않아야 함
    _e3, _, _ = C.collect({"b": lambda: [_splash("AAA", today), _splash("BBB", today), _splash("CCC", today)]}, fetch_detail=lambda u, ex="": "")
    _s = [e for e in _e3 if "Token Splash" in e["title"]]
    assert len(_s) == 3 and len({e["id"] for e in _s}) == 3 and len({e["url"] for e in _s}) == 3, [(e["id"], e["title"], e["url"]) for e in _s]
    C.save_json(C.EVENTS_FILE, _e3)
print("바이빗 코인별 구분 통과")
# ── 전수조사(12/23)에서 나온 오류의 회귀 방지
import analyze as Z
_b = lambda title, cat, text, ex="gate": Z.build_strategy({"title": title, "cat": cat, "ex": ex, "end": "2099-01-01"}, text)
r = _b("Gate Earn Rate-Up Fest Round 2, Earn Up to 10% APR on USDT, BTC, ETH, and XAUT", "예치·Earn",
       "Rate-up requires a net deposit threshold. Rate-up thresholds (cumulative net deposits): USDT 100,000 / 1,000,000. Total APR: USDT 10% APR. Lock-up: 14-day term. Early redemption forfeits rate-up reward.")
assert not r["must"] and r["verdict"] == "비추천", r
r = _b("CFD Gold Airdrop: Rewards", C.classify("CFD Gold Airdrop: Rewards Worth 640,000 USDx"), "0.001 XAUT for 1,500,000 USDx volume. check-in if you trade at least 200,000 USDx that day")
assert r["verdict"] == "비추천", r
assert Z.min_volume("Every $3,000 volume 1 lucky draw chance. Minimum $20,000 volume enters bonus")[0] == 3000
assert Z.min_volume("1 draw chance each at 300, 2,000, and 5,000 USDT in cumulative convert volume.")[0] == 300
assert Z.min_volume("Deposit at least 100 USDT. hold at least 500 USDT") is None
assert _b("MTX Simple Earn - Earn Up to 30% APR", "예치·Earn", "MTX Flexible Up to 30% APR")["verdict"] == "선택"
assert _b("Trenches 7-Day Check-in Sprint Phase 7", "거래량 이벤트", "Reward 1 returning users only: 100 USDT cumulative volume. Reward 2: 400 USDT volume in a day")["summary"].startswith("최소 과제")
for _t, _v in (("Year-End Exclusive: Deposit Fiat or Buy Crypto to Share $20,000 in USDC Token Vouchers!", True), ("VIP Exclusive CFD Winter Rewards: Daily Gift Box Draws", True),
               ("Region-Exclusive: Referral Quest: Invite Friends and Unlock Rewards", False), ("Announcement on Share Consolidation for 10 ETFs", False)):
    assert C.is_event(_t) is _v, _t
_n = [{"id": f"n{i}", "ex": "bithumb", "title": t, "src": "언론 보도(x)", "posted": "2026-12-23"} for i, t in enumerate(
    ["빗썸, 'AI 트레이드 킷' 1조 돌파…수수료 무료 이벤트", "빗썸 AI 트레이드 킷 1조…API 수수료 무료 이벤트", "빗썸, API 거래 수수료 무료 이벤트", "빗썸, '다른 행사' 경품 이벤트"])]
C.dedupe_news(_n)
assert [e["id"] for e in _n if not e.get("excluded")] == ["n0", "n3"], _n
assert C.extract_period("이벤트 기간 내(2026. 12. 31. (목) 23:59까지)에 인증")[1] == "2026-12-31"
_e = {"title": "T", "url": "u"}; C.fill_fields(_e, "■ 이벤트 기간 : 2026. 12. 16(수) 14:00 ~ 별도 공지 시 까지"); assert _e.get("ongoing") and _e["start"] == "2026-12-16", _e
C.http_get, _hg = (lambda *a, **k: type("R", (), {"json": lambda self: {"data": {"list": [{"annUrl": "u1", "annTitle": "t", "cTime": "1790000000000", "annId": "1"}], "x": "s"}}})()), C.http_get
assert len(C.src_bitget()) == 1; C.http_get = _hg
print("전수조사 회귀 통과")
assert _b("Binance Lite Loan Christmas Special: Borrow Simply and Pay 50% Less in Fees", "수수료", "Lite Loan service fee", "binance")["verdict"] == "선택"
assert _b("Binance Starter Pack: New Year Edition", "기타", "Eligibility: New users who registered on Binance during the Promotion Period.", "binance")["summary"].startswith("[신규 전용]")
print("대출·신규 가입 판정 통과")
_k = Z.kst_period("Period: December 23, 2026, 04:00 UTC to January 6, 2026, 04:00 UTC")
assert "2027-01-06 13:00" in _k and "오타" in _k, _k
assert "오타" not in Z.kst_period("Period: December 23, 2026, 04:00 UTC to January 6, 2027, 04:00 UTC")
print("종료 연도 오타 보정 통과")
_r2 = "1st APR Trading Competition Promotion Period: 2026-12-24 13:00 (UTC) to 2026-12-31 13:00 (UTC) 2nd APR Trading Competition Promotion Period: 2026-12-31 13:00 (UTC) to 2027-01-07 13:00 (UTC) General Rules"
assert Z.kst_period(_r2) == "2026-12-24 22:00 ~ 2027-01-07 22:00 (KST) · 1차 12-24 22:00~12-31 22:00, 2차 12-31 22:00~01-07 22:00 · 공지 UTC 기준을 한국 시간으로 환산", Z.kst_period(_r2)
assert Z.kst_period("Phase 3 Period: 2026-12-24 13:00 (UTC) to 2026-12-31 13:00 (UTC). Phase 2 ended.").startswith("2026-12-24 22:00 ~ 2026-12-31 22:00") and not Z.round_times("1st Promotion Period: 2026-12-24 13:00 (UTC) to 2026-12-31 13:00 (UTC)")
assert Z.kst_period("Promotion Period: 2026-12-23 10:00 (UTC) to 2026-12-30 10:00 (UTC) Phase 1 Promotion Period: 2026-12-23 10:00 (UTC) to 2026-12-25 10:00 (UTC) Phase 2 Promotion Period: 2026-12-25 10:01 (UTC) to 2026-12-27 10:00 (UTC)").startswith("2026-12-23 19:00 ~ 2026-12-30 19:00 (KST) · 공지")
print("1차·2차 이벤트 기간 통과")
_t = "Who: Sub-accounts are not eligible. Identity verification is required. What: a first futures trade of at least 500 USDT. Simple Earn: USDT 3-day at 100% APR, max 500 USDT, new users only."
assert not Z.signals(_t, "Crazy Wednesday Gift Giveaway")["new_only"]
assert Z.signals("Who: Only new users who sign up. What: trade at least 100 USDT.", "Futures Bonus")["new_only"]
assert Z.min_volume("daily futures trading volume of at least $5,000 (any pair). a referee must reach at least 1,000 USDT in futures trading volume")[0] == 5000
print("부분 신규 조건·친구 과제 구분 통과")
# ── 원문을 읽고 쓴 정리본(notes): 대기 → 검사 → 반영 → 원문이 바뀌면 다시 대기
import notes as N
N.DATA = C.DATA
_t = "Earn quiz: answer the quiz to get 5 USDT token voucher. Period: 2099-01-01 08:00 (UTC) to 2099-01-03 08:00 (UTC)."
_ev = {"id": "binance-v1", "ex": "binance", "title": "Word of the Day: Test Your Knowledge", "cat": "퀴즈·출석", "url": "https://x/v1", "end": "2099-01-03", "addedAt": C.now_kst().isoformat(timespec="seconds")}
_ev["strategy"] = C.analyze(_ev, _t)
C.save_json(C.DATA / "notes.json", {}); C.apply_notes([_ev])
assert _ev["strategy"]["must"] and _ev["strategy"]["note"] == "wait" and not C.alert_ready(_ev)
C.write_fetch_queue([_ev]); assert C.load_json(C.QUEUE_FILE, {})["notes"][0]["id"] == "binance-v1"
_good = {"title": "오늘의 단어 퀴즈", "reward": "5 USDT 바우처", "who": "본인확인을 마친 회원", "how": "퀴즈 풀기 → 바우처 받기", "summary": "돈 들이지 않고 퀴즈만 풀면 됨",
         "capital": "없음", "why": ["퀴즈형: 원금 불필요"], "risks": [], "verdict": "추천", "must": True}
_ok, _bad = N.save({"binance-v1": {**_good, "reward": "50 USDT 바우처"}}); assert not _ok and "원문에 없는 숫자" in _bad["binance-v1"][0], _bad
_ok, _bad = N.save({"binance-v1": _good}); assert _ok and not _bad, _bad
for _ in range(2):  # 매 실행 반복돼도 결과가 같아야 함
    C.apply_notes([_ev])
    assert _ev["strategy"]["note"] == "ok" and _ev["strategy"]["must"] and _ev["strategy"]["steps"] == ["퀴즈 풀기", "바우처 받기"] and C.alert_ready(_ev), _ev
C.write_fetch_queue([_ev]); assert not C.load_json(C.QUEUE_FILE, {})["notes"]
_ev["strategy"] = C.analyze(_ev, _t + " Only new users can join and the first 100 users."); C.apply_notes([_ev])
assert _ev["strategy"]["note"] == "more" and not _ev["strategy"]["must"] and _ev["strategy"]["summary"] == _good["summary"] and _ev["wait_from"], _ev  # 원문이 바뀌면 이전 정리본을 보여 주면서 다시 정리 (강력추천은 풀림)
C.write_fetch_queue([_ev]); assert C.load_json(C.QUEUE_FILE, {})["notes"][0]["id"] == "binance-v1"
_ev["strategy"] = C.analyze(_ev, _t + " Users from Belgium and South Korea are ineligible for this event."); C.apply_notes([_ev]); assert _ev["strategy"]["note"] == "wait" and _ev["strategy"]["verdict"] == "비추천", _ev  # 바뀐 원문이 한국을 제외하면 초안(비추천)
_ev["strategy"] = C.analyze(_ev, _t); C.apply_notes([_ev]); assert _ev["strategy"]["note"] == "ok" and "wait_from" not in _ev and "ntext" not in _ev
assert N.check_period("2026-12-16 ~ 2026-12-31", "sprint (Dec 16–31)") == "" and N.check_period("2026-12-17 01:00 ~ 2027-01-01 00:59", "Dec 16, 16:00 – Dec 31, 15:59 (UTC)") == "" and N.check_period("2026-12-10 ~ 2026-12-31", "Dec 16–31")
_pv = {"id": "p1", "ex": "gate", "title": "Streamer", "url": "u", "cat": "기타", "nkey": "k1", "strategy": {"verdict": "선택", "v": 1}}
C.save_json(C.DATA / "notes.json", {"p1": {**{k: _good[k] for k in _good if k != "must"}, "key": "k1", "period": "2099-12-16 ~ 2099-12-31", "at": "x"}}); C.apply_notes([_pv])
assert _pv["end"] == "2099-12-31" and "시각 표기 없음" in _pv["period_kst"], _pv
_i = {"id": "a", "title": "Lucky draw: share 2.5M USDT", "period": "", "text": "Trade at least 25,000 USDT. first-come. Users from Belgium and South Korea are ineligible."}
assert N.unknown_numbers("총 250만 USDT, 2.5만 USDT 거래, 3단계", _i["title"] + _i["text"]) == [] and N.unknown_numbers("26,000 USDT", _i["text"]) == ["26,000"]
_p = N.check(_i, {**_good, "reward": "총 250만 USDT"}); assert any("한국" in x for x in _p) and any("must" in x for x in _p), _p
assert Z.build_strategy({"title": "Lucky Card Draw", "cat": "기타", "ex": "gate", "end": "2099-01-01"}, _i["text"])["verdict"] == "비추천"
assert not Z.KOREA_OUT.search("not available in Cuba, Democratic People's Republic of Korea, Iran.")
_i2 = {"id": "b", "title": "Gate CFD Zero-Fee Mode: Trade for 200 USDx in Rewards", "period": "2026-12-23 19:00 ~ 2027-01-08 19:00 (KST)", "text": "Register and trade in zero-fee mode. 2026 年 12 月 23 日 18:00 至 2027 年 1 月 8 日 18:00（UTC+8）"}
_g2 = {**_good, "reward": "200 USDx", "must": False, "verdict": "선택"}
assert N.check(_i2, _g2) == [] and any("신규" in x for x in N.check(_i2, {**_g2, "who": "게이트 CFD를 처음 써 보는 이용자"})) and any("VIP" in x for x in N.check(_i2, {**_g2, "who": "VIP 이용자"}))
assert any("한국 시간" in x for x in N.check(_i2, {**_g2, "why": ["공식 보도는 시작을 UTC+8 18:00로 전함(기간 표기와 1시간 차이)"]})) and N.check(_i2, {**_g2, "how": "가입 다음 날(UTC)부터 거래"}) == []
assert N.check({**_i2, "title": "For New CFD Traders"}, {**_g2, "reward": "보상", "who": "CFD를 처음 거래하는 이용자"}) == []
_c = [{"id": "c1", "ex": "upbit", "title": "4주 챌린지", "url": "https://upbit.com/service_center/notice?id=1", "curated": True, "end": "2099-12-29", "strategy": {"verdict": "선택", "summary": "x"}},
      {"id": "c2", "ex": "binance", "title": "T", "url": "https://www.binance.com/en/support/announcement/detail/a", "curated": True, "end": "2099-12-29", "strategy": {"verdict": "선택"}}]
C.check_curated(_c, lambda u, ex="": "이벤트 일정 신청 기간 : 2026-11-18(수) 공지사항 게시 이후 ~ 2026-12-01(화) 23:59:59 미션 달성 기간 : 2099-11-18(수) 00:00:00 ~ 2099-12-29(화) 23:59:59 안내드립니다." if "upbit" in u
                else "Promotion Period: 2099-12-10 08:00 (UTC) to 2099-12-20 23:59 (UTC). Trade to share the prize pool of USDT with everyone.")
assert _c[0]["strategy"]["verdict"] == "신청 마감" and _c[0]["check"] == "ok" and "다름" in _c[1]["check"], _c
_rg = [{"id": "r", "reg_end": "2026-01-01", "end": "2099-01-01", "strategy": {"verdict": "소액만", "must": True}}, {"id": "s", "reg_end": "2099-01-01", "end": "2099-01-01", "strategy": {"verdict": "소액만"}}]
C.close_registration(_rg); assert _rg[0]["strategy"]["verdict"] == "신청 마감" and not _rg[0]["strategy"]["must"] and _rg[1]["strategy"]["verdict"] == "소액만"
C.check_curated(_c, lambda u, ex="": 1 / 0)  # 하루에 한 번만 다시 읽음
print("원문 정리본 검사·반영 통과")
# ── 전체 대조(12/24)에서 나온 오류의 회귀 방지
assert Z.reward_of("CFD Gold Airdrop: Rewards Worth 640,000 USDx, Up to 3,435 USDx per Trader") == "총 640,000 USDx · 1인 최대 3,435 USDx"
assert Z.reward_of("Hold RLUSD to Earn Up to 1.3x the Base APR", "from a 250,000 RLUSD prize pool. Up to 10,000,000 RLUSD per user is counted.") == "총 250,000 RLUSD"
assert Z.reward_of("Perp Hot Tuesday: Unlock Up to 100 USDT in Rewards") == "최대 100 USDT" and Z.reward_of("Share 349.8 Million MON in APR Rewards") == "총 349,800,000 MON"
assert Z.min_volume("Pool A 1 candy. Invites: each valid friend who completes at least 500 USDT GEN spot trading earns 1 candy. First GEN spot trade of at least 700 USDT earns 100 GEN.")[0] == 700
assert Z.min_volume("Reward 1 returning users only: 100 USDT cumulative volume. Reward 2: 400 USDT volume in a day")[0] == 400
assert Z.min_volume("Meme: first trade 50 USDT, cumulative 2,000 USDT.")[0] == 2000 and Z.min_volume("Leaderboards: trading (minimum 1,000 USDT cumulative stock volume)") is None
assert not Z.signals("Eligibility: Users must register. The page does not say whether new users only. Trade 500 USDT.", "Scratch Card")["new_only"]
assert "18:00" not in Z.kst_period("Campaign Period: December 15, 2026, at&nbsp;18:00 – January 5, 2027, at 23:59 (UTC+8)") and "2026-12-15 19:00" in Z.kst_period("Campaign Period: December 15, 2026, at 18:00 – January 5, 2027, at 23:59 (UTC+8)")
_e = {"title": "Wallet Card", "url": "u"}; C.fill_period(_e, "Campaign Period: December 15, 2026, at&nbsp;18:00 – January 5, 2027, at&nbsp;23:59 (UTC+8)"); assert _e["period_kst"].startswith("2026-12-15 19:00"), _e
_p = Z.pool_strategy("STRATO", [{"coin": "ETH", "apr": 6.7, "need": 60000}, {"coin": "STRATO", "apr": 1636, "need": 0}]); assert "ETH" in _p["summary"] and "달러 코인 풀이 없" in _p["summary"], _p
assert "USDT 풀" in Z.pool_strategy("GEN", [{"coin": "USDT", "apr": 4, "need": 60000}, {"coin": "GEN", "apr": 500, "need": 0}])["summary"]
print("전체 대조 회귀 통과")
import audit as _A
_s = {"sources": {"bitget": {"ok": True, "seen": 1, "hist": [100] * 10 + [1]}, "news": {"ok": False, "fails": 1}}}
_r = _A.run([], _s, {}, "2026-12-24T09:00:00+09:00"); assert _r["issues"] == ["수집 건수 급감: bitget (평소 100건 → 1건)"] and _r["notes"], _r
print("건수 급감 감지 통과")
assert C.reader_run("2026-12-24T10:47:57+00:00|data(claude): 정리 14건·제목 0건 (웹 0회·승인 0회)") == {"at": "2026-12-24T19:47:57+09:00", "n": 14, "web": 0, "ask": 0}
assert C.reader_run("2026-12-24T07:04:37+00:00|data(claude): 정리 1건") == {"at": "2026-12-24T16:04:37+09:00", "n": 1} and C.reader_run("") == {}
_r = _A.run([], {"sources": {}, "reader": {"at": "2026-12-25T07:47:00+09:00", "n": 3, "web": 2, "ask": 1}}, {}, "2026-12-25T09:00:00+09:00"); assert _r["issues"] == ["공지 정리 중 승인 요청·거부 1회·정해진 곳 밖의 웹 열람 2회 (12-25 07:47)"], _r
assert C.reader_run("2026-12-24T22:47:57+00:00|data(claude): 정리 5건·제목 0건·게이트 본문 4건 (웹 0회·승인 0회)")["gate"] == 4
_r = _A.run([{"id": "g0", "ex": "gate", "title": "G", "addedAt": "2026-12-20T20:00:00+09:00", "strategy": {"verdict": "선택"}}, {"id": "g1", "ex": "bybit", "title": "T", "addedAt": "2026-12-23T20:00:00+09:00", "strategy": {"verdict": "선택"}}, {"id": "g2", "ex": "gate", "title": "U", "url": "u", "addedAt": "2026-12-25T08:00:00+09:00", "strategy": {"verdict": "선택"}}], {"sources": {}}, {}, "2026-12-25T09:00:00+09:00")
assert _r["issues"] == ["기간을 하루 넘게 모르는 이벤트 1건: T"], _r
assert not _A.run([], {"sources": {}, "reader": {"at": "2026-12-25T07:47:00+09:00", "n": 3, "web": 0, "ask": 0}}, {}, "2026-12-25T09:00:00+09:00")["issues"]
print("공지 정리 실행 기록 통과")
import subprocess
subprocess.run([sys.executable, str(Path(__file__).with_name("golden.py"))], check=True)
# 순간 연결 끊김은 같은 회차에서 1회 재시도
_n, _sl = [], C.time.sleep
C.time.sleep = lambda *_: None
def _flaky():
    _n.append(1)
    if len(_n) == 1:
        raise C.requests.ConnectionError("끊김")
    return []
assert C.collect({"flaky": _flaky}, fetch_detail=lambda u, ex="": "")[2]["sources"]["flaky"]["ok"] and len(_n) == 2
C.time.sleep = _sl
print("연결 재시도 통과")

# ── 2026-12-24 재점검에서 찾은 누락·오제외 재발 방지 ──
import datetime as _dt
_D = lambda n: (C.now_kst() + _dt.timedelta(days=n)).strftime("%Y-%m-%d")
# 1) 회차가 다르면 다른 이벤트 (이율 100%처럼 다른 숫자가 겹쳐도), 제목 뒤쪽 회차도 구분
assert C.title_sim("스테이킹 신규 유저 10기 — USDT 최대 100% APR", "Staking New User Rewards Phase 11: Enjoy 100% APR on USDT") == 0
assert C.title_sim("스테이킹 신규 유저 10기 — USDT 최대 100% APR", "Staking New User Rewards Phase 10: Enjoy 100% APR on USDT") >= 0.5
assert C.norm_title("Gate Event Contracts Consecutive Wins Challenge Phase 4") != C.norm_title("Gate Event Contracts Consecutive Wins Challenge Phase 5")
# 2) 상장 공지라도 캔디드롭이 함께 있으면 이벤트
_g = C._gate_ann_items([{"id": 5, "title": "Gate to List Starpower (STAR) for Spot Trading , Convert Trading and Launch CandyDrop", "brief": "Gate will list Starpower (STAR) and start the CandyDrop airdrop event (#199)."},
                        {"id": 6, "title": "Gate to List ABC (ABC) for Spot Trading"}, {"id": 7, "title": "Gate Launchpool Project #391: Strato"}],
                       {"cn": {"5": "Gate 将上线 STAR — 开启第 199 期 CandyDrop"}, "posts": {"5": [{"id": 9, "at": "2026-12-23T12:45:36", "text": "CandyDrop is Live!\n⏰ Dec 23, 2026, 08:00 – Jan 6, 2027, 08:00 (UTC)"}]}})
assert len(_g) == 1 and "[중문 요약]" in _g[0]["body"] and "[공식 채널 12-23]" in _g[0]["body"] and _g[0]["chan"]["period_kst"].startswith("2026-12-23 17:00 ~ 2027-01-06 17:00 (KST)"), _g
# 3) 게이트 공식 채널: 글과 공지 잇기, 기간 읽기
import gate_channel as GC
_n = [{"id": 1, "title": "New Year Lead Trading Challenge", "posted": "2026-12-23"}, {"id": 2, "title": "Gate ETF AI Stock Trading Challenge: Unlock 3x Points & Win Up to 500 USDT", "posted": "2026-12-23"},
      {"id": 3, "title": "Gate to List Starpower (STAR) for Spot Trading and Launch CandyDrop", "posted": "2026-12-22"}, {"id": 4, "title": "Holiday Referral Rewards: Open Gift Boxes, Collect Stars", "posted": "2026-12-23"}]
_P = lambda i, at, t, art=(): {"id": i, "at": at, "text": t, "art": list(art)}
_m = GC.match([_P(1, "2026-12-22T03:33:00", "Gate Christmas & New Year TradFi Trading Challenge | Trade & Win GT Rewards"), _P(2, "2026-12-23T12:15:00", "Gate ETF AI Stock Trading Challenge: Win Up to 500 USDT\nTrade designated AI stock ETFs for up to 3x points"),
               _P(3, "2026-12-23T12:45:00", "Massive #CandyDrop is Live! 4,142,858 $STAR to Share"), _P(4, "2026-12-18T09:00:00", "What’s New on Gate This Week (Dec. 12–18)"), _P(5, "2026-12-24T01:00:00", "Reminder", ["4"])], _n)
assert {k: [p["id"] for p in v] for k, v in _m.items()} == {"2": [2], "3": [3], "4": [5]}, _m  # 비슷한 다른 행사·주간 요약 글은 잇지 않음
_pp = lambda t, at="2026-12-23T03:40:00": (GC.period(_P(1, at, t)) or {}).get("period_kst", "")
assert _pp("⏰ 2026/12/22 – 2027/01/04 23:59 (UTC+8)").startswith("2026-12-22 ~ 2027-01-05 00:59 (KST)")
assert _pp("⏰ Ends January 4 at 08:00 AM, 2027 (UTC)").startswith("시작일 미기재 ~ 2027-01-04 17:00 (KST)")
assert _pp("⏰ Dec 22 – Dec 29") == "2026-12-22 ~ 2026-12-29 (공지에 시각 표기 없음)" and _pp("📅 Dec 16–23, 2026 (UTC)", "2026-12-16T09:00:00").startswith("2026-12-16 ~ 2026-12-23")
assert not _pp("⏰ Quiz Time: 12:00 PM, December 22 (UTC)") and not _pp("🎁 Win the Dior bag") and not _pp("Period: Mar 1 – Mar 9, 2025 (UTC)")
# 4) 원문에 내용이 더 붙으면 기존 정리본을 계속 보여 주면서 다시 정리 대기
_tmp = Path(tempfile.mkdtemp())
_keep = {k: getattr(C, k) for k in ("DATA", "EVENTS_FILE", "STATUS_FILE", "STATE_FILE", "SKIP_FILE", "QUEUE_FILE")}
C.DATA = _tmp; C.EVENTS_FILE = _tmp / "events.json"; C.STATUS_FILE = _tmp / "status.json"; C.STATE_FILE = _tmp / "s.json"; C.SKIP_FILE = _tmp / "skip.json"; C.QUEUE_FILE = _tmp / "q.json"
_en = "The Gate ETF AI Stock Trading Challenge is live. Trade any ETF to earn points and share a prize pool with other traders."
def _gate(body, chan=None):
    i = C.item("gate", "Gate ETF AI Stock Trading Challenge: Win Up to 500 USDT", "https://www.gate.com/announcements/article/9", today, src="공식 API (Gate 공지)"); i["body"] = body
    return i | ({"chan": chan} if chan else {})
_e, _, _ = C.collect({"gate": lambda: [_gate(_en)]}, fetch_detail=lambda u, ex="": "")
_x = _e[0]; assert _x["strategy"]["note"] == "wait" and not _x.get("end"), _x
C.save_json(_tmp / "notes.json", {_x["id"]: {"key": _x["nkey"], "title": "정리한 제목", "reward": "r", "who": "w", "how": "a → b", "summary": "s", "capital": "c", "why": ["y"], "risks": [], "verdict": "선택", "at": "t"}})
_e, _, _ = C.collect({"gate": lambda: [_gate(_en)]}, fetch_detail=lambda u, ex="": ""); assert _e[0]["strategy"]["note"] == "ok"
_ch = {"start": _D(-1), "end": _D(9), "period_kst": f"{_D(-1)} 17:00 ~ {_D(9)} 17:00 (KST)"}
_e, _, _ = C.collect({"gate": lambda: [_gate(_en + "\n[중문 요약] 交易任意 ETF 均可累计积分", _ch)]}, fetch_detail=lambda u, ex="": "")
assert _e[0]["strategy"]["note"] == "more" and _e[0]["title_ko"] == "정리한 제목" and _e[0]["end"] == _D(9) and _e[0]["period_basis"] == "게이트 공식 채널 글", _e[0]
assert [q["id"] for q in json.loads(C.QUEUE_FILE.read_text())["notes"]] == [_x["id"]]
# 5) 오래된 공지: 아직 진행 중이면 올리고, 끝났거나 확인이 안 되면 다시 읽지 않게 기록
_txt = {"a": f"Campaign Period: {_D(-60)} 08:00 (UTC) to {_D(20)} 08:00 (UTC). Subscribe USDT to earn rewards.", "b": f"Campaign Period: {_D(-60)} 08:00 (UTC) to {_D(-30)} 08:00 (UTC)", "c": "Reward product launch without dates"}
_old = lambda: [C.item("okx", f"Earn reward campaign {k}", f"https://www.okx.com/help/{k}", _D(-60)) for k in "abc"]
_e, _, _ = C.collect({"okx": _old}, fetch_detail=lambda u, ex="": _txt[u[-1]])
assert [e["url"][-1] for e in _e if e["ex"] == "okx"] == ["a"], _e
_sk = json.loads(C.SKIP_FILE.read_text()); assert "이미 종료" in _sk["okx:b"] and "확인 안 됨" in _sk["okx:c"], _sk
# 6) 같은 캠페인의 2주차 공지(기간 같음)는 하나로, 기간이 다르면 따로
_w = lambda n, a, b: (C.item("bitget", f"Bitget x Banxa: Win iPhone Duo, PS5 Pro & Up To $15,000! (Week {n})", f"https://www.bitget.com/support/articles/{n}", today), f"Promotion Period: {a} 16:00 (UTC) to {b} 15:59 (UTC)")
_tw = {i["url"]: t for i, t in (_w(1, _D(-3), _D(9)), _w(2, _D(-3), _D(9)), _w(3, _D(-1), _D(12)))}
_e, _, _ = C.collect({"bitget": lambda: [_w(k, _D(0), _D(1))[0] for k in (1, 2, 3)]}, fetch_detail=lambda u, ex="": _tw[u])
assert sorted(e["title"][-7:] for e in _e if e["ex"] == "bitget") == ["Week 1)", "Week 3)"], [e["title"] for e in _e]
# 7) 기간을 모르는 게이트 공지의 보관 기간
_s = lambda t, d, **k: C.stale({"src": "공식 API (Gate 공지)", "title": t, "posted": _D(-d), **k})
assert not _s("Dual Investment Phase 13", 20) and _s("Dual Investment Phase 13", 25) and _s("ANT 48-Hour Trading Challenge", 5) and not _s("ANT 48-Hour Trading Challenge", 3) and not _s("x", 60, end=_D(5))
assert not C.stale({"src": "공식 공지", "title": "수수료 무료", "posted": _D(-120), "ongoing": True, "seen": _D(-1)}) and C.stale({"src": "공식 공지", "title": "수수료 무료", "posted": _D(-120), "ongoing": True, "seen": _D(-20)})
# 8) 국내: 이벤트로 분류된 글은 제목 낱말이 없어도 인정, 이름이 바뀐 거래소
assert C.classify("지금 코인원에서 API로 거래하면 수수료가 완전 무료!") == "수수료" and C.is_event("[코인원] 거래도, 빌리기도 수수료 완전 무료!")
assert C.EX_KO["korbit"] == "디지털엑스" and "digitalx" in C.SOURCES and "gopax" in C.SOURCES
class _R:
    def __init__(s, d): s.d = d
    def json(s): return s.d
_hg = C.http_get
C.http_get = lambda u, **k: _R([{"id": 2458, "type": 3, "title": "[이벤트] GHUB 데일리 거래왕 이벤트 안내", "content": "<div>이벤트 기간: 2026년 06월 15일(월) 00:00:00 ~ 2026년 06월 24일(수) 23:59:59</div>", "createdAt": "2026-06-12T08:00:00.000Z"}]) if "gopax" in u else _R({"success": True, "data": [{"title": "리워드 받아가세요!", "createdAt": 1798070400000, "url": "https://digitalx.miraeasset.com/notice/detail/?noticeId=abc"}]})
_i = C.src_gopax()[0]; assert _i["posted"] == "2026-06-12" and "2026년 06월 24일" in _i["body"] and _i["title"].startswith("GHUB")
assert C.src_digitalx()[0]["ex"] == "korbit" and C.url_key(C.src_digitalx()[0]["url"]).endswith("noticeId=abc")
C.http_get = _hg
for k, v in _keep.items(): setattr(C, k, v)
shutil.rmtree(_tmp)
print("누락·오제외 재발 방지 통과")
# 9) 국내 공지에 종료 시각만 적힌 경우
_c = {"title": "[거래 인증 이벤트] USDC 거래 인증하면 100% 혜택", "ex": "coinone"}
C.fill_period(_c, "이벤트 기간 내(2026. 12. 31. (목) 23:59까지)에 인증한 경우에만 참여로 인정됩니다. 거래 인증 글은 혜택 지급일(2027. 1. 15.)까지 유지해야 합니다.")
assert _c["end"] == "2026-12-31" and _c["period_kst"] == "시작일 미기재 ~ 2026-12-31 23:59 (KST)", _c
print("국내 종료 시각 통과")
_f = lambda ex, t, title="이벤트": (lambda e: (C.fill_period(e, t), e)[1])({"title": title, "ex": ex})
_c = _f("bithumb", "■ 신청 기간 : 2026년 11월 20일 ~ 2026년 12월 31일 23:59:59(KST)까지 ■ 대상 최근 1년간 거래이력 없는 고객")
assert _c["period_kst"] == "2026-11-20 ~ 2026-12-31 23:59 (KST)" and _c["end"] == "2026-12-31", _c
_c = _f("binance", "Enrollment ends and total program quota: 2027-01-18 00:00 (UTC) or when the 1 billion USDT total quota is reached. A note on the dates : 2027-01-18 00:00 (UTC) is the enrollment cutoff only", "USDT to USDC")
assert _c["period_kst"].startswith("시작일 미기재 ~ 2027-01-18 09:00 (KST)") and _c["end"] == "2027-01-18", _c
_c = _f("bitget", "Promotion ends on December 31, 2026, 23:59 UTC. Rewards by 2027-01-10 08:00 (UTC).", "Trade")
assert _c["end"] == "2027-01-01" and "2027-01-01 08:59 (KST)" in _c["period_kst"], _c
_c = _f("bitget", "Promotion Period: Dec 7 - 31, 2026. Rewards go out on December 31, 2026, 10:00 UTC for early winners", "Santa")
assert _c["end"] == "2026-12-31" and "시각 표기 없음" in _c["period_kst"], _c  # 종료를 뜻하는 말이 없으면 시각으로 쓰지 않음
print("종료 시각만 있는 공지 통과")
assert C.strip_links("Join: https://www.gate.com/announcements/article/103432 / Period 1") == "Join: / Period 1" and C.strip_links("see gate.com/candy-drop now") == "see now" and C.strip_links("BTC/USDT 1.5%") == "BTC/USDT 1.5%"
print("발췌 주소 제거 통과")
# 기간·보상이 그림에만 있는 국내 공지: 그림 설명문(alt)을 함께 읽음 (로고·아이콘 설명문은 제외)
_sp = lambda h: C.soup_text(C.BeautifulSoup(h, "html.parser"))
_t = _sp('<div><img alt="코인원 로고"><img alt="이벤트 기간 2026. 12. 24. (목) 11:00 ~ 2026. 12. 27. (일) 23:59 APEPE 5천 원 이상 거래하면 보상"><p>유의사항</p><img alt="share icon 24"></div>')
assert "2026. 12. 27. (일) 23:59" in _t and "로고" not in _t and "icon" not in _t, _t
_c = _f("coinone", _t, "[12월 4주 목요 코인 페스타] APEPE 5천 원 이상 거래하면 100% 혜택 드려요!")
assert _c["period_kst"] == "2026-12-24 11:00 ~ 2026-12-27 23:59 (KST)", _c
print("그림 설명문 읽기 통과")
# 국문 날짜 표기와 시간대: 시간대가 안 적힌 국문 공지는 한국 시간
_k = "이벤트 안내입니다. 아래 내용을 확인하고 참여해 주세요. 기간은 다음과 같습니다. "
for _a, _b in (("2026. 12. 24. (목) 11:00 ~ 2026. 12. 27. (일) 23:59", "2026-12-24 11:00 ~ 2026-12-27 23:59 (KST)"), ("2026. 12. 24. (목) 11:00 ~ 12. 27. (일) 23:59", "2026-12-24 11:00 ~ 2026-12-27 23:59 (KST)"),
               ("2026년 06월 15일(월) 00:00:00 ~ 2026년 06월 24일(수) 23:59:59", "2026-06-15 00:00 ~ 2026-06-24 23:59 (KST)"), ("2026년 12월 29일 오전 11시 ~ 1월 5일 오후 6시 30분", "2026-12-29 11:00 ~ 2027-01-05 18:30 (KST)"),
               ("2026.12.17 10:00 ~ 2026.12.20 23:59", "2026-12-17 10:00 ~ 2026-12-20 23:59 (KST)")):
    assert AZ2.kst_period(_k + _a) == _b, (_a, AZ2.kst_period(_k + _a))
assert AZ2.kst_period("Campaign Period: 2026-12-16 09:00 to 2026-12-22 09:00").startswith("2026-12-16 18:00 ~ 2026-12-22 18:00 (KST)")
print("국문 날짜 표기 통과")
# 코인원: 공지 화면에 실려 오는 목록 데이터의 이벤트 기간 (본문에는 기간이 그림으로만 있음)
_h = r"""<a href="/info/notice/6073">이벤트 [12월 4주 목요 코인 페스타] APEPE 5천 원 이상 거래하면 100% 혜택 드려요! 2026-12-24</a><a href="/info/notice/6055">이벤트 코인원에 오신 걸 환영해요! 미션 성공하고 총 30,000P 받아요 2026-12-17</a><a href="/info/notice/6078">입출금 만트라 출금 일시 중단 안내 2026-12-23</a>
<script>self.__next_f.push([1,"{\"id\":6073,\"category\":\"이벤트\",\"subCategory\":\"일반 이벤트\",\"title\":\"APEPE\",\"isRegularEvent\":false,\"eventPeriod\":{\"startDate\":\"$D2026-12-24T01:00:00.000Z\",\"endDate\":\"$D2099-12-27T14:59:00.000Z\"},\"pinPeriod\":null},{\"id\":6055,\"category\":\"이벤트\",\"title\":\"환영\",\"isRegularEvent\":true,\"eventPeriod\":{\"startDate\":\"$undefined\",\"endDate\":\"$undefined\"}}"])</script>"""
_p = C.coinone_periods(_h); assert set(_p) == {"6073"} and _p["6073"]["period_kst"] == "2026-12-24 10:00 ~ 2099-12-27 23:59 (KST)", _p
class _H:
    text = _h
_hg = C.http_get; C.http_get = lambda u, **k: _H()
_i = C.src_coinone(); C.http_get = _hg
assert [("chan" in x, x.get("api_event")) for x in _i] == [(True, True), (False, True), (False, None)] and not any("label" in x for x in _i), _i
_tmp = Path(tempfile.mkdtemp()); _keep = {k: getattr(C, k) for k in ("DATA", "EVENTS_FILE", "STATUS_FILE", "STATE_FILE", "SKIP_FILE", "QUEUE_FILE")}
for k, n in (("DATA", ""), ("EVENTS_FILE", "events.json"), ("STATUS_FILE", "status.json"), ("STATE_FILE", "s.json"), ("SKIP_FILE", "skip.json"), ("QUEUE_FILE", "q.json")): setattr(C, k, _tmp / n if n else _tmp)
_co = lambda: [dict(x) for x in _i]
_e, _, _ = C.collect({"coinone": _co}, fetch_detail=lambda u, ex="": "이벤트 코드 등록 이후 발생한 거래만 인정됩니다. 이벤트 기간 내(2026. 12. 31. (목) 23:59까지) 인증해야 합니다.")
_x = next(e for e in _e if e["url"].endswith("6073")); assert _x["end"] == "2099-12-27" and _x["period_basis"].startswith("코인원 공지 데이터") and "chan" not in _x, _x
_x.update(end="2026-12-31", period_kst="시작일 미기재 ~ 2026-12-31 23:59 (KST)"); C.save_json(C.EVENTS_FILE, _e)
_e, _, _ = C.collect({"coinone": _co}, fetch_detail=lambda u, ex="": ""); _x = next(e for e in _e if e["url"].endswith("6073"))
assert _x["period_kst"] == "2026-12-24 10:00 ~ 2099-12-27 23:59 (KST)", _x  # 이미 올라간 이벤트도 거래소 데이터로 바로잡음
for k, v in _keep.items(): setattr(C, k, v)
shutil.rmtree(_tmp)
print("코인원 기간 데이터 통과")
_ce = [{"id": "d1", "ex": "korbit", "curated": True, "url": "https://digitalx.miraeasset.com/info/fee", "title": "수수료 무료", "end": _D(200), "check": "ok"}]
C.check_curated(_ce, lambda u, ex="": "수수료 안내 | 디지털엑스"); assert _ce[0]["check"] == "" and _ce[0]["checked"], _ce  # 못 읽었는데 'ok'로 두지 않음
print("직접 정리본 대조 실패 처리 통과")
# 꾸밈 태그로 쪼개진 숫자 (OKX: 73,000 USDT가 '7 3,000 USDT'로 읽혀 3,000으로 잘못 보이던 문제)
assert _sp('<table><tr><td><p><span>7</span><span>3,000 USDT</span></p></td><td>5</td></tr></table>') == "73,000 USDT 5"
assert _sp('<p><b>0</b><span>:00 am UTC on December 15, 2026</span></p><p>up to <b>2</b>.0<i>%</i></p>') == "0:00 am UTC on December 15, 2026 up to 2.0 %"
assert _sp('<div><span>Published on Sep 10, 2026</span><span>2 min read</span></div>') == "Published on Sep 10, 2026 2 min read"
assert _sp('<p>1<br>3,000 USDT</p><tr><td>1st 1</td><td>3,000</td></tr><li><b>Top 5</b> <span>100 USDT</span></li>') == "1 3,000 USDT 1st 1 3,000 Top 5 100 USDT"
print("쪼개진 숫자 붙이기 통과")
_o = []; C._rich_text({"child": [{"child": [{"text": "Share 7"}, {"text": "3,000 USDT", "bold": True}, {"text": " today"}]}, {"child": [{"text": "Rank 1"}]}, {"child": [{"text": "3,000"}]}]}, _o)
assert " ".join(_o) == "Share 73,000 USDT  today Rank 1 3,000", _o
print("바이낸스 쪼개진 숫자 통과")
assert _sp('<table><tr><td><p>0<!-- -->:00 am UTC on December 15, 2026</p></td><td><p>7<!-- -->3,000 USDT</p></td></tr></table><p>Share <!-- -->5<!-- --> USDT</p>') == "0:00 am UTC on December 15, 2026 73,000 USDT Share 5 USDT"
print("빈 주석으로 쪼개진 글자 통과")
# 정리 지연 경고: 공지가 올라온 시각이 아니라 '정리 대기'가 시작된 시각부터 셈
_au = lambda w: audit.run([{"id": "o1", "ex": "okx", "url": "u", "title": "Hold to Earn", "end": "2099-01-02", "period_kst": "2026-12-15 09:00 ~ 2099-01-02 09:00 (KST)", "addedAt": "2026-12-20T09:00:00+09:00", "wait_from": w,
                            "strategy": {"summary": "s", "verdict": "선택", "note": "more"}}], {"sources": {}}, {"notes": [{"id": "o1"}]}, "2026-12-24T16:00:00+09:00")
assert _au("2026-12-24T15:00:00+09:00")["ok"] and not _au("2026-12-22T15:00:00+09:00")["ok"]
print("정리 지연 기준 통과")
# 이벤트 이름이 따옴표로 묶여 있지 않은 기사 3건도 1건으로 (디지털엑스 금 토큰 이벤트가 3건으로 올라온 문제)
_ns = lambda i, t, **k: {"id": i, "ex": "korbit", "title": t, "src": "언론 보도(x)", "posted": "2026-12-24", **k}
_n3 = [_ns("a", "디지털엑스, 실물연계자산 서비스 개설 기념 7000만원 규모 이벤트 실시"), _ns("b", "디지털엑스, RWA 섹션 출시 기념 금 토큰 지급 이벤트"), _ns("c", "디지털엑스, RWA 섹션 열고 금토큰 이벤트…총상금 7000만 규모"),
       _ns("d", "디지털엑스, 비트코인 순입금 고객에 1만원 리워드")]
C.dedupe_news(_n3); assert [e["id"] for e in _n3 if not e.get("excluded")] == ["a", "d"], [(e["id"], e.get("excluded")) for e in _n3]
_n4 = [_ns("a", "디지털엑스, 실물연계자산 서비스 개설 기념 7000만원 규모 이벤트 실시"), _ns("b", "디지털엑스, RWA 섹션 출시 기념 금 토큰 지급 이벤트"),
       _ns("z", "디지털엑스 골드 위크 챌린지(RWA·금 토큰) — 퀴즈 추첨, 총 7,000만 원", curated=True, end="2099-01-06")]
C.dedupe_news(_n4); assert [e["id"] for e in _n4 if not e.get("excluded")] == ["z"], _n4
_n5 = [{"id": "p", "ex": "bithumb", "title": "빗썸, 신규 회원 최대 7만원 이벤트", "src": "언론 보도(y)", "posted": "2026-12-24"}, {"id": "q", "ex": "bithumb", "title": "빗썸, 이더리움 거래 고객에 총 3억원 경품", "src": "언론 보도(y)", "posted": "2026-12-24"}]
C.dedupe_news(_n5); assert not any(e.get("excluded") for e in _n5), _n5
_n6 = [_ns("a", "디지털엑스, 금토큰 거래 이벤트 열어"), _ns("b", "디지털엑스, 비트코인 거래 이벤트 열어"), _ns("c", "디지털엑스, 금토큰 거래 이벤트 열어", posted="2027-03-02"),
       _ns("z", "디지털엑스 골드 위크 챌린지(RWA·금 토큰) — 퀴즈 추첨, 총 7,000만 원", curated=True, start="2026-12-24", end="2099-01-06"), _ns("y", "디지털엑스 비트코인 순입금 이벤트", curated=True, start="2026-12-24", end="2099-01-06")]
C.dedupe_news(_n6); assert [e["id"] for e in _n6 if not e.get("excluded")] == ["b", "c", "z", "y"], [(e["id"], e.get("excluded")) for e in _n6]
print("언론 기사 묶기 통과")
# 게이트 기간 보충 2: 공식 발표를 인용한 속보 (PANews 공개 검색) — 2026-12-24 실제 기사
import gate_news as GN
_pa = lambda i, at, t, d: {"article": {"id": i, "publishedAt": at, "title": t, "desc": d}}
_arts = [_pa("a", "2026-12-22T10:48:35.529Z", "Gate 将上线 Starpower (STAR) 并推出 CandyDrop 第 199 期活动，参与分享 4,142,858 STAR", "PANews 12月22日消息，据官方公告，Gate 将于 12 月 23 日 18:00（UTC+8）上线 Starpower (STAR) 现货交易，并将于 19:00 (UTC+8) 在闪兑平台上线 Starpower (STAR) 。Gate CandyDrop 将于 2026 年 12 月 23 日 18:00 至 2027 年 1 月 8 日 18:00（UTC+8）开启第 199 期活动：CandyDrop x Starpower (STAR)。"),
         _pa("b", "2026-12-22T08:38:33.826Z", "Gate 将上线 Clovis Network (CLO) 并推出 CandyDrop 第 198 期活动，参与分享 2,317,073 CLO", "据官方公告，Gate 将于 12 月 24 日 16:00（UTC+8）首发上线 Clovis Network (CLO) 现货交易。Gate CandyDrop 将于 2026 年 12 月 24 日 16:00 至 2027 年 1 月 7 日 16:00（UTC+8）开启第 198 期活动"),
         _pa("c", "2026-12-21T08:51:00.000Z", "Gate 理财加息狂欢第 2 期已开启，USDT、BTC、ETH、XAUT 理财最高年化10%", "活动时间为 12 月 21 日 16:00 至 2027 年 1 月 4 日 16:00（UTC+8）"),
         _pa("d", "2026-12-23T09:28:00.000Z", "数据：Gate 英伟达（NVDA）永续合约持仓规模达 1.18 亿美元，位列全球 CEX 第二", "x"), _pa("e", "2026-12-23T09:28:00.000Z", "Gateway 发布新版本", "x")]
class _PR:
    def raise_for_status(s): pass
    def json(s): return {"items": _arts}
_nw = GN.fetch(lambda *a, **k: _PR(), "2026-12-14T00:00:00.000Z"); assert [a["id"] for a in _nw] == ["a", "b", "c", "d"], _nw
_nt = [{"id": 103432, "title": "Gate to List Starpower (STAR) for Spot Trading and Launch CandyDrop start the CandyDrop airdrop event (#199).", "cn": "Gate 将上线 Starpower (STAR) 现货交易、闪兑交易并开启 CandyDrop — 并开启第 199 期 CandyDrop 空投活动。", "posted": "2026-12-22"},
       {"id": 103429, "title": "Gate to List Clovis Network (CLO) along with CandyDrop Airdrop #198.", "cn": "Gate 将上线 Clovis Network (CLO) 现货交易、闪兑交易并开启 CandyDrop — 第 198 期 CandyDrop", "posted": "2026-12-22"},
       {"id": 103409, "title": "Gate Earn Rate-Up Fest Round 2", "cn": "Gate 理财加息狂欢第 2 期：USDT、BTC、ETH、XAUT 理财最高 10% 年化 — 简介", "posted": "2026-12-21"},
       {"id": 103454, "title": "Dual Investment Phase 13: Earn $100 Daily", "cn": "双币投资打卡十三期：每日领 $100 — 简介", "posted": "2026-12-23"}]
_mn = GN.match(_nw, _nt); assert {k: [a["id"] for a in v] for k, v in _mn.items()} == {"103432": ["a"], "103429": ["b"], "103409": ["c"]}, _mn
assert GN.period_of(_mn["103432"][0])["period_kst"] == "2026-12-23 19:00 ~ 2027-01-08 19:00 (KST)" and GN.period_of(_mn["103429"][0])["period_kst"] == "2026-12-24 17:00 ~ 2027-01-07 17:00 (KST)"
assert GN.period_of(_mn["103409"][0])["period_kst"] == "2026-12-21 17:00 ~ 2027-01-04 17:00 (KST)" and GN.period_of(_nw[3]) is None
assert GN.period("活动时间为 10:00 (UTC) 12 月 21 日 16:00 至 12 月 24 日 16:00", "2026-12-21T00:00:00Z") is None  # 다른 시간대가 섞이면 쓰지 않음
_gx = C._gate_ann_items([{"id": 103432, "title": "Gate to List Starpower (STAR) for Spot Trading and Launch CandyDrop", "brief": "Gate will list Starpower (STAR) spot trading and start the CandyDrop airdrop event (#199)."}], {"news": {"103432": _mn["103432"]}})
assert _gx[0]["chan"]["end"] == "2027-01-08" and "[언론 보도 12-22]" in _gx[0]["body"] and C.GATE_PART.search(_gx[0]["body"]), _gx
_nm = [{"id": 103472, "title": "A-Share & HK Stocks Futures Challenge", "cn": "A 股港股合约挑战：首单有礼，交易瓜分 50,000 USDT — 聚焦 AI", "posted": "2026-12-24"},
       {"id": 103468, "title": "Gate Web3 New Year Futures", "cn": "Gate Web3 跨年合约巅峰赛：合约争锋，瓜分 10,000 USDT — 开启", "posted": "2026-12-24"}]
_na = {"id": "o1", "at": "2026-12-24T08:43:00Z", "press": "오데일리", "title": "机器人概念股走强，Gate 某合约涨近 8%", "text": "赛事 12 月 25 日 02:30 至 12 月 26 日 02:30（UTC+8）。Gate 于 2026 年 12 月 24 日 16:00 至 2027 年 1 月 7 日 16:00（UTC+8）推出 “A 股港股合约挑战 ”，总奖池达 50,000 USDT。"}
_nr = GN.match([_na], _nm); assert list(_nr) == ["103472"] and GN.period_of(_nr["103472"][0])["period_kst"] == "2026-12-24 17:00 ~ 2027-01-07 17:00 (KST)" and "오데일리" in GN.period_of(_nr["103472"][0])["basis"], _nr
assert GN.core_name("跨年带单挑战开启，跟单量达标享阶梯奖励，带单交易再分 8,000 USDT") == "跨年带单挑战" and not GN.match([{**_na, "text": "A 股港股合约挑战与跨年合约巅峰赛同步开启，12 月 24 日 16:00 至 12 月 30 日 16:00（UTC+8）。"}], _nm)
print("속보 기간 보충 통과")
# 중문 공식 채널: 기간이 적힌 큰 행사 글만 공지와 잇기 (2026-12-24 실제 글)
_zp = {"id": 5001, "at": "2026-12-24T08:26:07", "art": [], "text": "🎅 今年平安夜，换你送圣诞老人一程！\nGate 双旦嘉年华正式开启 🎄\n和全球用户一起点亮沿途 5 站，逐站解锁最高 100,000 USDT 现金奖池！\n🗓 活动时间\n2026 年 12 月 24 日 16:00 至 2027 年 1 月 13 日 16:00（UTC+8）"}
_zx = GN.from_post(_zp); assert GN.period_of(_zx)["period_kst"] == "2026-12-24 17:00 ~ 2027-01-13 17:00 (KST)" and "중문 채널" in GN.period_of(_zx)["basis"], _zx
_za = _nt + [{"id": 103475, "title": "Gate Holiday Season Carnival: Help Santa Unlock Up to 100,000 USDT in Cash", "cn": "Gate 双旦嘉年华，助力圣诞老人之旅，解锁最高 100,000 USDT 现金奖池 — 圣诞启程，新年同行。", "posted": "2026-12-24"}]
assert list(GN.match([_zx], _za)) == ["103475"] and list(GN.match([{**_zx, "art": ["103454"]}], _za)) == ["103454"] and not GN.match([{**_zx, "art": ["1", "2"]}], _za)
_gx = C._gate_ann_items([{"id": 103475, "title": "Gate Holiday Season Carnival: Help Santa Unlock Up to 100,000 USDT in Cash", "brief": "x" * 90}], {"news": {"103475": [_zx]}})
assert _gx[0]["chan"]["end"] == "2027-01-13" and "[공식 채널 12-24]" in _gx[0]["body"], _gx
print("중문 공식 채널 통과")
# 원문 지문: 띄어쓰기만 바뀌어 3,000자 자르는 곳이 밀린 것은 같은 원문, 숫자가 바뀐 것은 다른 원문 (2026-12-24 비트겟 6건·OKX 1건이 헛되이 다시 대기열에 오름)
_lt = "Campaign rules . " + " ".join(f"Step {i} , trade {i * 37} USDT and claim ." for i in range(130))
_ls = _lt.replace(" ,", ",", 25)
_ev = {"title": "Long campaign notice", "ex": "bitget"}; C.set_note_source(_ev, _lt); _k0 = _ev["nkey"]
assert len(AZ.note_text("Long campaign notice", _lt)) == 3000 and AZ.note_key("Long campaign notice", _ls) != _k0  # 지문만 보면 달라짐
C.set_note_source(_ev, _ls); assert _ev["nkey"] == _k0, _ev["nkey"]
C.set_note_source(_ev, _ls.replace("trade 74 USDT", "trade 75 USDT")); assert _ev["nkey"] != _k0
print("원문 지문 비교 통과")
# 본문을 아직 못 읽은 게이트 공지 목록: 기간을 모르는 것 먼저, 새 공지부터. 이미 읽었거나 끝난 것·다른 거래소는 제외
_bf, C.BODIES_FILE = C.BODIES_FILE, tmp / "fetched_bodies.json"
_gu = "https://www.gate.com/announcements/article/%d"
C.save_json(C.BODIES_FILE, {_gu % 5: "읽음"})
_g = lambda n, **k: {"id": f"g{n}", "ex": "gate", "src": "공식 API (Gate 공지)", "url": _gu % n, "title": "Trade to Share 50,000 USDT", "posted": C.today_str(), **k}
assert C.gate_need([_g(1, end="2099-01-01"), _g(2), _g(3), _g(4, end="2020-01-01"), _g(5), _g(6, src="공식 API (Gate Launchpool)"), {**_g(7), "url": "https://www.gate.com/launchpool?pid=1"}]) == [3, 2, 1]
C.BODIES_FILE = _bf
import datetime as _dt
import notes as _NB
_NB.DATA = tmp
_d0 = C.now_kst().date(); _en = lambda d: f"{d:%B} {d.day}, {d.year}"
_body = f"Period: {_en(_d0)}, 08:00 UTC to {_en(_d0 + _dt.timedelta(days=9))}, 08:00 UTC\nWho: Verified users who register with Join Now.\nWhat to do: Trade the listed futures pairs during the event.\nRewards: Total 50,000 USDT. 2,000 USDT of volume pays 10 USDT, first-come, first-served.\nNotes: Vouchers arrive within 14 business days after the event ends."
C.save_json(tmp / "events.json", [_g(2, id="gate-x2", cat="거래량 이벤트")]); C.save_json(tmp / "gate_need.json", [2, 9]); C.save_json(tmp / "fetched_bodies.json", {}); C.save_json(tmp / "fetch_queue.json", {"notes": [{"id": "gate-x2", "key": "old", "title": "t", "text": "요약"}], "titles": []})
assert [n for n, _ in _NB.gate_need()] == [2]
for _x, _w in ((_body.replace("50,000", "70,000"), "제목의 금액"), (_body.replace(str(_d0.year), "2024").replace(str(_d0.year + 1), "2025"), "공지일"), (_body.replace("Who:", "People:"), "'Who:' 줄 없음"), (_body + " https://www.gate.com/x", "주소"), (_body[:150], "자")):
    assert any(_w in p for p in _NB.save_bodies({"2": _x})[1]["2"]), (_w, _NB.save_bodies({"2": _x}))
assert _NB.save_bodies({"9": _body})[1] == {"9": ["목록에 없는 번호"]}
_ok, _bad = _NB.save_bodies({"2": _body}); assert _ok == ["2"] and not _bad and not _NB.gate_need(), _bad
_qi = C.load_json(tmp / "fetch_queue.json", {})["notes"]; assert len(_qi) == 1 and _qi[0]["key"] != "old" and "(KST)" in _qi[0]["period"], _qi
_ge = _g(2, id="gate-x2"); C.fill_period(_ge, _body); C.analyze(_ge, _body); assert _ge["nkey"] == _qi[0]["key"] and _ge["period_kst"] == _qi[0]["period"], (_ge, _qi)  # 수집기가 다음 회차에 만드는 값과 같아야 정리본이 이어짐
assert not _NB.check_body(_g(2), _body.replace(f"to {_en(_d0 + _dt.timedelta(days=9))}, 08:00 UTC", "to not stated"))  # 종료일이 없는 공지
print("게이트 본문 저장 통과")
_bd = C.brief_detail({"period_kst": "2026-12-24 17:00 ~ 2027-01-14 17:00 (KST)"}, "Period: December 24, 2026, 08:00 UTC to January 14, 2027, 08:00 UTC\nWho: Verified users. Subaccounts excluded.\nWhat to do: Trade 2,000 USDT.\nNew ETF traders: 100 USDT pays 10 USDT.\nRewards: 10 USDT each.\nNotes: First-come.")
assert [x["h"] for x in _bd] == ["기간", "대상", "할 일", "보상", "유의사항"] and _bd[0]["items"][0].endswith("(KST)") and _bd[1]["items"] == ["Verified users.", "Subaccounts excluded."] and _bd[2]["items"][1].startswith("New ETF traders:"), _bd
assert not C.brief_detail({}, "Period: December 4, 2026. KYC. Trade.") and not C.brief_detail({}, "Dear users,\nWho: a\nRewards: b\nNotes: c")
# notes.py next: 이미 올린 것은 빼고, 글자 수에서 끊고, 남은 건수를 알린다
import importlib.util as _iu, tempfile as _tf, json as _j, pathlib as _pl
_s = _iu.spec_from_file_location("notes_next", _pl.Path(__file__).resolve().parents[1] / "scripts" / "notes.py"); _n = _iu.module_from_spec(_s); _s.loader.exec_module(_n)
_n.DATA = _pl.Path(_tf.mkdtemp())
_w = lambda f, d: (_n.DATA / f).write_text(_j.dumps(d, ensure_ascii=False), encoding="utf-8")
_w("fetch_queue.json", {"at": "2026-12-25T01:12:46+09:00", "titles": [{"url": "u1", "title": "A"}, {"url": "u2", "title": "B"}],
                        "notes": [{"id": f"x{k}", "key": f"k{k}", "title": f"T{k}", "text": "가" * 3000} for k in range(20)]})
_w("notes.json", {"x0": {"key": "k0", "at": "2026-12-25 01:30"}, "x1": {"key": "k1", "at": "2026-12-24 20:00"}, "x2": {"key": "옛것", "at": "2026-12-25 01:30"}})
_w("titles_ko.json", {"u1": "가"})
_o = _n.show(25)
assert "=== x0\n" not in _o and "=== x1\n" in _o and "=== x2\n" in _o, "이미 올린 것만 빠져야 한다"
assert len(_o) < 30_000 and "전체 대기 19건" in _o and "남은 " in _o, "글자 수에서 끊고 남은 건수를 알려야 한다"
assert "u2 | B" in _o and "u1 | A" not in _o

print("공지 요점 표시 통과")
