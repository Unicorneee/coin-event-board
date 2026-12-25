"""뽑은 사실로 판정(추천·소액만·선택·비추천)과 할 일·비용 문구를 만든다.
읽기 규칙을 바꾸면 VERSION을 올린다(기존 이벤트를 다시 읽게 하는 값)."""
from __future__ import annotations

import datetime as dt
import re

from facts import _fmt, reg_deadline, signals, STABLE
from times import KST

VERSION = 20  # 규칙이 바뀌면 올림 → 기존 이벤트 재분석


FOREIGN = {"binance", "bybit", "okx", "bitget", "gate"}


def pool_strategy(token: str, pools: list) -> dict:
    """공식 API로 받은 런치풀 값만으로 만든 전략. pools: [{"coin", "apr", "max", "need"(필요 최근 거래량, 없으면 0)}]"""
    is_usd = lambda c: bool(re.fullmatch(r"USDT|USDC|USD1|FDUSD|USDE|GUSD|USDG", c.upper()))
    usd = sorted((p for p in pools if is_usd(p["coin"])), key=lambda p: (bool(p["need"]), -p["apr"]))
    own = [p for p in pools if p["coin"].upper() == token.upper()]
    oth = [p for p in pools if p not in usd and p not in own]
    need = lambda p: f"최근 거래량 {_fmt(p['need'])} USDT 이상 필요" if p["need"] else "거래량 조건 없음"
    verdict, steps, risks = "선택", [], ["보상 토큰 가격 급락", "참여자가 늘면 실제 이율 하락"]
    if usd:
        p = usd[0]
        verdict = "추천" if p["apr"] >= 5 and not p["need"] else "선택"
        summary = f"{p['coin']} 풀(연 {p['apr']:g}%, {need(p)})이 원금 변동이 가장 작음"
        steps = [f"{p['coin']} 풀 참여 조건 확인: {need(p)}", "조건이 되면 한도 안에서 예치", "받은 토큰은 바로 팔지 미리 정해 두기"]
        capital = f"예치금 × 연 {p['apr']:g}% × 일수/365 (이율은 참여 총액에 따라 변동)"
    elif oth:
        names = "·".join(p["coin"] for p in oth)
        summary = f"{names}를 이미 갖고 있을 때만 — 달러 코인 풀이 없고, 보상 때문에 새로 사면 가격 위험이 더 큼"
        steps = [f"{p['coin']} 풀: 연 {p['apr']:g}%, {need(p)}" for p in oth] + ["보유 중인 코인만 예치하고 받은 토큰은 매도 시점을 미리 정하기"]
        capital = "보유 코인 예치 (해지 가능) · 보상 = 예치 비중 × 풀 총량"
    else:
        summary = f"{token} 풀만 있음 — {token}를 이미 갖고 있을 때만 예치"
        steps = [f"보유 중인 {token}만 예치"]
        capital = "보유 코인 예치 · 보상 = 예치 비중 × 풀 총량"
    if own and (usd or oth):
        risks.insert(0, f"{token} 풀은 표시 이율(연 {own[0]['apr']:g}%)이 높아 보여도 {token} 가격이 떨어지면 손실")
    reasons = [f"{p['coin']} 풀 연 {p['apr']:g}% · {need(p)}" for p in usd + oth + own][:4]
    return {"verdict": verdict, "summary": summary, "steps": steps[:4], "capital": capital, "risks": risks, "reasons": reasons}


def build_strategy(ev: dict, text: str = "", today: dt.date | None = None) -> dict:
    today = today or dt.datetime.now(KST).date()
    title = ev.get("title", "")
    cat = {"퀴즈·출석": "퀴즈", "에어드롭·보유": "에어드롭", "거래대회(순위)": "거래대회", "신규·복귀": "신규가입",
           "추천인": "추천", "런치풀": "에어드롭", "거래량 이벤트": "거래대회"}.get(ev.get("cat", "기타"), ev.get("cat", "기타"))
    sg = signals(text or " ".join(" ".join(d.get("items", [])) for d in ev.get("detail") or []), title)
    reasons, steps, risks = [], [], []
    daily_info = None
    verdict, summary, capital = "선택", "", ""

    days_left = None
    if ev.get("end"):
        try:
            days_left = (dt.date.fromisoformat(ev["end"]) - today).days
        except ValueError:
            pass

    if days_left is not None and days_left < 0:
        return {"verdict": "종료", "summary": "이미 종료된 이벤트", "steps": [], "capital": "", "risks": [],
                "reasons": [f"종료일 {ev['end']} 경과"], "auto": True, "rule": True, "v": VERSION,
                "at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")}
    if sg.get("korea_out"):
        return {"verdict": "비추천", "summary": "공지가 한국 이용자를 대상에서 제외함 — 참여 불가", "steps": ["참여하지 않기 (보상이 취소될 수 있음)"],
                "capital": "해당 없음", "risks": ["제외 국가에서 참여하면 보상 취소·계정 제한 가능"], "must": False,
                "reasons": ["원문의 제외 국가 목록에 한국(South Korea) 포함"], "auto": True, "rule": True, "v": VERSION,
                "at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")}
    vip = re.search(r"\bVIP\b", title) and not re.search(r"non-VIP|all users", title, re.I)
    if re.search(r"affiliate", title, re.I):
        verdict = "비추천"
        summary = "제휴사(어필리에이트) 전용 — 일반 이용자는 대상이 아님"
        steps = ["제휴사로 등록된 계정일 때만 원문 조건 확인"]
        capital = "해당 없음"
        reasons.append("제휴사 전용")
    elif sg.get("whale"):
        w = sg["whale"]
        verdict = "비추천" if w >= 100_000 else "선택"
        summary = f"최소 {_fmt(w)} USDT 규모(순입금·예치)가 필요한 혜택" + (" + 기간 묶임(락업)" if sg.get("lock") else "") + " — 소액이면 표시된 최고 이율을 받을 수 없음"
        steps = [f"{_fmt(w)} USDT 이상을 원래 예치할 계획일 때만 원문의 등급별 이율·한도 확인", "소액이면 같은 거래소의 일반 예치(상시 이율)와 비교"]
        capital = f"최소 {_fmt(w)} USDT"
        reasons.append(f"최소 금액 {_fmt(w)} USDT" + (" — 개인 소액 기준으로 과도" if w >= 100_000 else ""))
        risks = ["중도 해지 시 우대 이율 상실"] if sg.get("lock") else []
    elif cat == "추천" and not re.search(r"candy", title, re.I):
        verdict = "소액만"
        summary = "친구가 가입·거래까지 해야 보상 — 실제로 초대할 사람이 있을 때만 의미 있음"
        steps = ["이벤트 등록 후 내 추천 코드로 초대", "친구의 인정 조건(본인확인·최소 거래액) 확인"]
        capital = "내 비용 없음 (친구 쪽 거래 필요)"
        reasons.append("친구 초대형")
        risks = ["친구가 조건을 못 채우면 보상 없음"]
    elif re.search(r"lead (?:trader|trading)", title, re.I):
        verdict = "선택"
        summary = "리드 트레이더(내 매매를 남이 복사하게 하는 사람) 전용 — 활동하지 않으면 패스"
        steps = ["리드 트레이더 등록 여부 확인", "등록자라면 공지의 거래일·팔로워 조건 확인"]
        capital = "본인 매매 자본 (손실 가능)"
        reasons.append("리드 트레이더 전용")
        risks = ["본인 매매 손실"]
    elif vip:
        verdict = "비추천"
        summary = "VIP 등급(대량 거래·예치 고객) 대상 — 이미 VIP가 아니면 등급을 맞추려고 거래를 늘릴 가치가 없음"
        steps = ["내 VIP 등급 확인 — 이미 해당되면 원문 조건 확인", "아니면 패스"]
        capital = "VIP 등급 조건(거래량·예치금)"
        reasons.append("VIP 대상")
    elif re.search(r"\bloan\b|\bborrow|대출", title, re.I):
        verdict = "선택"
        summary = "대출 이자·수수료 할인 — 원래 코인 담보대출을 쓸 계획이 있는 사람에게만 의미 있음"
        steps = ["할인율·대상 담보·대출 한도 확인", "이벤트 때문에 새로 빌리지 않기"]
        capital = "대출 이자·수수료 + 담보 코인"
        reasons.append("대출 할인형")
        risks = ["담보 가격 하락 시 청산·추가 담보", "상환 지연 비용"]
    elif re.search(r"dual investment|이중 투자|듀얼 (?:투자|인베스트)", title, re.I):
        verdict = "선택"
        summary = "듀얼 투자는 만기 가격에 따라 다른 코인으로 돌려받을 수 있는 상품(원금 보장 아님) — 구조를 알고 원래 쓰는 사람만"
        steps = ["목표가·만기와 정산 코인 확인", "보너스 조건(첫 가입 여부·최소 가입액) 확인", "보너스만 보고 가입하지 않기"]
        capital = "가입 금액 — 만기 정산 결과에 따라 손실 가능"
        reasons.append("듀얼 투자형: 원금 비보장")
        risks = ["만기 때 가격이 떨어진 코인으로 정산될 수 있음", "만기 전 해지 불가가 일반적"]
    elif sg.get("buy") and cat in ("기타", "신규가입") and not re.search(r"\btrad(?:e|ing)\b|futures|거래", title, re.I) and not sg.get("apr"):
        b = _fmt(sg["buy"])
        verdict = "선택"
        summary = f"카드·환전으로 코인을 {b}달러어치 이상 살 계획이 있을 때만 — 결제 수수료가 보상보다 클 수 있음"
        steps = ["이벤트 등록 먼저", "결제 화면에서 카드·환전 수수료와 적용 환율 확인", f"살 계획이 있던 만큼만 구매 (최소 {b}달러)"]
        capital = f"구매액 {b}달러 이상 + 카드·환전 수수료 (산 코인은 내 자산으로 남음)"
        reasons.append(f"코인 구매·환전형: 최소 {b}달러")
        risks = ["결제 수수료·환율 차이", "산 코인의 가격 하락"]
    elif re.search(r"lifestyle|collectibles|lucky card", title, re.I):
        verdict = "소액만"
        summary = "상품·카드팩을 실제로 사야 하는 이벤트 — 원래 살 계획이 있을 때만"
        steps = ["대상 상품·최소 구매액 확인", "살 계획이 있던 것만 구매"]
        capital = "구매 금액 (되팔 때 손실 가능)"
        reasons.append("구매 조건형")
        risks = ["구매 금액 대비 보상 불확실"]
    elif (sg.get("quiz") or cat == "퀴즈") and sg.get("min_volume"):
        mv = sg["min_volume"]
        unit = "원" if mv[1] == "KRW" else mv[1]
        verdict = "추천"
        summary = f"퀴즈 미션은 무자본으로 꼭 참여, 거래 미션(최소 {_fmt(mv[0])} {unit})은 수수료 대비 판단"
        steps = ["이벤트 페이지에서 참여 신청 (한 번 신청하면 하위 미션 자동 신청인 경우가 많음)", "퀴즈 미션 먼저 완료 — 선착순이면 시작 직후",
                 f"거래 미션은 최소 {_fmt(mv[0])} {unit} 왕복 수수료가 보상 기대값보다 작을 때만"]
        capital = f"퀴즈 0원 / 거래 미션 비용 ≈ {_fmt(mv[0])} {unit} × 수수료율 × 2"
        reasons += ["퀴즈 미션: 원금 불필요", f"거래 미션 최소 거래량 {_fmt(mv[0])} {unit}"]
    elif cat == "퀴즈" or (sg.get("quiz") and cat == "기타"):
        split = re.search(r"\bshare\b|split|equally|나눠|균등", text or "", re.I)
        verdict, summary = "추천", "자본 없이 몇 분이면 끝나는 이벤트 — " + ("보상은 참가자끼리 나눠 소액일 수 있음" if split else "기간 안에 참여만 하면 됨")
        steps = ["공지의 참여 링크에서 퀴즈·게임 참여", "보상함(Rewards Hub 등)에서 기한 내 수령"]
        capital = "없음"
        reasons.append("퀴즈·학습형: 원금이 들지 않음")
    elif sg.get("min_deposit"):
        md, pct = sg["min_deposit"], sg.get("deposit_pct")
        verdict = "선택"
        summary = "다른 거래소·지갑에 이미 그 코인을 갖고 있을 때만 옮겨서 참여 — 보상 받으려고 새로 사면 가격 위험이 보상보다 큼"
        steps = ["이벤트 신청 먼저", f"기간 안에 {_fmt(md)}원 이상 순입금 (입금 − 출금 기준)", "지급일 전까지 출금하지 않기 (출금 시 미지급)"]
        capital = f"최소 {_fmt(md)}원어치 코인 입금" + (f" → 보상 약 {_fmt(md * pct / 100)}원 ({pct:g}%)" if pct else "") + " · 보유 기간 동안 가격 변동은 본인 부담"
        reasons.append(f"순입금형: 최소 {_fmt(md)}원" + (f", 입금액의 {pct:g}%" if pct else ""))
        risks = ["지급일까지 묶이는 동안 코인 가격 하락", "출금하면 보상 없음"]
    elif (sg.get("pro_rata") or re.search(r"candy|token splash|puzzle hunt|캔디", title, re.I)) and not sg.get("min_volume") \
            and re.search(r"trade|trading|거래|candy|splash|puzzle", title, re.I):
        verdict = "선택"
        summary = "거래량 비례 배분 — 대상 종목을 원래 거래한다면 등록(Join)만 해두고, 보상 때문에 거래를 늘리지는 않기"
        steps = ["이벤트 페이지에서 Join/등록 먼저 (등록 전 거래는 미집계)", "대상 종목·상품(현물/선물)과 신규 전용 풀 여부 확인", "평소 거래를 대상 종목으로"]
        capital = "보상 ≈ 풀 총액 × (내 거래량 ÷ 전체 거래량) — 소액 거래면 보상도 소액, 수수료가 더 클 수 있음"
        reasons.append("거래량 비례 배분형 (순위 경쟁 아님)")
        risks = ["수수료가 보상보다 클 수 있음"]
    elif sg.get("cashback") and not sg.get("min_volume"):
        verdict = "선택"
        summary = "대상 결제·입금 수단을 원래 쓸 계획일 때만 의미 있는 캐시백" + (" (바우처로 지급)" if re.search(r"voucher|바우처", text or "", re.I) else "")
        steps = ["이벤트 등록", "대상 결제·입금 조건과 지급 방식(현금/바우처) 확인"]
        capital = "추가 비용 없음 (원래 쓰던 소비 기준)"
        reasons.append("캐시백형")
    elif sg.get("dormant_only"):
        verdict = "선택"
        mv = sg.get("min_volume")
        if mv:
            unit = "원" if mv[1] == "KRW" else mv[1]
            summary = f"한동안 이 상품을 거래하지 않은 고객 전용 — 대상이면 가장 작은 과제({_fmt(mv[0])} {unit} 거래)만, 아니면 패스"
            steps = ["대상 조건(최근 거래 이력·가입 시점) 확인", "등록(Join) 먼저", f"가장 작은 과제 {_fmt(mv[0])} {unit}까지만 거래"]
            capital = f"비용 ≈ {_fmt(mv[0])} {unit} × 내 수수료율"
        else:
            summary = "오랫동안 거래하지 않은 고객 전용 — 대상이면 신청 후 보상 수령, 아니면 패스"
            steps = ["대상 조건(최근 거래 이력·가입 시점) 확인", "대상이면 신청 후 지급된 보상의 오픈 조건·기한 확인"]
            capital = "신청만 (오픈 조건에 거래가 붙으면 그 비용)"
        reasons.append("휴면·복귀 고객 전용")
    elif sg.get("auto_entry") and not sg.get("min_volume") and not sg.get("apr") and cat != "예치·Earn":
        verdict = "선택"
        summary = "신청 없이 평소 거래만 해도 자동 참여 — 이벤트 때문에 거래를 늘릴 필요는 없음"
        steps = ["대상 기능·종목으로 평소 거래", "보상 지급일 확인"]
        capital = "추가 비용 없음 (평소 거래 기준)"
        reasons.append("자동 참여형: 별도 신청 불필요")
    elif re.search(r"creator|streamer|square|insights|post to|first post|comment challenge|글 ?쓰|댓글", title, re.I) and not sg.get("min_deposit"):
        verdict = "선택"
        summary = "글·방송 등 콘텐츠 활동형 — 해당 활동을 하는 사람만 의미 있음, 거래로 노릴 이벤트 아님"
        steps = ["참여 등록", "공지의 게시·방송 조건(팔로워·조회수 등) 확인", "보상 지급 방식(바우처·현금) 확인"]
        capital = "거래 자본 불필요 (활동 시간)"
        reasons.append("콘텐츠 활동형")
    elif ev.get("cat") == "런치패드·청약" or re.search(r"launchpad|청약|token sale", title, re.I):
        verdict = "선택"
        summary = "신규 코인을 공모가로 사는 청약 — 배정 물량이 적고 상장 직후 가격이 공모가 아래로 갈 수도 있음"
        steps = ["보유 스냅샷 기간·필요 코인(BNB·MNT·BGB·GT 등)과 1인 청약 한도 확인", "청약 신청 → 배정분만 결제, 미배정분은 반환",
                 "상장 시각에 매도/보유 계획 미리 정하기"]
        capital = "청약 대금 (미배정분은 반환) + 스냅샷용 보유 코인의 가격 변동"
        reasons.append("런치패드·청약형: 공모가 매수 — 원금 손실 가능")
        risks = ["상장 후 공모가 하회", "스냅샷용 코인 가격 하락"]
    elif re.search(r"launchpool|런치풀|hodler|poolx|megadrop", title, re.I):
        apr = sg.get("apr")
        verdict = "선택"
        lock_c = re.search(r"\b(?:lock|stake)\s([A-Z]{2,6})\b", title, re.I)
        coin = lock_c[1].upper() if lock_c and lock_c[1].upper() not in ("STOCKS", "TOKENS", "TO") else ""
        if coin and not re.fullmatch(STABLE, coin):
            summary = f"{coin} 풀만 있음 — {coin}를 이미 갖고 있을 때만 예치 (보상 때문에 새로 사면 가격 위험이 더 큼)"
            steps = [f"1인 한도·최소 {coin} 수량 확인", f"보유 중인 {coin}만 기간 동안 예치", "받은 토큰은 상장 직후 변동이 커서 매도 시점을 미리 정하기"]
        else:
            summary = "보유 코인을 풀에 맡기고 새 토큰을 받는 방식 — 달러 코인(USDT·USDC) 풀이 있으면 원금 변동이 가장 작음" + (f" (공지 최고 연 {apr:g}%)" if apr else "")
            steps = ["풀별 대상 코인·1인 한도 확인", "이미 가진 코인이나 달러 코인 풀에만 예치", "받은 토큰은 상장 직후 변동이 커서 매도 시점을 미리 정하기"]
        capital = "예치 원금 (언제든 해지 가능한 경우가 많음) · 보상 = 예치 비중 × 풀 총량"
        reasons.append("런치풀·에어드롭형: 원금 손실 없이 보상 토큰 가격이 변수")
        risks = ["보상 토큰 가격 급락", "풀 참여자 증가로 실제 연이율 하락"]
    elif re.search(r"모으기|recurring buy|\bDCA\b|자동 매수", title, re.I):
        verdict = "소액만"
        summary = "공지의 최소 금액으로 적립식 매수를 설정해 필요 체결 횟수만 채우기"
        steps = ["이벤트 페이지에서 참여 신청 (신청 기간 확인)", "대상 코인·최소 금액으로 적립식 매수 설정", "요구 체결 횟수를 채운 뒤 해지 여부 결정", "받은 바우처·쿠폰 사용 기한 확인"]
        capital = "최소 설정 금액 × 요구 횟수 (매수한 코인은 내 자산으로 남음)"
        reasons.append("적립식 매수형: 매수한 코인은 남고 비용은 수수료 수준")
    elif not sg.get("dormant_only") and not re.search(r"welcome back|다시 오신|comeback", title, re.I) and (
            re.search(r"신규 (?:가입|회원|유저)|new users?|newcomer|환영해요|웰컴 미션|first deposit|가입하고", title, re.I)
            or (cat == "신규가입" and not re.search(r"lead trader|리드 트레이더|VIP", title, re.I))):
        verdict = "선택"
        m = re.search(r"(\d{1,2})일\(?\d*시간?\)? ?안에|누른 시각부터 (\d{1,2})일", t_all := re.sub(r"\s+", " ", text or ""))
        summary = "신규 가입자 전용 미션 — 기존 회원은 대상 아님. 신규라면 저비용 미션부터"
        steps = ["대상(가입 시점·1인 1회) 확인", "미션 시작 버튼을 누르면 개인별 참여 기간이 시작되므로 시간 여유 있을 때 시작", "포인트·쿠폰 유효기간 안에 사용"]
        capital = "소액 입금·첫 거래 수수료"
        reasons.append("신규 회원 전용")
        sg["new_only"] = False
    elif re.search(r"trade to earn|trading (?:competition|tournament|challenge)|거래 (?:미션|대회)|거래하면|랭킹전", title, re.I):
        cat = "거래대회"
    if verdict == "선택" and not summary and cat != "거래대회" and (cat == "예치·Earn" or re.search(r"hold to earn|simple earn|flash earn|earn:|staking|savings|예치|스테이킹|\bAPR\b|\bAPY\b", title, re.I) or (sg.get("apr") and not sg.get("min_volume"))):
        apr = sg.get("apr")
        capv = sg.get("apr_cap")
        stable = bool(re.search(STABLE, title)) or (capv and re.fullmatch(STABLE, capv[1] or ""))
        verdict = "추천" if apr and apr >= 5 and stable and not sg.get("lock") else "선택"
        summary = f"보너스 이율 구간 상한까지만 단기 예치" + (f" — 공지 최대 연 {apr:g}%" if apr else "")
        steps = ["공지의 보너스 이율 적용 구간(예치 상한)·대상 확인", "상한까지만 예치 — 초과분은 기본 이율", "종료일에 해지·환매 일정 확인"]
        if re.match(r"hold\b", title, re.I) and not apr and not sg.get("min_hold"):
            summary = ("달러 연동 코인을 거래소에 두기만 해도 자동 지급" if stable else "대상 코인을 이미 보유 중이면 그대로 두고 참여") + " — 기본 이율은 공지에 없어 앱에서 확인"
            capital = "보유 금액 비례 지급 · 원금은 언제든 뺄 수 있음 (제외 조건은 원문 확인)"
            steps = ["대상 코인·인정 계정 확인", "다른 달러 코인에서 바꾼 물량이 인정되는지 확인", "주간 지급 내역 확인"]
            reasons.append("보유형: 별도 예치 없이 보유량 기준 지급")
        elif sg.get("lock") and not stable and not apr:
            summary = "기간을 묶어야 하는 예치(락업) — 묶인 동안 코인 가격이 떨어져도 팔 수 없어 원래 오래 들고 갈 사람만"
            capital = "예치 원금 + 묶이는 기간의 가격 변동"
            reasons.append("락업형 예치 (가격이 변하는 코인)")
        elif sg.get("min_hold") and not apr:
            capital = f"최소 보유 {_fmt(sg['min_hold'])} USD 이상 유지" + (f" · 1인 최대 {_fmt(sg['cap_reward'][0])} {sg['cap_reward'][1]}" if sg.get("cap_reward") else "")
            reasons.append(f"보유형: 최소 {_fmt(sg['min_hold'])} USD, 보상은 보유 비중으로 일별 분배")
            summary = "대상 코인을 이미 보유 중이면 그대로 두고 참여 — 보상 받으려고 새로 사는 건 가격 위험이 더 큼"
            verdict = "선택"
        elif apr and capv:
            daily = capv[0] * apr / 100 / 365
            capital = f"상한 {_fmt(capv[0])} {capv[1]} 예치 시 하루 약 {_fmt(daily)} {capv[1]} (연 {apr:g}% 단순 계산, 실제는 변동)"
            daily_info = {"amt": round(daily, 6), "unit": capv[1]}
            reasons.append(f"공지 연이율 {apr:g}%·상한 {_fmt(capv[0])} {capv[1]}로 계산")
        elif apr:
            capital = f"예치금 × {apr:g}% × 일수/365 (공지 최대 이율 기준)"
            reasons.append(f"공지 최대 연이율 {apr:g}% (상한은 공지 확인)")
        risks = ["보너스 이율은 한도 소진 시 종료될 수 있음", "보상 코인 가격 변동"]
        if apr and not stable:
            summary += " · 가격이 변하는 코인이라 이자보다 시세 손실이 클 수 있음"
            risks.insert(0, "예치 코인 자체의 가격 하락")
        if sg.get("lock"):
            risks.append("기간 묶임(락업) 또는 중도 해지 시 우대 이율 상실")
    if summary:
        pass
    elif cat == "에어드롭" and re.search(r"hold", title, re.I):
        verdict = "선택"
        summary = "대상 자산을 이미 보유 중이면 그대로 두고 참여 — 보상 받으려고 새로 사는 건 가격 위험이 더 큼"
        steps = ["대상 자산·최소 보유액·보유 기간 확인", "등록(Join) 후 기간 끝까지 유지"]
        capital = "보유 자산 (가격 변동은 본인 부담)"
        reasons.append("보유형")
        risks = ["보유 자산 가격 하락"]
    elif cat == "에어드롭" and not sg.get("min_volume"):
        verdict = "선택"
        summary = "원금 변동이 작은 스테이블코인 풀 우선 — 보상 토큰은 수령 즉시 매도 여부 판단"
        steps = ["풀별 조건(최근 거래량 요건 등) 확인", "USDT 등 스테이블 풀에 예치", "보상 토큰 가격 추이를 보며 분할 매도"]
        capital = "예치 원금 (대부분 언제든 해지 가능)"
        reasons.append("예치·보유형 에어드롭: 원금은 유지되고 보상 토큰 가격이 변수")
        risks = ["신규 토큰 급락", "참여 조건 미충족 시 보상 없음"]
    elif cat in ("거래대회", "예측") or sg.get("min_volume") or sg.get("leaderboard"):
        mv = sg.get("min_volume")
        if mv:
            verdict = "소액만"
            unit = "원" if mv[1] == "KRW" else mv[1]
            huge = mv[0] >= (1e8 if mv[1] == "KRW" else 100_000)
            if huge:
                verdict = "비추천"
                summary = f"가장 작은 과제부터 {_fmt(mv[0])} {unit} 거래 — 개인에게는 수수료 부담이 보상보다 큼"
            else:
                summary = f"최소 과제 {_fmt(mv[0])} {unit} 거래만 채우기" + (" — 순위 경쟁은 피하기" if sg.get("leaderboard") else " — 그 이상 거래는 수수료가 보상보다 커질 수 있음")
            steps = ["공지의 등록(Join/참여하기) 버튼 먼저 클릭 — 등록 전 거래는 대부분 무효",
                     f"최소 거래량 {_fmt(mv[0])} {unit}만 채우기 (매수 후 즉시 매도, 지정가 위주)",
                     "선물·레버리지 상품이면 1배로"]
            capital = f"비용 ≈ {_fmt(mv[0])} {unit} × 내 수수료율 (매수·매도 합산 거래량 기준. 매수만 인정되면 되팔 때 수수료 추가)"
            if sg.get("cap_reward"):
                capital += f" / 1인 최대 보상 {_fmt(sg['cap_reward'][0])} {sg['cap_reward'][1]}"
            reasons.append(f"공지 최소 거래량 {_fmt(mv[0])} {unit}" + (" (개인 기준 과도)" if huge else ""))
        elif sg.get("leaderboard"):
            verdict = "비추천"
            summary = "순위 보상만 있는 대회 — 대형 거래자 위주라 개인은 수수료만 쓸 가능성이 큼"
            steps = ["참가자 전원 보상(최소 거래량 과제)이 있는지 원문에서 확인 후, 없으면 패스"]
            capital = "순위권 거래량 × 수수료율 × 2"
            reasons.append("순위 보상 위주, 최소 과제 보상 확인 안 됨")
        else:
            verdict = "선택"
            summary = "공지의 과제·보상 구조 확인 후 수수료 대비 보상이 크면 참여"
            steps = ["원문에서 과제별 보상 확인"]
            capital = "거래대금 × 수수료율 × 2"
        risks = ["거래 수수료가 보상보다 커질 수 있음", "가격 변동"]
    elif cat == "신규가입":
        verdict = "선택"
        summary = "신규 대상이면 입금·첫 거래 같은 저비용 과제만"
        steps = ["대상 조건(가입일·거래 이력) 확인", "소액 과제부터 수행"]
        capital = "소액 입금 + 첫 거래 수수료"
    elif sg.get("zero_fee") or (cat == "수수료" and re.search(r"수수료|fee", title, re.I)):
        verdict = "추천"
        summary = "평소 하던 거래를 해당 거래쌍·기간으로 옮기면 비용 절감"
        steps = ["대상 거래쌍·기간 확인", "평소 매매를 대상 거래쌍에서 실행"]
        capital = "추가 비용 없음"
        reasons.append("수수료 무료: 추가 비용 없이 혜택")
    else:
        summary = "공지 조건 확인 후 비용 대비 보상으로 판단"
        steps = ["원문 공지에서 대상·과제·보상 확인"]
        capital = "공지 확인 필요"

    # 공통 보정
    if sg.get("new_only"):
        reasons.append("신규 사용자 전용 조건 있음")
        if sg.get("first_product") and not re.search(r"new users? only|registered (?:on or )?after|sign(?:s|ed)? up for|신규 (?:가입자|회원)", re.sub(r"\s+", " ", text or "").lower()):
            reasons[-1] = "해당 상품을 처음 쓰는 사람만 (기존 회원도 안 써 봤으면 가능)"
            summary = "[첫 이용자 전용] " + summary
            risks.append("해당 상품을 이미 써 봤다면 대상 아님")
        else:
            summary = "[신규 전용] " + summary
            risks.append("기존 회원은 대상이 아닐 수 있음 — 대상 여부부터 확인")
    if sg.get("selected"):
        reasons.append("거래소가 고른 계정만 참여 가능 — 등록 버튼이 안 뜨면 대상 아님")
    rd = reg_deadline(text)
    if rd:
        if rd < today and (days_left is None or days_left >= 0):
            return {"verdict": "신청 마감", "summary": f"참여 신청이 {rd:%m-%d}에 마감됨 — 이미 신청했다면 미션만 진행",
                    "steps": ["이미 신청한 경우에만 남은 미션 수행"], "capital": "", "risks": [],
                    "reasons": [f"공지의 신청 기간 종료일 {rd} 경과 (이벤트 자체는 {ev.get('end') or '진행 중'}까지)"],
                    "auto": True, "rule": True, "v": VERSION, "at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")}
        elif ev.get("end") and rd.isoformat() < ev["end"]:
            reasons.append(f"참여 신청 마감 {rd:%m-%d} — 이벤트 종료일보다 빠름")
    if sg.get("new_bonus"):
        reasons.append("신규 이용자는 추가 보상 있음 (기존 회원도 참여 가능)")
    if sg.get("first_come"):
        reasons.append("선착순 — 늦으면 보상 소진")
        risks.append("선착순 소진")
    if sg.get("lottery"):
        reasons.append("추첨 포함 — 해당 보상의 기대값은 당첨 확률에 좌우")
        if verdict == "추천" and not sg.get("quiz"):
            verdict = "선택"
    if ev.get("ex") in FOREIGN:
        risks.append("해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인")
    elif cat in ("거래대회", "신규가입", "기타"):
        risks.append("국내 거래소 경품 5만원 초과 시 제세공과금 22%")

    # ── 강력추천: 원금 위험이 거의 없고, 기존 회원도 참여 가능하며, 보상이 확정(추첨·순위 아님)인 경우만 (의견)
    must, why = False, ""
    open_all = not (sg.get("new_only") or sg.get("dormant_only") or "신규 회원 전용" in reasons
                    or re.search(r"신규|new users?|welcome|웰컴|first[- ]time|newcomer|다시 오신|comeback", title, re.I))
    certain = not (sg.get("lottery") or sg.get("leaderboard") or sg.get("first_come"))
    stable_apr = sg.get("apr") and (sg.get("apr_cap") or ("", ""))[1] in ("USDT", "USDC", "FDUSD", "USD1") \
        or (sg.get("apr") and re.search(r"\b(?:USDT|USDC|FDUSD|USD1)\b", title))
    if open_all and verdict not in ("종료", "비추천"):
        fixed = re.search(r"(?:get|receive|earn|claim)s? (?:a |an )?\$?\d[\d,.]* ?[A-Z]{3,5}\b(?! (?:prize|reward)? ?pool)|\d[\d,]*\s?원[^.]{0,20}(?:지급|드려|드립)", f"{title} {text}")
        if cat == "퀴즈" and certain and fixed and not re.search(r"\bshare\b|split|equally|나눠|균등", text or "", re.I):
            must, why = True, "무자본 퀴즈·출석, 1인당 보상 확정"  # 풀을 나눠 갖는 퀴즈는 1인 보상이 몇십 원일 수 있어 추천까지만
        elif stable_apr and sg.get("apr", 0) >= 8 and not sg.get("lock") and ev.get("cat") in ("예치·Earn", "런치풀", "에어드롭·보유") \
                and not sg.get("min_deposit") and not sg.get("whale") and not sg.get("selected") \
                and not re.search(r"net deposit|순입금", text or "", re.I):
            must, why = True, f"스테이블코인 연 {sg['apr']:g}% — 원금 변동 거의 없음"
    if must:
        verdict = "강력추천"
        reasons.insert(0, f"강력추천 기준 충족: {why}")
    return {"verdict": verdict, "summary": summary, "steps": steps, "capital": capital, "must": must,
            "risks": list(dict.fromkeys(risks)), "reasons": reasons, "auto": True, "rule": True, "v": VERSION,
            **({"daily": daily_info} if daily_info else {}),
            "at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")}
