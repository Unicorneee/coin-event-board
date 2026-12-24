"""코인 거래소 이벤트 자동 수집기 (GitHub Actions에서 실행, AI 토큰 0).

흐름: 거래소별 공지 수집 → 이벤트만 골라냄 → 기간 추출(본문) → 분류·전략 템플릿
     → (선택) Claude API로 요약 보강 → events.json 병합 → 텔레그램 알림.
한 거래소가 실패해도 나머지는 계속 돈다. 실패 내역은 status.json에 남는다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import requests
import analyze as AZ
from bs4 import BeautifulSoup, Comment

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
EVENTS_FILE = DATA / "events.json"
STATUS_FILE = DATA / "status.json"
SKIP_FILE = DATA / "skip.json"  # 제외한 공지(종료·지역 전용·수동본 중복) — 매번 다시 읽지 않도록
BODIES_FILE = DATA / "fetched_bodies.json"  # 수집기가 직접 못 읽는 공지 본문 {url: text}
STATE_FILE = DATA / "notify_state.json"

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}
TIMEOUT = 20
MAX_DETAIL_FETCH = 40      # 한 번 실행에 본문을 읽는 새 이벤트 수 상한
MAX_AI_ENRICH = 8          # 한 번 실행에 Claude API로 보강하는 이벤트 수 상한
KEEP_ENDED_DAYS = 14       # 종료 후 이 일수가 지나면 목록에서 삭제
NEW_WINDOW_DAYS = 45       # 공지일이 이보다 오래된 미등록 공지는 바로 추가하지 않고, 아래 기간 안이면 본문을 한 번 읽어 아직 진행 중일 때만 추가
OLD_WINDOW_DAYS = 200
MAX_OLD_CHECK = 8           # 한 번 실행에 확인하는 오래된 공지 수
GATE_NO_PERIOD_DAYS = 23   # 기간을 모르는 게이트 공지를 두는 날수 (기간이 확인된 57건 중 90%가 공지 후 23일 안에 끝남)


def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def today_str() -> str:
    return now_kst().strftime("%Y-%m-%d")


def ms_to_date(ms) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, KST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def ms_to_kst(ms) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, KST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def http_get(url: str, headers=None, **kw) -> requests.Response:
    r = requests.get(url, headers={**UA, **(headers or {})}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    if "charset" not in r.headers.get("Content-Type", "").lower():
        r.encoding = "utf-8"  # 글자 표기 방식을 안 알려 주는 사이트(디지털엑스)에서 한글이 깨지지 않게
    return r


# ─────────────────────────────── 필터·분류 ───────────────────────────────
EVENT_WORDS = [
    # 영어
    "campaign", "promotion", "competition", "tournament", "challenge", "airdrop", "reward", "rewards",
    "prize", "share", "giveaway", "bonus", "earn", "apr", "launchpool", "launchpad", "candydrop",
    "hodler", "quiz", "referral", "invite", "cashback", "voucher", "trading fest", "carnival",
    "leaderboard", "lucky", "draw", "starter pack", "less in fees", "zero fee", "zero-fee", "0 fee", "usdt to support", "year-end exclusive", "mystery box", "welcome", "new user", "win ",
    # 한국어
    "이벤트", "에어드랍", "에어드롭", "리워드", "경품", "혜택", "증정", "대회", "랭킹전", "페이백",
    "캐시백", "드립니다", "추첨", "미션", "받아가세요", "챌린지", "프로모션", "랜덤박스", "수수료 무료", "수수료 완전 무료", "수수료가 완전 무료", "수수료 0",
]
EXCLUDE_WORDS = [
    "delist", "will list", "lists ", "listing:", "new listing", "maintenance", "upgrade notice",
    "copy trade now supports", "copy trading now supports", "launchpool project", "initial listing", "now support", "cash dividend", "trading pairs", "will support",
    "network upgrade", "hard fork", "suspension", "suspend", "risk warning", "adjustment",
    "점검", "상장 폐지", "거래지원 종료", "거래 지원 종료", "유의 종목", "투자유의", "입출금 일시",
    "신규 거래지원", "원화 마켓 추가", "마켓 추가", "상장 안내", "보안",
    "이벤트 종료", "종료 및 결과", "결과 안내", "당첨자", "지급 완료", "지급완료", "오지급", "연임", "징계",
    "winners", "winner announcement", "results announcement", "has concluded", "has ended", "rewards distribution",
    "share consolidation", "reverse split", "stock split", "wealth radar", "affiliate exclusive", "institutional weekly", "impact notice", "service impact", "kol introduction", "verified advertiser", "p2p school", "steam top-up",
]
REGION_WORDS = [
    "mena", "south asia", "sea ", "sea]", "southeast asia", "latam", "latin america", "eea", "europe",
    "european", " eu ", "(eu)", "nigeria", "africa", "turkey", "türkiye", "uae", "dubai", "brazil",
    "argentina", "mexico", "colombia", "vietnam", "indonesia", "philippines", "thailand", "pakistan",
    "india", "bangladesh", "cis", "ukraine", "kazakhstan", "uzbekistan", "georgia", "poland", "france",
    "italy", "spain", "germany", "japan", "australia", "balkan", "georgian", "arab", "egypt", "morocco",
    "kenya", "ghana", "region-exclusive", "region exclusive", "only for users in",
]


DONE_WORDS = ["이벤트 종료", "종료 및 결과", "결과 안내", "당첨자", "지급 완료", "지급완료", "오지급", "winners", "has concluded", "has ended",
              "rewards distribution", "delist"]
ALWAYS_WORDS = ["launchpool", "launchpad", "candydrop", "hodler", "megadrop", "airdrop", "에어드랍", "에어드롭"]
REGION_RE = re.compile(r"(?<![a-z])(" + "|".join(re.escape(w.strip(" ()]")) for w in REGION_WORDS) + r")(?![a-z])")


HARD_EXCLUDE = ["wealth radar", "share consolidation", "strategy series"]  # 프로모션 목록에 있어도 이벤트가 아닌 것


def reader_run(line: str | None = None) -> dict:
    """마지막 '공지 정리' 실행 기록. 예약 작업이 커밋 제목에 남긴 건수·게이트 본문·그 밖의 웹 열람·승인 요청 횟수를 읽는다(기록이 없으면 그 값은 뺌)."""
    if line is None:
        try:
            line = subprocess.run(["git", "log", "-1", "--grep=^data(claude)", "--format=%cI|%s"], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return {}
    at, _, text = line.partition("|")
    try:
        out = {"at": dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(KST).isoformat(timespec="seconds")}
    except ValueError:
        return {}
    for key, pat in (("n", r"정리 (\d+)건"), ("gate", r"게이트 본문 (\d+)건"), ("web", r"웹 (\d+)회"), ("ask", r"승인 (\d+)회")):
        m = re.search(pat, text)
        if m:
            out[key] = int(m[1])
    return out


# 기능 변경 안내("Gate CFD Update: Zero-Fee Mode Now Live …")는 보상 낱말이 없으면 이벤트가 아님
FEATURE_RE = re.compile(r"\bupdates?\s*:|^\s*update\b|\bupdate (?:on|to|regarding)\b|\bmode now live\b", re.I)
GAIN_RE = re.compile(r"reward|\bwin\b|\bshare\b|prize|bonus|airdrop|up to|\bearn\b|voucher|gift|raffle|draw|campaign|challenge|competition|promotion", re.I)


def is_event(title: str) -> bool:
    t = " " + title.lower() + " "
    if REGION_RE.search(t):
        return False
    if any(w in t for w in DONE_WORDS):
        return False
    if FEATURE_RE.search(title) and not GAIN_RE.search(title):
        return False
    if any(w in t for w in ALWAYS_WORDS):
        return True
    if any(w in t for w in EXCLUDE_WORDS):
        return False
    return any(w in t for w in EVENT_WORDS)


# 카테고리 (위에서부터 먼저 맞는 것). 이름은 화면 필터 칩에 그대로 쓰임
CATS = [
    ("런치패드·청약", ["launchpad", "startup", "token sale", "token subscription", " ido ", " ieo ", "청약", "코인 판매", "token sale"]),
    ("런치풀", ["launchpool", "poolx", "megadrop", "런치풀", "lock to get", "stake to earn new", "stake to get"]),
    ("에어드롭·보유", ["hodler", " hold to earn", "holding reward", "airdrop", "에어드랍", "에어드롭", "보유", "순입금"]),
    ("퀴즈·출석", ["quiz", "word of the day", "wotd", "learn & earn", "learn and earn", "퀴즈", "출석"]),
    ("거래량 이벤트", ["candybomb", "candydrop", "token splash", "puzzle hunt", "trade to share", "trade to earn", "trade and share",
                   "share up to", "trading volume", "check-in challenge", "streak challenge", "거래 미션", "거래하면", "거래량", "trade to win", "frenzy", "페스타"]),
    ("거래대회(순위)", ["competition", "tournament", "leaderboard", "championship", "trading challenge", "랭킹전", "거래왕", "대회",
                   "랭킹", "토너먼트", "리더보드", "거래대회", "wsot", "streak challenge", "all-stars"]),
    ("예치·Earn", ["simple earn", "flash earn", "gate earn", "binance earn", "okx earn", "onchain earn", "earn:", "earn festival",
                "super earn", " apr", " apy", "staking", "savings", "flexible", "locked", "dual investment", "예치", "이자", "스테이킹"]),
    ("신규·복귀", ["new user", "welcome", "first deposit", "first trade", "comeback", "welcome back", "welcome program", "신규", "웰컴", "가입", "다시 오신", "환영"]),
    ("추천인", ["referral", "invite friends", "invite your friends", "친구 초대", "추천인"]),
    ("수수료", ["fee", "zero-fee", "수수료", "cashback", "캐시백", "빠른체결"]),
    ("예측", ["predict", "prediction", "예측", "event contract"]),
]
OLD_CAT = {"적립식": "기타", "수익 리워드": "기타", "에어드롭": "에어드롭·보유", "퀴즈": "퀴즈·출석", "거래대회": "거래대회(순위)", "신규가입": "신규·복귀", "추천": "추천인"}


def classify(title: str) -> str:
    t = f" {title.lower()} "
    pre = None
    for cat, words in CATS[:2]:  # 런치패드·런치풀은 최우선
        if any(w in t for w in words):
            pre = cat
            break
    if pre:
        return pre
    if re.search(r"\b(?:subscribe|stake|lock)\b.{0,50}\bto (?:share|get|earn)\b", t):
        return "런치풀"
    if re.search(r"candy ?drop|candy ?bomb|token splash|puzzle hunt|캔디드롭", t):
        return "거래량 이벤트"
    if re.search(r"수수료.{0,8}(?:무료|0\s?원|0\s?%)", t) and not re.search(r"에어드|경품|랭킹|순입금", t):
        return "수수료"
    if re.search(r"welcome back|comeback|returning user|trading restart|다시 오신", t):
        return "신규·복귀"
    if re.search(r"perp hot|dual prize pool|golden season|futures\W+options|chip boost|trenches|(?:lead|copy) trading|cfd", t) and not re.search(r"leaderboard|tournament|competition|championship", t):
        return "거래량 이벤트"
    if re.search(r"referral|invite friends|친구 초대|추천인", t):
        return "추천인"
    if re.search(r"\btrad(?:e|ing)\b.{0,40}\b(?:share|earn|win|airdrop|get|for|rewards?)\b", t) and not re.search(r"\bfees?\b", t):
        return "거래량 이벤트" if not re.search(r"leaderboard|tournament|competition|championship", t) else "거래대회(순위)"
    for cat, words in CATS:
        if any(w in t for w in words):
            return cat
    return "기타"


TEMPLATES = {
    "거래대회": dict(verdict="소액만", summary="순위권은 대형 거래자 몫 — 최소 거래량 과제·참가자 균등 보상만 손익 계산 후 참여",
                   steps=["공지에서 등록 버튼 클릭 (등록 전 거래는 대부분 무효)", "최소 과제 거래량과 그 보상을 확인",
                          "예상 수수료(거래대금 × 수수료율 × 2) < 보상이면 최소 과제만 수행", "레버리지 상품이면 1배로, 지정가(메이커) 주문 위주"],
                   capital="거래대금 × 수수료율 × 2(왕복)가 곧 비용", risks=["순위 경쟁 시 수수료가 보상 초과", "선착순 소진", "가격 변동"]),
    "신규가입": dict(verdict="선택", summary="신규 대상이면 입금·첫 거래 등 저비용 과제만 수행",
                   steps=["대상 조건(가입일·거래 이력) 확인", "입금·첫 거래 같은 소액 과제부터", "대규모 거래량 과제는 수수료와 비교 후 패스"],
                   capital="소액 입금 + 첫 거래 수수료", risks=["기존 회원은 대상 아님", "선착순 소진"]),
    "예치·Earn": dict(verdict="선택", summary="보너스 이율이 적용되는 구간 상한까지만, 기간 내 단기 예치",
                    steps=["보너스 이율 적용 구간(예치 상한)과 기간 확인", "상한까지만 예치 — 초과분은 기본 이율", "종료 후 해지·환매 일정 확인"],
                    capital="예치 원금 × 연이율 × 일수/365 로 기대 수익 계산", risks=["락업 기간 중 출금 불가", "보상 토큰 가격 하락", "거래소 리스크"]),
    "에어드롭": dict(verdict="선택", summary="원금 손실이 적은 스테이블코인 풀 우선, 보상 토큰은 수령 즉시 매도 여부 판단",
                   steps=["풀별 조건(최근 거래량 요건 등) 확인", "USDT 등 스테이블 풀에 예치", "보상 토큰 가격 추이를 보며 분할 매도"],
                   capital="예치 원금(대부분 언제든 해지 가능)", risks=["신규 토큰 급락", "참여 조건 미충족 시 보상 없음"]),
    "퀴즈": dict(verdict="추천", summary="자본 없이 몇 분 투자로 끝나는 이벤트", steps=["공지 링크에서 퀴즈 참여", "보상함(Rewards Hub 등)에서 기한 내 수령"],
               capital="없음", risks=["보상 소액·선착순"]),
    "추천": dict(verdict="소액만", summary="초대할 사람이 많을 때만 의미 — 지인 몇 명 수준이면 효과 미미",
               steps=["피추천인 인정 조건(KYC·첫 거래 금액) 확인", "순위 보상이면 커트라인을 수시 확인"], capital="0원", risks=["피추천인 심사 탈락"]),
    "수수료": dict(verdict="추천", summary="평소 하던 거래를 이 기간·대상 마켓으로 옮기면 비용 절감",
                 steps=["대상 마켓·기간 확인", "평소 매매를 대상 마켓에서 실행"], capital="추가 비용 없음", risks=["대상 외 마켓은 정상 수수료"]),
    "예측": dict(verdict="소액만", summary="최소 참여 보상만 노리고 예측 금액은 소액으로", steps=["참여 최소 금액 확인", "최소 금액으로만 예측"],
               capital="예측 금액(손실 가능)", risks=["원금 손실"]),
    "기타": dict(verdict="선택", summary="공지 조건 확인 후 비용 대비 보상으로 판단", steps=["원문 공지에서 대상·과제·보상 확인"], capital="공지 확인 필요", risks=[]),
}


def template_strategy(cat: str, ex: str) -> dict:
    cat = {v: k for k, v in OLD_CAT.items()}.get(cat, cat)
    s = json.loads(json.dumps(TEMPLATES.get(cat, TEMPLATES["기타"]), ensure_ascii=False))
    if ex in ("binance", "bybit", "okx", "bitget", "gate"):
        s["risks"] = s["risks"] + ["해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인"]
    elif cat in ("거래대회", "신규가입"):
        s["risks"] = s["risks"] + ["경품 5만원 초과 시 제세공과금 22%"]
    s["auto"] = True
    s["at"] = now_kst().strftime("%Y-%m-%d %H:%M")
    return s


# ─────────────────────────────── 기간 추출 ───────────────────────────────
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _d(y, m, d) -> str:
    try:
        return dt.date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


def extract_period(text: str, year_hint: int | None = None) -> tuple[str, str]:
    """공지 본문에서 (시작일, 종료일) 추출. 못 찾으면 빈 문자열."""
    if not text:
        return "", ""
    t = re.sub(r"\s+", " ", text)
    year_hint = year_hint or now_kst().year
    # 1) 2026-12-10 08:00 (UTC) to 2026-12-23 23:59 (UTC) / 2026.12.14 ~ 2027.1.10
    m = re.search(r"(20\d\d)[-./년 ]\s?(\d{1,2})[-./월 ]\s?(\d{1,2})[^~–—]{0,40}?(?:~|–|—|\bto\b|\buntil\b|-)\s*"
                  r"(?:(20\d\d)[-./년 ]\s?)?(\d{1,2})[-./월 ]\s?(\d{1,2})", t, re.I)
    if m:
        y1, m1, d1, y2, m2, d2 = m.groups()
        s = _d(y1, m1, d1)
        y2 = y2 or (int(y1) + (1 if int(m2) < int(m1) else 0))
        e = _d(y2, m2, d2)
        if s and e and e >= s:
            return s, e
    # 2) Dec 9 to Dec 31, 2026 / December 10, 2026 ... to January 10, 2027
    m = re.search(r"([A-Z][a-z]{2,8})\.? (\d{1,2})(?:, (20\d\d))?[^~]{0,40}?(?:to|until|–|—|-|~)\s*([A-Z][a-z]{2,8})\.? (\d{1,2}),? (20\d\d)", t)
    if m:
        mo1, d1, y1, mo2, d2, y2 = m.groups()
        a, b = MONTHS.get(mo1[:3].lower()), MONTHS.get(mo2[:3].lower())
        if a and b:
            y1 = y1 or (int(y2) - (1 if a > b else 0))
            s, e = _d(y1, a, d1), _d(y2, b, d2)
            if s and e and e >= s:
                return s, e
    # 1-1) Dec 2–16, 2026
    m = re.search(r"([A-Z][a-z]{2,8})\.? (\d{1,2})\s?[–—-]\s?(\d{1,2}),? (20\d\d)", t)
    if m and MONTHS.get(m.group(1)[:3].lower()):
        mo = MONTHS[m.group(1)[:3].lower()]
        s_, e_ = _d(m.group(4), mo, m.group(2)), _d(m.group(4), mo, m.group(3))
        if s_ and e_ and e_ >= s_:
            return s_, e_
    # 1-2) 'for 1 month, starting ... Dec 14, 2026' / '... on Dec 14, 2026 ... for 1 month'
    m = re.search(r"for (\d{1,2}|one|two|three) (month|week|day)s?", t, re.I)
    d0 = re.search(r"(?:on|from|starting)\s+([A-Z][a-z]{2,8})\.? (\d{1,2}),? (20\d\d)", t)
    if m and d0 and MONTHS.get(d0.group(1)[:3].lower()):
        n = {"one": 1, "two": 2, "three": 3}.get(m.group(1).lower(), None) or int(m.group(1))
        start = dt.date(int(d0.group(3)), MONTHS[d0.group(1)[:3].lower()], int(d0.group(2)))
        unit = m.group(2).lower()
        if unit == "month":
            mm = start.month - 1 + n
            end = dt.date(start.year + mm // 12, mm % 12 + 1, min(start.day, 28))
        else:
            end = start + dt.timedelta(days=n * (7 if unit == "week" else 1))
        return start.isoformat(), end.isoformat()
    # 2-0) 프로모션 변경·종료 공지: 'Effective from 2026-12-08 ...'
    m = re.search(r"effective (?:from|as of|on)\s+(20\d\d)-(\d{1,2})-(\d{1,2})", t, re.I)
    if m and re.search(r"standard (?:maker|trading|spot)|promotion (?:will )?end|zero[- ]fee", t, re.I):
        e = _d(*m.groups())
        if e:
            return "", e
    # 2-1) 종료일만 있는 공지: "ends at 2026-12-08 23:59", "until 2026-12-31", "2026.12.24까지"
    m = re.search(r"(?:\bends?\b|\bend on\b|\bending\b|\buntil\b|\bthrough\b|\bclos(?:e|es|ing)\b|\bexpires?\b|마감|종료)"
                  r"[^0-9]{0,30}(20\d\d)[-./년 ]\s?(\d{1,2})[-./월 ]\s?(\d{1,2})", t, re.I)
    if m:
        e = _d(*m.groups())
        if e:
            return "", e
    m = re.search(r"(?:promotion|campaign|event|activity|offer|competition|challenge|enrollment|registration)s?(?: period)?(?: will)? (?:ends?|closes?|runs? until|is open until|is valid until)"
                  r"[^0-9.]{0,30}?\b([A-Z][a-z]{2,8})\.? (\d{1,2}),? (20\d\d)", t, re.I)
    if m and MONTHS.get(m.group(1)[:3].lower()):  # "Promotion ends on December 31, 2026"
        e = _d(m.group(3), MONTHS[m.group(1)[:3].lower()], m.group(2))
        if e:
            return "", e
    m = re.search(r"(20\d\d)[-./년 ]\s?(\d{1,2})[-./월 ]\s?(\d{1,2})일?\.?\s?(?:\([^)]{1,3}\))?\s?(?:\d{1,2}:\d{2}(?::\d{2})?\s?)?(?:\(KST\)\s?)?까지", t)
    if m:
        e = _d(*m.groups())
        if e:
            return "", e
    # 3) 12월 1일 ~ 1월 9일 (연도 없음)
    m = re.search(r"(\d{1,2})월\s?(\d{1,2})일[^~]{0,20}?~\s*(?:(20\d\d)년\s?)?(\d{1,2})월\s?(\d{1,2})일", t)
    if m:
        m1, d1, y2, m2, d2 = m.groups()
        y1 = year_hint
        y2 = int(y2) if y2 else (y1 + (1 if int(m2) < int(m1) else 0))
        s, e = _d(y1, m1, d1), _d(y2, m2, d2)
        if s and e and e >= s:
            return s, e
    return "", ""


def _rich_text(node, out):
    """바이낸스 본문(JSON 리치텍스트)에서 글자만 모음."""
    if isinstance(node, dict):
        if isinstance(node.get("text"), str):
            out.append(node["text"])
        for k in ("child", "children", "content", "nodes"):
            if k in node:
                _rich_text(node[k], out)
    elif isinstance(node, list):
        prev = ""  # 바로 앞 형제 글자: 꾸밈 때문에 쪼개진 숫자("7" + "3,000")는 붙임
        for n in node:
            t = n.get("text") if isinstance(n, dict) else None
            if isinstance(t, str) and out and prev[-1:].isdigit() and re.match(r"\d|[,.:]\d", t):
                out[-1] += t
            else:
                _rich_text(n, out)
            prev = t if isinstance(t, str) else ""


def binance_text(url: str) -> str:
    code = url.rstrip("/").rsplit("/", 1)[-1]
    hdr = {"clienttype": "web", "lang": "en", "Referer": url}
    last = None
    for u in ("https://www.binance.com/bapi/apex/v1/public/apex/cms/article/detail/query",
              "https://www.binance.com/bapi/composite/v1/public/cms/article/detail/query"):
        try:
            d = http_get(u, headers=hdr, params={"articleCode": code}).json().get("data") or {}
            body = d.get("body") or d.get("content") or ""
            if isinstance(body, str) and body.strip().startswith(("{", "[")):
                parts = []
                _rich_text(json.loads(body), parts)
                body = " ".join(parts)
            elif isinstance(body, str) and "<" in body:
                body = BeautifulSoup(body, "html.parser").get_text(" ", strip=True)
            if body:
                return body
        except Exception as e:  # noqa: BLE001
            last = e
    if last:
        raise last
    return ""


_BLOCKS = ["p", "td", "th", "li", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "div", "section", "article", "body", "tr", "table", "ul", "ol"]


def soup_text(soup) -> str:
    """글자 + 그림 설명문(alt). 국내 거래소는 기간·보상을 그림으로 올리고 그 내용을 그림 설명문에 글로 적어 두는 경우가 많다."""
    for im in soup.find_all("img"):
        alt = re.sub(r"\s+", " ", im.get("alt") or "").strip()
        if len(alt) >= 15 and re.search(r"[가-힣]", alt) and re.search(r"\d", alt):
            im.replace_with(f" {alt} ")
    # 화면 제작 도구가 글자 사이에 끼워 넣는 빈 주석 제거: 7<!-- -->3,000 USDT → 73,000 USDT
    for c in soup.find_all(string=lambda x: isinstance(x, Comment)):
        c.extract()
    if hasattr(soup, "smooth"):
        soup.smooth()
    # 글자 꾸밈 때문에 쪼개진 숫자 붙이기: <span>7</span><span>3,000 USDT</span> → 73,000 USDT (문단·표 칸 안에서, 사이에 빈칸·줄바꿈이 없을 때만)
    nodes = [n for n in soup.find_all(string=True) if n]
    for a, b in list(zip(nodes, nodes[1:])):
        if a[-1:].isdigit() and re.match(r"\d|[,.:]\d", b):
            box = a.find_parent(_BLOCKS)
            if box is not None and box is b.find_parent(_BLOCKS) and box.name not in ("div", "section", "article", "body", "tr", "table", "ul", "ol") \
                    and not any(getattr(x, "name", None) in ("br", "hr") for x in itertools.takewhile(lambda x: x is not b, a.next_elements)):
                a.replace_with(a + "\u2060")
    return soup.get_text(" ", strip=True).replace("\u2060 ", "").replace("\u2060", "")


def upbit_text(url: str) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    nid = (q.get("id") or [""])[0]
    d = http_get(f"https://api-manager.upbit.com/api/v1/announcements/{nid}").json()
    body = ""
    for a in walk(d):
        if isinstance(a.get("body"), str):
            body = a["body"]
            break
    return soup_text(BeautifulSoup(body, "html.parser"))


def detail_text(url: str, ex: str = "") -> str:
    """거래소에 맞는 방법으로 공지 본문 글자를 가져옴 (화면 뒤에서 불러오는 거래소는 내부 API 사용)."""
    if ex == "binance":
        try:
            t = binance_text(url)
            if t:
                return t
        except Exception:  # noqa: BLE001
            pass
    if ex == "upbit":
        try:
            t = upbit_text(url)
            if t:
                return t
        except Exception:  # noqa: BLE001
            pass
    return page_text(url)


HEADINGS = [  # (표시 이름, 강한 제목(대문자로 시작하면 콜론 없어도 인정), 약한 제목(콜론 필요))
    ("기간", ["promotion periods", "promotion period", "activity period", "campaign period", "event period",
            "competition period", "registration period"], ["period"]),
    ("대상", ["registration criteria", "who can participate", "who is eligible", "eligibility criteria"],
     ["eligibility", "eligible users", "eligible participants"]),
    ("참여 방법", ["how to participate", "how to join", "how does it work", "how to get started", "how to qualify",
               "how to earn", "general rules", "activity rules", "campaign rules"], ["tasks", "steps"]),
    ("보상", ["campaign details", "rewards distribution", "reward distribution", "reward structure", "reward pool", "prize pool", "prize pools",
            "offered products", "key updates", "reward details", "rewards details"], ["rewards", "reward", "prizes"]),
    ("유의사항", ["terms & conditions", "terms and conditions", "event rules", "please note"], ["note", "notes"]),
]
KO_HEADS = [("기간", ["일정", "기간"]), ("참여 방법", ["참여", "방법"]), ("보상", ["경품", "보상", "혜택", "리워드"]),
            ("대상", ["대상"]), ("유의사항", ["유의"])]
BOILER = re.compile(r"(Fellow Binancians,?|This is a general announcement( and marketing communication)?\.?|"
                    r"Products and services referred to here may not be available in your region\.?|Terms and conditions apply\.?|"
                    r"안녕하세요\.? ?가장 신뢰받는 디지털 자산 거래소 업비트입니다\.?|Disclaimer: This is not available for users in the EEA\.?|"
                    r"^\s*>\s?|^\s*Note:\s*)", re.I | re.M)
REGION_ONLY = re.compile(r"(only (?:eligible )?users (?:in|from) the|exclusive(?:ly)? (?:to|for) users (?:in|from)|"
                         r"only available (?:to|for) users (?:in|from))\s+(?:the\s+)?([A-Za-z ,&]+?)(?:\s+region|\s+who|[.,])", re.I)


def _cut(txt: str, n: int) -> str:
    txt = re.sub(r"\s+", " ", txt).strip(" :-–—•·■●▶|")
    if len(txt) <= n:
        return txt
    cut = txt[:n]
    i = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("다. "))
    return (cut[:i + 1] if i > n * 0.5 else cut.rstrip() + "…").strip()


def clean_text(text: str) -> str:
    t = html.unescape(text or "").replace("\xa0", " ")
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)                 # 마크다운 이미지
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)               # 마크다운 링크 → 글자
    t = re.sub(r"(\*\*|~~|__|\*)", "", t)
    # 바이빗: 상단 메뉴 글자 제거 (Listing Billboard 이후, 제목·날짜 다음부터)
    i = t.find("Listing Billboard")
    if 0 <= i < 1500:
        t = t[i + len("Listing Billboard"):]
        m = re.search(r"([A-Z][a-z]{2} \d{1,2}, 20\d\d)\s+\1\s*", t[:600])
        if m:
            t = t[m.end():]
    return BOILER.sub(" ", t)


def _sents(seg: str, k: int = 4) -> list:
    parts = re.split(r"\n+|(?<=[.!?])\s+(?=[A-Z0-9가-힣])|\s(?=\d\.\s)|\s(?=[-•■●▶]\s)", seg)
    return [_cut(x, 160) for x in parts if len(x.strip(" -•")) > 3][:k]


def _md_fields(t: str) -> list:
    """업비트식 마크다운: '## 제목' 단위로 나눠 분류."""
    blocks, cur, buf = [], None, []
    for line in t.splitlines():
        m = re.match(r"\s*#{1,4}\s+(.+)", line)
        if m:
            if cur is not None:
                blocks.append((cur, "\n".join(buf)))
            cur, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if cur is not None:
        blocks.append((cur, "\n".join(buf)))
    out, seen, missions = [], set(), []
    for head, body in blocks:
        if re.match(r"[①②③④⑤⑥⑦⑧⑨]", head):
            missions.append(_cut(head.lstrip("①②③④⑤⑥⑦⑧⑨ "), 120))
            continue
        for label, keys in KO_HEADS:
            if label not in seen and any(k in head for k in keys):
                lines = [ln.strip(" -\t") for ln in body.splitlines()
                         if ln.strip(" -\t*") and ln.count("|") < 2 and not ln.strip().startswith(("---", ":--"))]
                items = [_cut(x, 160) for x in lines if not x.startswith("---")][:4]
                if items:
                    out.append({"h": label, "items": items})
                    seen.add(label)
                break
    if missions:
        out.append({"h": "미션·경품 구성", "items": missions[:6]})
    return out


def _plain_fields(t: str) -> list:
    low = t.lower()
    marks = []
    for label, strong, weak in HEADINGS:
        found = None
        for k in strong + weak:
            for m in re.finditer(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", low):
                i, j = m.start(), m.end()
                rest = t[j:j + 4]
                colon = rest.lstrip().startswith((":", "："))
                if colon or (k in strong and t[i].isupper() and re.match(r"\s*[A-Z0-9(]", rest)):
                    found = (i, j + (rest.find(":") + 1 if colon else 0), label)
                    break
            if found:
                break
        if found:
            marks.append(found)
    marks.sort()
    out = []
    for n, (i, j, label) in enumerate(marks):
        end = marks[n + 1][0] if n + 1 < len(marks) else min(len(t), j + 700)
        items = _sents(t[j:end])
        if items:
            out.append({"h": label, "items": items})
    return out, (marks[0][0] if marks else None)


def extract_fields(text: str, title: str = "") -> dict:
    """공지 본문에서 기간·대상·참여 방법·보상·유의사항 단락을 짧게 뽑음 (AI 미사용)."""
    t = clean_text(text)
    out = {}
    if re.search(r"(?m)^\s*#{1,4}\s", t):
        detail, first_at = _md_fields(t), None
        intro = re.split(r"(?m)^\s*(?:---|#{1,4}\s)", t)[0]
    else:
        t = re.sub(r"\s+", " ", t).strip()
        detail, first_at = _plain_fields(t)
        intro = t[:first_at] if first_at else t
    # 보상: 제목의 금액 → 본문의 금액 표현 → 보상 단락 순
    unit = r"\s?(?:%\s?APR|USDT|USDC|USD1|BNB|BTC|ETH|XRP|원|만원|[A-Z]{2,8})(?![a-z])"
    m = None
    for kw in (r"(?i:up to)", r"(?i:share of|share|pool of)", r"(?i:win)", r"총", r"(?i:earn)"):
        pat = r"(" + kw + r"[^.!|]{0,30}?\d[\d,.]*" + unit + r"(?:\s(?:(?i:in|worth)|상당)[^.!|]{0,25})?)"
        m = re.search(pat, title) or re.search(pat, t[:4000])
        if m:
            break
    if m:
        out["reward"] = _cut(re.sub(r"\s*(경품)?\s*받아가세요!?$", r" \1", m.group(1)).strip(), 120)
    for d in detail:
        key = {"대상": "eligibility", "참여 방법": "how", "보상": "reward"}.get(d["h"])
        if key and not out.get(key):
            out[key] = _cut(" ".join(d["items"][:2]), 160)
    if not out.get("reward"):
        m = re.search(r"((?:share|up to|win|earn|총)[^.!|]{0,40}?\d[\d,.]*\s?(?:%\s?APR|USDT|USDC|USD1|BNB|BTC|ETH|XRP|원|만원|[A-Z]{2,8})"
                      r"(?:\s(?:in|worth|상당|경품)[^.!|]{0,25})?)", title, re.I)
        if m:
            out["reward"] = m.group(1).strip()
    if not out.get("reward") and re.search(r"zero[- ]fees?|0 fees?|fee[- ]free|수수료 (?:무료|0)", title, re.I):
        out["reward"] = "거래 수수료 무료 (대상 거래쌍·기간 한정)"
    intro = re.sub(r"\s+", " ", intro).strip()
    if title and intro.lower().startswith(title.lower()[:30]):
        intro = intro[len(title):]
    first = " ".join(re.split(r"(?<=[.!?])\s+", intro.strip())[:2])
    if len(first) >= 25:
        out["summary"] = _cut(first, 220)
    if detail:
        out["detail"] = detail
    lowt = t.lower()
    if re.search(r"until further notice|end time: ?(?:to be confirmed|tbc|tba)|to not stated|별도 (?:종료 )?(?:공지|안내) ?(?:시 ?|전 ?)까지|상시 진행|no end date|누른 시각부터 \d{1,2}일|가입 후 \d{1,2}일 (?:이내|안에)", lowt):
        out["ongoing"] = True
    if re.search(r"본 이벤트는 종료|종료된 이벤트입니다|this (?:campaign|event|promotion) has (?:ended|concluded)", t, re.I):
        out["ended"] = True
    m = REGION_ONLY.search(t)
    if m and REGION_RE.search(" " + m.group(2).lower() + " "):
        out["region_only"] = m.group(2).strip()
    return out


def good_reward(r: str) -> str:
    """보상 문구에서 뒤따라 붙은 다른 항목을 자르고, 금액·혜택이 없는 문장은 버린다."""
    if (r or "").count("(") > (r or "").count(")"):
        r = r[:r.rfind("(")]
    r = re.split(r"\s(?:Distribution|Rewards? (?:start|Distribution)|How to|Weekly rewards|USDT Prize Pool)\b", r or "")[0].strip(" :,-")
    return r if re.search(r"\d|무료|free|zero", r, re.I) and not re.match(r"(?:after the event|on a daily|rewards? will)", r, re.I) else ""


def fill_fields(ev: dict, text: str) -> None:
    if ev.get("posted_approx") and ev.get("title"):
        m = re.search(re.escape(re.sub(r"\s+", " ", ev["title"])[:30]) + r".{0,60}?(20\d\d)-(\d\d)-(\d\d)", re.sub(r"\s+", " ", text or ""))
        if m:
            ev["posted"] = "-".join(m.groups())
            ev.pop("posted_approx", None)
    text = AZ.clean_body(text, ev.get("title", ""))  # 본문 앞 메뉴·뒤 관련 공지 목록·푸터가 보상·조건으로 잘못 읽히지 않게
    f = extract_fields(text, ev.get("title", ""))
    new_r = AZ.reward_of(ev.get("title", ""), text)
    pool = None if new_r else re.search(r"(?:total |prize |reward |rewards )+pool:?\s([\d,]{3,}\s?[A-Z][A-Za-z0-9]{0,7})\b", text or "", re.I)
    if new_r:
        f["reward"] = new_r
    elif f.get("reward"):
        f["reward"] = good_reward(f["reward"])
        if re.search(r"\b(?:x|times)\b|1\.\d+x", ev.get("title", "")) and pool:
            f["reward"] = f"총 {pool.group(1)}"
    if not f.get("reward") and pool:
        f["reward"] = f"총 {pool.group(1)}"
    for k in ("reward", "eligibility", "how"):
        if f.get(k) and not ev.get(k):
            ev[k] = f[k]
    if f.get("summary") and (not ev.get("summary") or ev["summary"].startswith("자동 수집된 공지")):
        ev["summary"] = f["summary"]
    if f.get("detail") and not ev.get("detail"):
        ev["detail"] = f["detail"]
    if f.get("ongoing") and not ev.get("end"):
        ev["ongoing"] = True
        m = re.search(r"(?:기간|period|start time)[^0-9A-Z]{0,12}(?:(20\d\d)[-./년 ]\s?(\d{1,2})[-./월 ]\s?(\d{1,2})|([A-Z][a-z]{2,8}) (\d{1,2}), (20\d\d))", text or "", re.I)
        if m and not ev.get("start"):
            g = m.groups()
            ev["start"] = _d(*g[:3]) if g[0] else _d(g[5], MONTHS.get(g[3][:3].lower(), 0), g[4])
        ev["period"] = ev.get("period") or (f"{ev['start']} ~ " if ev.get("start") else "") + "종료일 미정 (별도 공지 시까지)"
        ev["period_basis"] = ev.get("period_basis") or "공지 원문 (종료일 미정)"
    if f.get("ended"):
        ev["excluded"] = "종료된 이벤트"
    m = re.search(r"(?:eligibility|eligible users?)[:\s]{1,3}users in (?:listed |selected )?(EEA|EU|European|US states)", text or "", re.I)
    if m and not f.get("region_only"):
        f["region_only"] = m.group(1)
    if f.get("region_only"):
        ev["excluded"] = f"지역 전용: {f['region_only']}"
    if f.get("detail") or f.get("summary"):
        ev["excerpt"] = True  # 화면에 '원문 발췌' 표시


# 따로 읽어 온 공지 요점("Period: … / Who: … / What to do: … / Rewards: … / Notes: …")의 줄 머리 → 화면 제목
BRIEF_HEADS = (("신청 마감", r"registration deadline"), ("일정", r"schedule"), ("대상", r"who(?: can join)?|eligibility"), ("할 일", r"what(?: to do)?|how(?: to join)?|action|tasks|steps"),
               ("보상", r"rewards?|prizes?"), ("유의사항", r"notes?|limits|risk|payout(?: timing)?|distribution(?: method)?"))


def brief_detail(ev: dict, text: str) -> list:
    """요점 형식의 본문을 줄 머리대로 나눈다. 형식이 아니면 빈 목록(일반 본문으로 처리)."""
    lines, out, cur = [x.strip() for x in (text or "").split("\n") if x.strip()], {}, None
    if len(lines) < 4 or not lines[0].startswith("Period:"):
        return []
    for x in lines[1:]:
        m = re.match(r"([A-Za-z][A-Za-z ]{2,24}):\s*(.+)", x)
        head = next((h for h, pat in BRIEF_HEADS if m and re.fullmatch(pat, m[1], re.I)), None)
        if head:
            cur, x = head, m[2]
        if cur:
            out.setdefault(cur, []).extend(s.strip()[:300] for s in re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", x) if s.strip())
    if len(out) < 3:
        return []
    return [{"h": "기간", "items": [ev.get("period_kst") or "공지에 종료일 없음", "공지 표기: " + lines[0][7:].strip()]}] + [{"h": h, "items": out[h]} for h, _ in BRIEF_HEADS if h in out]


DOMESTIC = {"upbit", "bithumb", "coinone", "korbit", "gopax"}  # 시간대가 안 적혀 있으면 한국 시간으로 봄


def fill_period(ev: dict, text: str) -> None:
    text = AZ.clean_body(text, ev.get("title", ""))
    if text and not ev.get("period_kst"):
        k = AZ.kst_period(text)
        if k:
            ev["period_kst"] = k
            r = AZ.extract_times(text)
            if r and not ev.get("curated"):  # 시각까지 읽혔으면 한국 날짜 기준으로 시작·종료 확정
                ev["start"], ev["end"] = r[0].date().isoformat(), r[1].date().isoformat()
                ev["period_basis"] = "공지 원문 (시각 포함)"
    if not ev.get("end") and text:
        _fill_dates(ev, text)
    if ev.get("end") and not ev.get("period_kst") and text:
        head = ev.get("start") or "시작일 미기재"
        k = AZ.end_time(text, ev["end"], 9 if ev.get("ex") in DOMESTIC else None)  # 종료 시각만 따로 적힌 공지
        if k:
            if not ev.get("curated"):
                ev["end"] = k[0].date().isoformat()
            ev["period_kst"] = f"{head} ~ {k[0]:%Y-%m-%d %H:%M} (KST)" + ("" if k[1] == 9 else f" · 공지 {'UTC+8' if k[1] == 8 else 'UTC'} 기준을 한국 시간으로 환산")
        else:
            ev["period_kst"] = f"{head} ~ {ev['end']} (공지에 시각 표기 없음)"


def _fill_dates(ev: dict, text: str) -> None:
    s, e = extract_period(text)
    if not e:
        return
    ev["start"] = ev.get("start") or s or ""
    ev["end"] = e
    ev["period_basis"] = ev.get("period_basis") or ("공지 원문 (기간 n개월·주 표기로 계산)" if re.search(r"for (?:\d{1,2}|one|two|three) (?:month|week|day)", text, re.I) else "공지 원문")
    if not ev.get("period"):
        tz = " (공지 시간 UTC 기준 — 한국 시간은 +9시간)" if "UTC" in text[:6000] else ""
        ev["period"] = (f"{s} ~ {e}" if s else f"~ {e} 종료") + tz


def debug_dump(ev: dict, text: str) -> None:
    """iMac에서만: 본문 원문을 로컬 폴더에 저장해 추출 규칙 점검용으로 씀 (저장소에는 올라가지 않음)."""
    d = os.environ.get("DEBUG_DIR")
    if d and text:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / f"{ev['id']}.txt").write_text(f"{ev['title']}\n{ev['url']}\n\n{text[:20000]}", encoding="utf-8")


LOGO_DOMAINS = {"upbit": "upbit.com", "bithumb": "bithumb.com", "coinone": "coinone.co.kr", "korbit": "digitalx.miraeasset.com",
                "gopax": "gopax.co.kr", "binance": "binance.com", "bybit": "bybit.com", "okx": "okx.com",
                "bitget": "bitget.com", "gate": "gate.com"}


def ensure_logos() -> dict:
    """거래소 아이콘이 없으면 한 번만 받아 docs/logos/ 에 저장."""
    folder = ROOT / "docs" / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    for ex, dom in LOGO_DOMAINS.items():
        f = folder / f"{ex}.png"
        if f.exists() and f.stat().st_size > 200:
            result[ex] = "있음"
            continue
        for u in (f"https://www.google.com/s2/favicons?domain={dom}&sz=128", f"https://icons.duckduckgo.com/ip3/{dom}.ico"):
            try:
                r = http_get(u)
                if len(r.content) > 200:
                    f.write_bytes(r.content)
                    result[ex] = "받음"
                    break
            except Exception:  # noqa: BLE001
                continue
        result.setdefault(ex, "실패")
    return result


def page_text(url: str) -> str:
    r = http_get(url)
    d = os.environ.get("DEBUG_DIR")
    if d:  # iMac에서만: 거래소별로 마지막에 읽은 화면 원본 1개를 남겨 규칙 점검에 씀 (저장소에는 안 올라감)
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / f"raw-{urllib.parse.urlparse(url).netloc}.html").write_text(f"<!-- {url} -->\n{r.text[:600000]}", encoding="utf-8")
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    return soup_text(soup)


# ─────────────────────────────── 거래소별 수집 ───────────────────────────────
def item(ex, title, url, posted="", start="", end="", src="공식 공지", period=""):
    return dict(ex=ex, title=(title or "").strip(), url=url, posted=posted or today_str(),
                start=start, end=end, src=src, period=period)


def walk(obj):
    """중첩 JSON에서 dict를 전부 순회 (응답 구조가 조금 바뀌어도 견디도록)."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def src_bybit():  # 공식 API → 실패 시 공지 사이트
    try:
        r = http_get("https://api.bybit.com/v5/announcements/index",
                     params={"locale": "en-US", "type": "latest_activities", "limit": 50}).json()
    except Exception:  # noqa: BLE001 — 미국 서버 차단 시
        return anchors("https://announcements.bybit.com/en/?category=latest_activities&page=1",
                       r"/article/", "bybit", "https://announcements.bybit.com")
    out = []
    for a in (r.get("result") or {}).get("list") or []:
        s = a.get("startDateTimestamp") or a.get("startDataTimestamp")
        e = a.get("endDateTimestamp") or a.get("endDataTimestamp")
        per = f"{ms_to_kst(s)} ~ {ms_to_kst(e)} (KST)" if s and e else ""
        out.append(item("bybit", a.get("title"), a.get("url"), ms_to_date(a.get("publishTime") or a.get("dateTimestamp")),
                        ms_to_date(s), ms_to_date(e), period=per))
    return out


def spotx_url(page: str, coin: str, start: str) -> str:
    """바이빗은 코인이 달라도 안내 페이지 주소가 같다 → 코인·시작일을 붙여 이벤트마다 다른 주소로 (페이지는 그대로 열림)."""
    return f"{page}?ev={urllib.parse.quote(coin)}-{start.replace('-', '')}"


SPOTX_PLAN = {  # 바이빗 공식 안내(토큰 스플래시 페이지·퍼즐 헌트 FAQ)의 배분 방식 기준
    "Token Splash": {"verdict": "선택", "summary": "거래량 비례로 나눠 주는 이벤트 — 대상 코인을 원래 거래한다면 등록만, 보상 때문에 거래를 늘리지는 않기",
                     "steps": ["이벤트 페이지에서 등록 (등록해야 집계)", "대상 코인 현물 거래 (최소 거래량은 이벤트 페이지에서 확인)", "처음 참여하는 신규 회원은 입금 과제 보상도 확인"],
                     "capital": "보상 = 내 거래량 ÷ 전체 거래량 × 총 보상 — 소액 거래면 보상도 소액이라 수수료가 더 클 수 있음",
                     "risks": ["수수료가 보상보다 클 수 있음", "대상 코인 가격 변동", "해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인"],
                     "reasons": ["공식 안내: 개인 보상 = 유효 거래량 비율 × 총 보상"]},
    "Puzzle Hunt": {"verdict": "선택", "summary": "출석·입금·현물 거래·친구 초대 과제로 퍼즐 조각을 모으는 방식 — 돈이 안 드는 과제만 하고 거래 과제는 수수료와 비교",
                    "steps": ["이벤트 페이지에서 등록", "출석처럼 비용 없는 과제부터 조각 모으기", "입금·현물 거래 과제는 필요한 금액과 수수료를 확인한 뒤 판단"],
                    "capital": "과제별로 다름 — 거래 과제는 거래액 × 현물 수수료, 조각은 무작위 지급이라 완성이 보장되지 않음",
                    "risks": ["조각이 무작위라 퍼즐을 못 맞출 수 있음", "거래 과제 수수료", "해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인"],
                    "reasons": ["공식 FAQ: 과제(거래·입금 등)로 조각을 얻고, 조각은 무작위로 지급"]},
}


def _bybit_spotx(kind: str, path: str, title_fmt: str, page: str, cat: str):
    """바이빗 공식 spot-x API (인증 불필요): 진행 중(status=1)·예정(status=0) 프로젝트."""
    out, dumps = [], []
    for status in (1, 0):
        r = http_get(f"https://api.bybit.com/v5/spot-x/{path}/project/list", params={"status": status, "limit": 10}).json()
        dumps.append(r)
        for a in (r.get("result") or {}).get("list") or []:
            coin = a.get("rewardCoin") or a.get("activityCoin") or ""
            tkeys = [k for k in a if k.lower().endswith("time")]
            st = next((a[k] for k in tkeys if "start" in k.lower() or "begin" in k.lower()), None)
            en = next((a[k] for k in tkeys if "end" in k.lower()), None)
            s_, e_ = ms_to_date(st) if st else "", ms_to_date(en) if en else ""
            it = item("bybit", title_fmt.format(coin=coin) + (" (예정)" if status == 0 else ""), spotx_url(page, coin, s_),
                      s_, s_, e_, src=f"공식 API (Bybit {kind})")
            if st and en:
                it["period_kst"] = f"{ms_to_kst(st)} ~ {ms_to_kst(en)} (KST)"
                it["period_basis"] = "공식 API (시각 포함)"
            lines = []
            for p_ in a.get("pools") or []:
                c = p_.get("stakeCoin", "")
                lines.append(f"{c} 예치 풀" + (f" — 연 {p_['apr']}%" if p_.get("apr") else "") +
                             (f" · 현재 예치 {p_['totalStakedAmount']} {c}" if p_.get("totalStakedAmount") else ""))
            tr, people = a.get("totalReward"), a.get("totalParticipantCount") or a.get("participantCount")
            it.update(cat=cat, api_event=True, api_detail=True, reward=f"총 {_num(tr)} {coin}" if tr else "",
                      summary=f"바이빗 {kind} — {coin}" + (f" 총 {_num(tr)}개 배분" if tr else "") + (f". 현재 참여자 {_num(people)}명" if people else ""),
                      detail=[{"h": "풀 (공식 API 실시간)", "items": lines}] if lines else [])
            pools = [{"coin": p_.get("stakeCoin", ""), "apr": float(re.sub(r"[^\d.]", "", str(p_.get("apr") or "")) or 0), "need": 0} for p_ in a.get("pools") or []]
            if pools:
                it["title"] = f"Launchpool: {coin} 받기 — {'·'.join(p_['coin'] for p_ in pools)} 예치" + (" (예정)" if status == 0 else "")
                it["api_strategy"] = AZ.pool_strategy(coin, pools)
            elif kind in SPOTX_PLAN:
                it["api_strategy"] = SPOTX_PLAN[kind]
                it["how"] = SPOTX_PLAN[kind]["steps"][1]
            out.append(it)
    d = os.environ.get("DEBUG_DIR")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / f"bybit-{path.replace('/', '-')}.json").write_text(json.dumps(dumps, ensure_ascii=False)[:30000], encoding="utf-8")
    return out


def src_bybit_launchpool():
    return _bybit_spotx("Launchpool", "launchpool", "Launchpool: {coin} 예치하고 {coin} 받기",
                        "https://www.bybit.com/en/trade/spot/launchpool", "런치풀")


def src_bybit_splash():
    return _bybit_spotx("Token Splash", "token-splash", "Token Splash: {coin} 거래하고 {coin} 나눠 받기",
                        "https://www.bybit.com/en/trade/spot/token-splash", "거래량 이벤트")


def src_bybit_puzzle():
    return _bybit_spotx("Puzzle Hunt", "puzzle", "Puzzle Hunt: {coin} 조각 모아 보상 받기",
                        "https://www.bybit.com/en/trade/spot/puzzle-hunt", "거래량 이벤트")

def src_bitget():  # 공식 API (경로 철자 annoucements 가 공식 표기). 이벤트 전용 분류는 2025-05 폐지 → 최신·상장 공지를 페이지로 넘겨 키워드로 거름
    out, seen = [], set()
    for t in ("latest_news", "coin_listings"):
        cursor = None
        for _ in range(5):  # 페이지당 10건 × 5
            params = {"language": "en_US", "annType": t, **({"cursor": cursor} if cursor else {})}
            data = http_get("https://api.bitget.com/api/v2/public/annoucements", params=params).json()
            data = [a for a in walk(data) if a.get("annUrl")]  # data가 목록이든 {list:[…]}든 모두 처리
            if not data and cursor is None:
                raise RuntimeError("비트겟 공지 API가 비어 있음")
            for a in data:
                if a.get("annUrl") and a["annUrl"] not in seen:
                    seen.add(a["annUrl"])
                    out.append(item("bitget", a.get("annTitle"), a.get("annUrl"), ms_to_date(a.get("createdTime") or a.get("cTime"))))
            if len(data) < 10 or not data[-1].get("annId"):
                break
            cursor = data[-1]["annId"]
            time.sleep(0.3)
    return out


def src_bitget_promo():  # 공지센터 '진행 중 대회·프로모션' 섹션 (API에서 이벤트 분류가 폐지되어 웹 섹션으로 보완)
    items = anchors("https://www.bitget.com/en/support/sections/4413154768537", r"/support/articles/\d+", "bitget", "https://www.bitget.com")
    for i in items:
        i["api_event"] = True  # 섹션 자체가 '진행 중 프로모션'이라 키워드 검사 생략
        i["posted_approx"] = True  # 목록에 게시일이 없음 → 본문의 게시일로 바로잡음
    return items


def src_binance():  # 바이낸스 웹사이트 내부 피드(비공식) — 구조 변경 시 실패할 수 있음
    hdr = {"clienttype": "web", "lang": "en", "Referer": "https://www.binance.com/en/support/announcement"}
    params = {"type": 1, "catalogId": 93, "pageNo": 1, "pageSize": 20}
    last = None
    for u in ("https://www.binance.com/bapi/apex/v1/public/apex/cms/article/list/query",
              "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"):
        try:
            r = http_get(u, headers=hdr, params=params).json()
            break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        raise last
    out = []
    for a in walk(r):
        if a.get("code") and a.get("title") and isinstance(a.get("code"), str) and len(a["code"]) >= 16:
            out.append(item("binance", a["title"], f"https://www.binance.com/en/support/announcement/detail/{a['code']}",
                            ms_to_date(a.get("releaseDate") or a.get("publishDate"))))
    return out


def anchors(url, pattern, ex, base, src="공식 공지", html=None):
    soup = BeautifulSoup(html or http_get(url).text, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not re.search(pattern, href):
            continue
        full = urllib.parse.urljoin(base, href)
        title = a.get_text(" ", strip=True)
        if full in seen or len(title) < 6:
            continue
        seen.add(full)
        posted = ""
        m = re.search(r"\s*(20\d\d)[-.](\d{1,2})[-.](\d{1,2})\.?$", title)
        if m:
            posted = _d(*m.groups())
            title = title[:m.start()].strip()
        m2 = re.search(r"\s*([A-Z][a-z]{2}) (\d{1,2}), (20\d\d)$", title)
        if m2 and MONTHS.get(m2.group(1).lower()):
            posted = posted or _d(m2.group(3), MONTHS[m2.group(1).lower()], m2.group(2))
            title = title[:m2.start()].strip()
        label = re.match(r"^(수수료 이벤트|이벤트|공지|안내|거래|입출금)\s+", title)
        it = item(ex, title[label.end():] if label else title, full, posted, src=src)
        if label:
            it["label"] = label[1]
        out.append(it)
    return out


def _num(v):
    try:
        f = float(v)
        return f"{f:,.0f}" if f >= 100 else f"{f:g}"
    except (TypeError, ValueError):
        return str(v)


def _gate_launchpool_detail(it, raw):
    pools = raw.get("reward_pools") or []
    lines, elig = [], []
    for p in pools:
        lines.append(f"{p.get('coin')} 예치 풀 — 연 {p.get('rate_year')}% · 1인 최대 {_num(p.get('personal_max_amount'))} {p.get('coin')}")
        cfg = p.get("transaction_config") or []
        if cfg:
            elig.append(f"{p.get('coin')} 풀: 최근 거래량 {_num(cfg[0].get('transaction_amount'))} USDT 이상이면 최대 {_num(cfg[0].get('mortgage_limit'))}까지 예치")
    it["reward"] = f"총 {_num(raw.get('total_amount'))} {raw.get('name')} (예치 비례 배분)"
    it["eligibility"] = " / ".join(elig) or "거래량 조건 없음 (공식 API 기준)"
    it["how"] = "게이트 Launchpool 페이지에서 원하는 풀에 예치"
    it["summary"] = f"{raw.get('name')} Launchpool — {raw.get('days', '')}일간 예치하면 {raw.get('name')} 보상을 시간 단위로 나눠 받는 이벤트."
    it["detail"] = [{"h": "예치 풀 (공식 API 실시간)", "items": lines}] + ([{"h": "대상·예치 한도", "items": elig}] if elig else [])
    it["cat"] = "런치풀"
    it["api_detail"] = True
    it["api_strategy"] = AZ.pool_strategy(raw.get("name") or "", [
        {"coin": str(p.get("coin")), "apr": float(p.get("rate_year") or 0), "need": float(((p.get("transaction_config") or [{}])[0]).get("transaction_amount") or 0)} for p in pools])
    it["api_strategy"]["risks"].append("해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인")


GATE_LISTING = re.compile(r"launchpool project|(?:to list |initial listing)(?!.*(?:candydrop|hodler|airdrop))", re.I)  # 상장만 알리는 공지·런치풀(전용 API로 수집)
GATE_STATE = {}  # 이번 실행의 게이트 보충 자료 상태 (자동 점검용)
GATE_PART = re.compile(r"\n\[(?:중문 요약|(?:공식 채널|언론 보도) \d\d-\d\d)\] ")


def _gate_ann_items(data, extra=None):
    """공지 목록 → 이벤트 후보. 본문(body) = 영문 요약 + 중문 요약 + 공식 채널 글 + 공식 발표를 인용한 속보 (공지 번호로 합침)."""
    import gate_channel as G
    import gate_news as GN
    out, extra = [], extra or {}
    for raw in walk(data):
        if not isinstance(raw, dict):
            continue
        t = raw.get("title") or raw.get("name")
        aid = raw.get("id") or raw.get("article_id")
        url = raw.get("url") or raw.get("link") or (f"/announcements/article/{aid}" if aid else "")
        url = urllib.parse.urljoin("https://www.gate.com", url) if url else ""
        if not t or not url or not isinstance(t, str) or GATE_LISTING.search(t):
            continue
        ts = raw.get("release_time") or raw.get("publish_time") or raw.get("created_at") or raw.get("time") or ""
        posted = ms_to_date(int(ts) * (1000 if int(ts) < 10**11 else 1)) if str(ts).isdigit() else str(ts)[:10]
        it = item("gate", t, url, posted, src="공식 API (Gate 공지)")
        body = raw.get("content") or raw.get("body") or raw.get("brief") or raw.get("summary") or ""
        body = (BeautifulSoup(body, "html.parser").get_text(" ", strip=True) if "<" in str(body) else str(body).strip())[:20000]
        cn, posts, news = (extra.get("cn") or {}).get(str(aid)), (extra.get("posts") or {}).get(str(aid)) or [], (extra.get("news") or {}).get(str(aid)) or []
        if cn:
            body += "\n[중문 요약] " + cn
        for p in posts:
            body += f"\n[공식 채널 {p['at'][5:10]}] " + re.sub(r"\s*\n\s*", " / ", p["text"])
        for n in news:
            body += f"\n[{'공식 채널' if n.get('ch') else '언론 보도'} {n['at'][5:10]}] {n['title']} — {n['text']}"
        if len(body) > 80:
            it["body"] = body
        per = next((x for x in map(G.period, posts) if x), None) or next((x for x in map(GN.period_of, news) if x), None)
        if per:
            it["chan"] = per
        out.append(it)
    return out


def _gate_list(lang: str, page: int) -> list:
    """게이트 공식 공지 목록 (POST /ann/list_article, 키 불필요). 제목과 200자 요약까지만 준다."""
    r = requests.post("https://api.gateio.ws/api/v4/ann/list_article", timeout=TIMEOUT, headers={**UA, "Accept": "application/json", "Content-Type": "application/json"},
                      json={"page": str(page), "size": "50", "lang": lang, "pinned": 0})
    r.raise_for_status()
    return [a for a in walk(r.json()) if a.get("id") and a.get("title")]


def _gate_extra(rows: list, errs: list) -> dict:
    """공지 번호별 보충 자료 {cn: 중문 요약, posts: 공식 채널 글, news: 속보}. 한 번 붙은 글은 저장해 두어 접속이 끊겨도 내용이 바뀌지 않는다."""
    import gate_channel as G
    import gate_news as GN
    path = DATA / "gate_extra.json"
    st = {"last": 0, "cn": {}, "posts": {}, "news": {}, "wait": [], **load_json(path, {})}
    want = {str(a["id"]) for a in rows if is_event(a["title"]) and not GATE_LISTING.search(a["title"])}
    try:
        for page in (1, 2):
            for a in _gate_list("cn", page):
                if str(a["id"]) in want and len(a.get("brief") or "") > 20:
                    st["cn"].setdefault(str(a["id"]), re.sub(r"\s+", " ", f"{a['title']} — {a['brief']}").strip())  # 중문 제목에만 있는 조건(당첨률·인원)도 있음
            time.sleep(0.5)
    except Exception as e:  # noqa: BLE001
        errs.append(f"중문 요약 {type(e).__name__}: {str(e)[:80]}")
    try:
        new = G.fetch(http_get, st["last"])
        posts = [p for p in st["wait"] if not any(q["id"] == p["id"] for q in new)] + new
        hit = G.match(posts, [{"id": a["id"], "title": a["title"], "posted": str(a.get("release_time") or "")[:10]} for a in rows if a.get("release_time")])
        used = set()
        for nid, ps in hit.items():
            used |= {p["id"] for p in ps}
            if nid in want:
                st["posts"][nid] = G.keep(st["posts"].get(nid) or [], ps)
        cut = (now_kst() - dt.timedelta(days=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        st["wait"] = [p for p in posts if p["id"] not in used and p["at"] >= cut]  # 공지보다 글이 먼저 올라온 경우를 위해 이틀 보관
        st["last"] = max([st["last"]] + [p["id"] for p in posts])
        st["at"] = now_kst().isoformat(timespec="seconds")
    except Exception as e:  # noqa: BLE001
        errs.append(f"공식 채널 {type(e).__name__}: {str(e)[:80]}")
    day = lambda a: str(a.get("release_time") or "")[:10]
    ann = [{"id": a["id"], "title": a["title"] + " " + (a.get("brief") or ""), "cn": st["cn"].get(str(a["id"]), ""), "posted": day(a)} for a in rows if day(a)]
    # 중문 공식 채널: 기간이 적힌 글만 쓴다 (나머지는 홍보 글)
    try:
        new = G.fetch(http_get, st.get("zlast", 0), 12 if st.get("zlast") else 4, G.URL_ZH)
        posts = [p for p in st.get("zwait") or []] + [x for x in map(GN.from_post, new) if GN.period_of(x)]
        hit, used = GN.match(posts, ann), set()
        for nid, xs in hit.items():
            used |= {x["id"] for x in xs}
            if nid in want:
                st["news"][nid] = GN.keep(st["news"].get(nid) or [], xs)
        cut = (now_kst() - dt.timedelta(days=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        st["zwait"] = [x for x in posts if x["id"] not in used and x["at"] >= cut]
        st["zlast"] = max([st.get("zlast", 0)] + [p["id"] for p in new])
    except Exception as e:  # noqa: BLE001
        errs.append(f"공식 채널(중문) {type(e).__name__}: {str(e)[:80]}")
    # 속보: 공식 자료에 기간이 없는 최근 공지가 있을 때만, 50분에 한 번
    recent = (now_kst() - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    need = [a for a in rows if str(a["id"]) in want and day(a) >= recent and not any(map(G.period, st["posts"].get(str(a["id"])) or []))
            and not any(map(GN.period_of, st["news"].get(str(a["id"])) or []))]
    if need and (st.get("news_at") or "") < (now_kst() - dt.timedelta(minutes=50)).isoformat(timespec="seconds"):
        try:
            arts = GN.fetch(requests.post, (now_kst() - dt.timedelta(days=8)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"))
            hit = GN.match(arts, ann)
            for nid, xs in hit.items():
                if nid in want:
                    st["news"][nid] = GN.keep(st["news"].get(nid) or [], xs)
            st["news_at"] = now_kst().isoformat(timespec="seconds")
        except Exception as e:  # noqa: BLE001
            errs.append(f"속보 {type(e).__name__}: {str(e)[:80]}")
    floor = max([int(a["id"]) for a in rows] or [0]) - 900  # 오래된 공지 자료는 정리
    for k in ("cn", "posts", "news"):
        st[k] = {i: v for i, v in st[k].items() if int(i) >= floor}
    save_json(path, st)
    GATE_STATE.update(channel_at=st.get("at", ""), linked=len(st["posts"]), news_at=st.get("news_at", ""), news=len(st["news"]),
                      errors=[x for x in errs if x.startswith(("중문", "공식 채널", "속보"))][:3])
    return st


def src_gate():
    """게이트: 공식 API(런치풀·공지 목록) + 공식 텔레그램 채널 글. 웹 공지 페이지는 프로그램 접속이 막혀 있어(403) 열지 않는다."""
    out, errs = [], []
    dbg = os.environ.get("DEBUG_DIR")
    base = "https://api.gateio.ws/api/v4"
    # 1) 런치풀 (응답 구조 확인됨)
    try:
        data = http_get(base + "/launch/project-list", headers={"Accept": "application/json"}).json()
        if dbg:
            Path(dbg).mkdir(parents=True, exist_ok=True)
            (Path(dbg) / "gate-launchpool.json").write_text(json.dumps(data, ensure_ascii=False)[:30000], encoding="utf-8")
        for raw in (data if isinstance(data, list) else walk(data)):
            if not isinstance(raw, dict) or not raw.get("name") or "reward_pools" not in raw:
                continue
            st, en = raw.get("start_timest", ""), raw.get("end_timest", "")
            ms = lambda v: int(v) * (1000 if int(v) < 10**11 else 1) if str(v).isdigit() else None
            s_, e_ = ms_to_date(ms(st)) if ms(st) else "", ms_to_date(ms(en)) if ms(en) else ""
            coins = "·".join(str(p.get("coin")) for p in raw.get("reward_pools") or [])
            it = item("gate", f"Launchpool: {raw['name']} 받기 — {coins} 예치", f"https://www.gate.com/launchpool?pid={raw.get('pid')}",
                      s_, s_, e_, src="공식 API (Gate Launchpool)", period=f"{s_} ~ {e_}")
            if ms(st) and ms(en):
                it["period_kst"] = f"{ms_to_kst(ms(st))} ~ {ms_to_kst(ms(en))} (KST)"
                it["period_basis"] = "공식 API (시각 포함)"
            _gate_launchpool_detail(it, raw)
            it["api_event"] = True
            out.append(it)
    except Exception as e:  # noqa: BLE001
        errs.append(f"launchpool {type(e).__name__}: {str(e)[:90]}")
    # 2) 공지 목록 100건 + 중문 요약 + 공식 텔레그램 채널 글. 셋 다 로그인·키·승인이 필요 없다.
    #    (캔디드롭·HODLer 목록 API는 회원 키가 있어야 응답: 2026-12-24 "Missing required header: KEY" 재확인)
    rows = []
    for page in (1, 2):
        try:
            rows += _gate_list("en", page)
        except Exception as e:  # noqa: BLE001
            errs.append(f"공지 {page}쪽 {type(e).__name__}: {str(e)[:90]}")
            break
    if rows:
        out += _gate_ann_items(rows, _gate_extra(rows, errs))
    else:
        errs.append("ann: 항목 0")
    if dbg:
        Path(dbg).mkdir(parents=True, exist_ok=True)
        (Path(dbg) / "gate-errors.txt").write_text("\n".join(errs), encoding="utf-8")
    if out:
        return out
    raise RuntimeError("Gate 실패 — " + " | ".join(errs)[:300])

def src_bithumb():
    """전체 공지 목록에서 분류가 '이벤트'·'수수료 이벤트'인 글만 (기존 category=2는 '신규서비스' 분류였음)."""
    out, seen = [], set()
    for url in ("https://feed.bithumb.com/notice", "https://feed.bithumb.com/notice?page=2"):
        try:
            soup = BeautifulSoup(http_get(url).text, "html.parser")
        except Exception:  # noqa: BLE001
            if out:
                break
            raise
        for a in soup.find_all("a", href=True):
            if not re.search(r"/notice/\d+", a["href"]):
                continue
            raw = a.get_text(" ", strip=True)
            if not re.match(r"^(?:수수료 이벤트|이벤트|신규서비스/이벤트)\s", raw):
                continue
            full = urllib.parse.urljoin("https://feed.bithumb.com", a["href"])
            if full in seen:
                continue
            seen.add(full)
            posted = ""
            m = re.search(r"\s*(20\d\d)[-.](\d{1,2})[-.](\d{1,2})\.?$", raw)
            if m:
                posted, raw = _d(*m.groups()), raw[:m.start()].strip()
            title = re.sub(r"^(?:수수료 이벤트|이벤트|신규서비스/이벤트)\s+", "", raw)
            title = re.sub(r"\s*NEW$", "", title)
            it = item("bithumb", title, full, posted)
            it["api_event"] = True  # 빗썸이 '이벤트'로 분류한 글 (제목에 이벤트 낱말이 없어도 인정)
            out.append(it)
    return out


def coinone_periods(html: str) -> dict:
    """코인원 공지 화면에 함께 실려 오는 공지 목록 데이터에서 이벤트 기간을 읽음 → {공지 번호: 기간}. (본문에는 기간이 그림으로만 있음)"""
    h = html.replace("\\\\", "\\").replace('\\"', '"')
    cut, out = list(re.finditer(r'"id":(\d+),"category":"', h)), {}
    for a, b in zip(cut, cut[1:] + [None]):
        seg = h[a.start(): min(b.start() if b else len(h), a.start() + 4000)]
        m = re.search(r'"eventPeriod":\{"startDate":"\$D([\d\-T:.]+)Z","endDate":"\$D([\d\-T:.]+)Z"\}', seg)
        if m:
            s, e = (dt.datetime.fromisoformat(x + "+00:00").astimezone(KST) for x in m.groups())
            if e > s:
                out[a[1]] = {"start": s.date().isoformat(), "end": e.date().isoformat(), "exact": True, "basis": "코인원 공지 데이터 (시각 포함)",
                             "period_kst": f"{s:%Y-%m-%d %H:%M} ~ {e:%Y-%m-%d %H:%M} (KST)"}
    return out


def src_coinone():
    """분류가 '이벤트'·'수수료 이벤트'인 글은 거래소가 이벤트로 정한 것이므로 제목 낱말 검사를 건너뛴다."""
    html = http_get("https://coinone.co.kr/info/notice").text
    items = anchors("", r"/info/notice/\d+", "coinone", "https://coinone.co.kr", html=html)
    evs = [i for i in items if i.get("label") in ("이벤트", "수수료 이벤트")]
    per = coinone_periods(html)
    if evs and not per:  # 목록 화면에 데이터가 없으면 공지 화면 하나를 열어 읽음 (같은 목록이 함께 실려 옴)
        try:
            per = coinone_periods(http_get(evs[0]["url"]).text)
        except Exception as e:  # noqa: BLE001
            print(f"[coinone] 기간 데이터 읽기 실패: {e}", file=sys.stderr)
    for i in items:
        i.pop("label", None)
        if i in evs:
            i["api_event"] = True
            p = per.get(i["url"].rstrip("/").rsplit("/", 1)[-1])
            if p:
                i["chan"] = p
    return items


def src_digitalx():
    """디지털엑스(2026-09-16에 코빗에서 이름 변경) 공식 API: 최근 공지 20건, 키 불필요."""
    r = http_get("https://api.digitalx.miraeasset.com/v2/notices").json()
    rows = r.get("data") if isinstance(r, dict) else r
    if not rows:
        raise RuntimeError("디지털엑스 공지 API가 비어 있음")
    return [item("korbit", a["title"], a["url"], ms_to_date(a.get("createdAt"))) for a in rows if a.get("title") and a.get("url")]


def src_gopax():
    """고팍스 공식 API: 이벤트로 분류된 공지(type=3)만, 본문 포함, 키 불필요."""
    out = []
    for a in http_get("https://api.gopax.co.kr/notices", params={"limit": 20, "page": 0, "type": 3}).json():
        if not a.get("title") or not a.get("id"):
            continue
        it = item("gopax", re.sub(r"^\[이벤트\]\s*", "", a["title"]), f"https://www.gopax.co.kr/notice/{a['id']}", str(a.get("createdAt") or "")[:10] or "2000-01-01")
        it["body"] = soup_text(BeautifulSoup(a.get("content") or "", "html.parser"))[:20000]
        it["api_event"] = True
        out.append(it)
    return out


def src_upbit():  # 업비트 웹 내부 API — 해외 서버 차단 가능성 높음
    r = http_get("https://api-manager.upbit.com/api/v1/announcements",
                 params={"os": "web", "page": 1, "per_page": 20, "category": "event"}).json()
    out = []
    for a in walk(r):
        if a.get("id") and a.get("title") and (a.get("listed_at") or a.get("first_listed_at")):
            out.append(item("upbit", a["title"], f"https://upbit.com/service_center/notice?id={a['id']}",
                            str(a.get("listed_at") or a.get("first_listed_at"))[:10]))
    return out


def src_okx():  # 공식 공지 API: 공지 종류 목록을 먼저 받아 이벤트성 종류만 조회
    hdr = {"Accept-Language": "en-US"}
    errs = []
    types = []
    try:
        r = http_get("https://www.okx.com/api/v5/support/announcement-types", headers=hdr).json()
        if str(r.get("code")) not in ("0", ""):
            errs.append(f"types code={r.get('code')} {r.get('msg', '')}")
        for a in walk(r):
            t = a.get("annType")
            if isinstance(t, str) and re.search(r"event|activ|promo|campaign|earn|jumpstart", t, re.I):
                types.append(t)
    except Exception as e:  # noqa: BLE001
        errs.append(f"types {type(e).__name__}: {str(e)[:80]}")
    out = []
    for t in (types or ["announcements-latest-events"])[:4]:
        try:
            r = http_get("https://www.okx.com/api/v5/support/announcements", headers=hdr, params={"annType": t}).json()
            if str(r.get("code")) not in ("0", ""):
                errs.append(f"{t} code={r.get('code')} {r.get('msg', '')}")
            for a in walk(r):
                if a.get("title") and a.get("url"):
                    out.append(item("okx", a["title"], a["url"], ms_to_date(a.get("pTime"))))
        except Exception as e:  # noqa: BLE001
            errs.append(f"{t} {type(e).__name__}: {str(e)[:80]}")
    if out:
        return out
    raise RuntimeError("OKX 공지 API 실패 — " + " | ".join(errs)[:300])


NEWS_QUERIES = [("upbit", ["업비트"]), ("bithumb", ["빗썸"]), ("coinone", ["코인원"]), ("korbit", ["디지털엑스", "코빗"]), ("gopax", ["고팍스"])]


def src_news():
    """국내 거래소 이벤트 보도 (Google 뉴스 RSS). 거래소명+이벤트 단어가 제목에 모두 있어야 채택."""
    out = []
    for ex, names in NEWS_QUERIES:
        time.sleep(3)  # 뉴스 검색 과다 요청(429) 방지
        q = urllib.parse.quote(f"{names[0]} 이벤트 when:7d")
        r = http_get(f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko")
        soup = BeautifulSoup(r.text, "xml")
        for it in soup.find_all("item")[:15]:
            title = (it.title.get_text() if it.title else "").rsplit(" - ", 1)[0]
            strong = ("이벤트", "에어드랍", "에어드롭", "프로모션", "경품", "페이백", "랭킹전", "리워드", "캐시백", "증정")
            if not any(n in title for n in names) or not is_event(title) or not any(w in title for w in strong):
                continue
            link = it.link.get_text() if it.link else ""
            pub = it.pubDate.get_text() if it.pubDate else ""
            try:
                posted = dt.datetime.strptime(pub[:25], "%a, %d %b %Y %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone(KST).strftime("%Y-%m-%d")
            except ValueError:
                posted = today_str()
            press = it.source.get_text() if it.source else "언론"
            out.append(item(ex, title, link, posted, src=f"언론 보도({press})"))
    return out


SOURCES = {
    "binance": src_binance, "bybit": src_bybit, "bybit_launchpool": src_bybit_launchpool, "bybit_splash": src_bybit_splash, "bybit_puzzle": src_bybit_puzzle, "bitget": src_bitget, "bitget_promo": src_bitget_promo, "gate": src_gate, "okx": src_okx,
    "upbit": src_upbit, "bithumb": src_bithumb, "coinone": src_coinone, "digitalx": src_digitalx, "gopax": src_gopax, "news": src_news,
}


# ─────────────────────────────── AI 보강 (선택) ───────────────────────────────
AI_MODEL = os.environ.get("AI_MODEL", "claude-haiku-5-5")


def ai_enrich(ev: dict, text: str) -> dict | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not text:
        return None
    prompt = (
        "아래는 암호화폐 거래소 이벤트 공지 본문이다. 공지에 있는 사실만 써서 JSON 하나로 답하라. 없는 값은 빈 문자열.\n"
        '{"title":"한국어 제목","period":"기간(KST로 환산, 한 줄)","start":"YYYY-MM-DD","end":"YYYY-MM-DD",'
        '"reward":"보상 한 줄","eligibility":"대상 한 줄","how":"참여 방법 한 줄","summary":"2~3문장 요약",'
        '"rules":["핵심 유의사항"],"detail":[{"h":"소제목","items":["공지 수치·조건을 항목별로"]}],'
        '"strategy":{"verdict":"추천|선택|소액만|비추천","summary":"한 줄 결론","steps":["실행 순서"],'
        '"capital":"필요 자본·수수료 비용 vs 기대 보상(숫자)","risks":["리스크"]}}\n'
        "전략은 한국 거주 개인투자자 관점(수수료 대비 보상, 선착순, 국내 경품 제세공과금 22%, 해외 거래소의 한국 거주자 참여 가능 여부).\n\n"
        f"거래소: {ev['ex']}\n제목: {ev['title']}\nURL: {ev['url']}\n본문:\n{text[:12000]}"
    )
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=90, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": AI_MODEL, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        txt = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        m = re.search(r"\{.*\}", txt, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:  # noqa: BLE001 — 보강 실패는 무시하고 템플릿 유지
        print(f"  AI 보강 실패: {e}", file=sys.stderr)
        return None


# ─────────────────────────────── 병합·저장 ───────────────────────────────
def ev_id(ex: str, url: str) -> str:
    return f"{ex}-" + hashlib.sha1(url.encode()).hexdigest()[:10]


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


KO_EN = {"스테이킹": "staking", "런치풀": "launchpool", "캔디드롭": "candydrop", "예측시장": "prediction", "예측": "prediction",
         "챌린지": "challenge", "신규": "new", "유저": "user", "퀴즈": "quiz", "토너먼트": "tournament", "트레이딩": "trading",
         "현물": "spot", "시즌": "season", "에어드롭": "airdrop", "추천": "referral", "웰컴": "welcome", "위크": "week", "리더보드": "leaderboard"}
PROGRAM = {"splash", "puzzle", "launchpool", "candydrop", "hodler", "staking", "prediction", "tournament", "quiz", "referral", "welcome", "airdrop", "megadrop"}


def _tokens(t: str) -> set:
    low = re.sub(r"(?<=\d),(?=\d)", "", t.lower())
    for k, v in KO_EN.items():
        low = low.replace(k, f" {v} ")
    low = re.sub(r"(\d+)(?:st|nd|rd|th|기|회|차)\b", r"\1", low)
    return set(re.findall(r"[0-9a-z가-힣]{2,}|\b\d+\b", low))


QUEUE_FILE = DATA / "fetch_queue.json"  # Claude 예약 작업이 처리할 목록 (수집기가 매번 다시 만듦)


note_text, note_key = AZ.note_text, AZ.note_key


def gate_source(ev: dict, brief: str) -> None:
    """게이트 공지: 처음엔 요약뿐이다가 나중에 중문 요약·채널 글이 붙는다. 앞 단계에서 쓴 정리본도 '보충 대기'로 계속 보여 주도록 지문을 남긴다."""
    cuts = [m.start() for m in GATE_PART.finditer(brief)]
    ev["nkey_prev"] = [k for k in (note_key(ev.get("title", ""), brief[:c]) for c in cuts) if k]
    ev["bkey"] = hashlib.md5(brief.encode()).hexdigest()[:10]


def given_period(ev: dict, chan: dict | None) -> None:
    """공지 본문이 아닌 곳에서 얻은 기간. 거래소가 데이터로 준 값(exact)은 항상 쓰고, 공식 채널 글의 기간은 본문에 기간이 없을 때만 쓴다."""
    if chan and (chan.get("exact") or not ev.get("end")):
        ev.update(start=chan.get("start") or ev.get("start") or "", end=chan["end"], period_kst=chan["period_kst"], period_basis=chan.get("basis") or "게이트 공식 채널 글")
        ev.pop("ongoing", None)


def set_note_source(ev: dict, text: str) -> None:
    """이 이벤트를 정리할 때 쓸 원문 발췌와 그 지문(key)을 남긴다. 정리본이 이미 있으면 발췌는 저장하지 않는다."""
    t = note_text(ev.get("title", ""), text) if text else ""
    rd = AZ.reg_deadline(text) if text else None
    if rd:
        ev["reg_end"] = rd.isoformat()
    if len(t) >= 60:
        if not AZ.same_source(ev.get("title", ""), text, ev.get("nkey") or ""):  # 띄어쓰기만 바뀐 경우에는 이전 지문을 그대로 둠
            ev["nkey"] = note_key(ev.get("title", ""), text)
        ev["ntext"] = t


def analyze(ev: dict, text: str) -> dict:
    """규칙으로 만든 초안. 화면에는 원문을 읽고 쓴 정리본(notes.json)이 있으면 그것이 우선한다."""
    if ev.get("api_strategy"):
        over = bool(ev.get("end") and ev["end"] < today_str())
        return {**ev["api_strategy"], **({"verdict": "종료", "summary": "이미 종료된 이벤트"} if over else {}), "must": False, "auto": True, "rule": True, "api": True,
                "v": AZ.VERSION, "at": now_kst().strftime("%Y-%m-%d %H:%M")}
    set_note_source(ev, text)
    return AZ.build_strategy(ev, text)


def needs_note(e: dict) -> bool:
    return not (e.get("curated") or e.get("api_strategy") or (e.get("strategy") or {}).get("ai")) and bool(e.get("nkey"))


OFFICIAL = re.compile(r"^https://(?:www\.)?(?:upbit\.com|binance\.com|announcements\.bybit\.com|digitalx\.miraeasset\.com|coinone\.co\.kr|feed\.bithumb\.com|bitget\.com|okx\.com)/")


def check_curated(events: list, fetch_detail, limit: int = 6) -> None:
    """직접 정리한 이벤트도 하루 한 번 원문을 다시 읽어, 종료일이 바뀌었거나 신청이 마감됐는지 확인한다."""
    now, today = now_kst(), now_kst().date()
    old = (now - dt.timedelta(hours=20)).isoformat(timespec="seconds")
    for e in events:
        if limit <= 0:
            break
        if not e.get("curated") or not OFFICIAL.match(e.get("url") or "") or (e.get("end") and e["end"] < today_str()) or (e.get("checked") or "") > old:
            continue
        limit -= 1
        try:
            text = fetch_detail(e["url"], e["ex"])
            if len((text or "").strip()) < 80:
                raise RuntimeError("본문이 비어 있음")
        except Exception as x:  # noqa: BLE001
            print(f"  직접 정리본 대조 실패 {e['url']}: {x}", file=sys.stderr)
            if "본문이 비어 있음" in str(x):  # 화면을 프로그램으로 읽을 수 없는 곳(디지털엑스): 하루 한 번만 시도하고 '대조 안 됨'으로 둠
                e["checked"], e["check"] = now.isoformat(timespec="seconds"), ""
            continue
        debug_dump(e, text)
        e["checked"], msg = now.isoformat(timespec="seconds"), []
        t = AZ.extract_times(AZ.clean_body(text, ""))
        end = t[1].date() if t else None
        if not end:
            x = extract_period(AZ.clean_body(text, ""))[1]
            end = dt.date.fromisoformat(x) if x else None
        if end and e.get("end") and abs((end - dt.date.fromisoformat(e["end"])).days) > 1:
            msg.append(f"종료일이 원문({end})과 다름")
        rd = AZ.reg_deadline(text)
        if rd and rd < today and (e.get("strategy") or {}).get("verdict") != "신청 마감":
            e["strategy"] = {**(e.get("strategy") or {}), "verdict": "신청 마감", "must": False, "summary": f"참여 신청이 {rd:%m-%d}에 마감됨 — 이미 신청한 사람만 남은 과제 진행"}
        if AZ.KOREA_OUT.search(re.sub(r"\s+", " ", text)) and (e.get("strategy") or {}).get("verdict") != "비추천":
            msg.append("원문이 한국 이용자를 제외함")
        e["check"] = " / ".join(msg) or "ok"


def apply_notes(events: list) -> None:
    """원문을 읽고 쓴 정리본을 반영. 원문이 바뀌면(nkey 불일치) 다시 정리 대기열에 넣고, 그동안은 규칙 초안보다 정확한 이전 정리본을 계속 보여 준다."""
    notes = load_json(DATA / "notes.json", {})
    for e in events:
        st = e.get("strategy") or {}
        for k in ("vtext",):
            e.pop(k, None)
        st.pop("verified", None)
        if not needs_note(e):
            continue
        n = notes.get(e["id"])
        more = bool(n) and n.get("key") != e["nkey"]  # 원문에 내용이 더 붙었거나 바뀜: 이전 정리본을 보여 주면서 다시 정리 대기
        changed = more and n.get("key") not in (e.get("nkey_prev") or [])
        if not n or (changed and n["verdict"] != "비추천" and AZ.KOREA_OUT.search(e.get("ntext") or "")):  # 바뀐 원문이 한국을 제외하면 초안(비추천)을 씀
            st["note"] = "wait"
            e.setdefault("wait_from", now_kst().isoformat(timespec="seconds"))
            continue
        if more:
            e.setdefault("wait_from", now_kst().isoformat(timespec="seconds"))
        else:
            e.pop("ntext", None)
            e.pop("wait_from", None)
        e["title_ko"], e["reward"], e["eligibility"], e["how"] = n["title"], n["reward"], n["who"], n["how"]
        if n.get("period") and not e.get("end"):  # 규칙이 못 읽은 기간을 원문을 읽고 채움
            a, b = n["period"].split(" ~ ")
            e.update(start=a[:10], end=b[:10], period_kst=n["period"] + (" (KST)" if ":" in b else " (공지에 시각 표기 없음)"), period_basis="공지 원문 (읽고 확인)")
            e.pop("ongoing", None)
        if st.get("verdict") in ("종료", "신청 마감"):
            continue  # 끝난 이벤트는 종료 표시를 유지
        must = bool(n.get("must")) and not changed  # 바뀐 원문을 다시 읽기 전에는 강력추천으로 두지 않음
        e["strategy"] = {"verdict": "강력추천" if must else n["verdict"], "must": must, "summary": n["summary"], "steps": [x.strip() for x in re.split(r"\s*→\s*|\s*\|\s*", n["how"]) if x.strip()],
                         "capital": n["capital"], "reasons": n["why"],
                         "risks": n["risks"] + (["해외 거래소 — 한국 이용자 참여 가능 여부는 이벤트 화면에서 확인"] if e.get("ex") in AZ.FOREIGN and n["verdict"] != "비추천" else []), "auto": False, "rule": False, "note": "more" if more else "ok",
                         "v": st.get("v"), "at": n.get("at", "")}


def close_registration(events: list) -> None:
    """신청 마감일이 지나면 이벤트가 진행 중이어도 '신청 마감'으로 바꾼다 (매 실행 확인)."""
    for e in events:
        st = e.get("strategy") or {}
        if e.get("reg_end") and e["reg_end"] < today_str() and st.get("verdict") not in ("종료", "신청 마감", "비추천") and not (e.get("end") and e["end"] <= e["reg_end"]):
            e["strategy"] = {**st, "verdict": "신청 마감", "must": False, "summary": f"참여 신청이 {e['reg_end'][5:]}에 마감됨 — 이미 신청한 사람만 남은 과제 진행"}


def over_soon(e: dict, hours: int = 3) -> bool:
    """이미 끝났거나 몇 시간 안에 끝나는 이벤트 (정리해도 쓸 시간이 없음)."""
    m = re.search(r"~ (20\d\d-\d\d-\d\d \d\d:\d\d)", e.get("period_kst") or "")
    if not m:
        return bool(e.get("end") and e["end"] < today_str())
    return dt.datetime.strptime(m[1], "%Y-%m-%d %H:%M").replace(tzinfo=KST) < now_kst() + dt.timedelta(hours=hours)


strip_links = AZ.strip_links


def write_fetch_queue(events: list) -> None:
    """예약 작업이 처리할 목록: 원문을 읽고 정리할 공지(notes)와 한글 제목이 없는 공지(titles). 웹 접속은 필요 없다."""
    today = today_str()
    tko = load_json(DATA / "titles_ko.json", {})
    live = [e for e in events if not e.get("curated") and not (e.get("end") and e["end"] < today)]
    wait = [e for e in live if (e.get("strategy") or {}).get("note") in ("wait", "more") and e.get("ntext") and not over_soon(e)]
    order = {"강력추천": 0, "추천": 1}
    wait.sort(key=lambda e: (e["strategy"]["note"] == "more", order.get(e["strategy"].get("verdict"), 2), e.get("addedAt") or ""))
    ids = {e["id"] for e in wait}
    need_title = [e for e in live if e["id"] not in ids and not re.search(r"[가-힣]", e.get("title_ko") or e.get("title", "")) and e.get("url") not in tko]
    save_json(QUEUE_FILE, {"at": now_kst().isoformat(timespec="seconds"),
                           "notes": [{"id": e["id"], "key": e["nkey"], "title": e["title"], "ex": e["ex"], "cat": e.get("cat"),
                                      "period": e.get("period_kst") or e.get("period") or "", "text": strip_links(e["ntext"])} for e in wait[:40]],
                           "titles": [{"url": e["url"], "title": e["title"]} for e in need_title[:40]]})


GATE_NEED_FILE = DATA / "gate_need.json"  # 본문을 아직 못 읽은 게이트 공지 번호 (docs/gate.html이 이 목록으로 링크를 만든다)


def gate_need(events: list, limit: int = 12) -> list:
    """게이트는 공지 목록 API가 200자 요약만 주므로, 본문(기간·조건)은 공지 정리 작업이 따로 읽어 fetched_bodies.json에 넣는다.
    아직 본문이 없는 진행 중 공지 번호 — 기간조차 모르는 것 먼저, 그다음 새 공지부터."""
    bodies, today, out = load_json(BODIES_FILE, {}), today_str(), []
    for e in events:
        m = re.search(r"/announcements/article/(\d+)$", e.get("url") or "")
        if not m or e.get("src") != "공식 API (Gate 공지)" or e.get("curated") or e.get("excluded") or e["url"] in bodies or (e.get("end") and e["end"] < today) or over_soon(e):
            continue
        out.append((bool(e.get("end") or e.get("ongoing")), -int(m[1])))
    return [-n for _, n in sorted(out)][:limit]


NEWS_STOP = set("이벤트 이벤트를 기념 기념해 진행 진행한다 실시 실시한다 규모 상당 지급 지급한다 고객 회원 이용자 신규 거래 혜택 오픈 출시 개최 개최한다 제공 제공한다 최대 총상금 상금 수수료 무료 리워드 보상 참여 대상 "
                "가상자산 거래소 코인 디지털자산 투자 플랫폼 서비스 프로모션 업비트 빗썸 코인원 코빗 디지털엑스 고팍스 두나무 미래에셋 추첨 경품 에어드랍 에어드롭 신규상장 원화마켓 마켓 추가 이상 이하 전원 누구나 오늘 이번 연다 열어 열고 선보여 선봬 나서 나선다 마련 마련해 시작 시작해 the and for usdt".split())
COIN_WORDS = set("비트코인 이더리움 리플 엑스알피 솔라나 테더 스테이블코인 도지코인 알트코인 원화 btc eth xrp sol usdc usdt doge".split())  # 이 낱말 하나만으로는 같은 이벤트라고 보지 않음


def news_feats(text: str) -> tuple:
    """기사 제목 비교용: (총 보상 금액들, 핵심 낱말들). 같은 이벤트를 기사마다 다르게 부르는 말은 하나로 맞춘다."""
    t = re.sub(r"(?<=\d),(?=\d{3})", "", (text or "").lower())
    t = re.sub(r"실물\s?연계\s?자산|실물\s?자산(?:\s?토큰화)?", " rwa ", t)
    t = re.sub(r"금\s?토큰", " 금토큰 ", t)
    amt = set()
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s?(억|천만|백만|만)(?:\s?(\d+)\s?만)?", t):
        v = float(m[1]) * {"억": 1e8, "천만": 1e7, "백만": 1e6, "만": 1e4}[m[2]] + (float(m[3]) * 1e4 if m[3] else 0)
        if v >= 3e6:
            amt.add(int(v))
    words = {w for w in re.findall(r"[a-z]{3,}|[가-힣]{2,}", re.sub(r"\d+(?:\.\d+)?\s?(?:억|천만|백만|만)\s?원?", " ", t)) if w not in NEWS_STOP}
    return amt, words


def dedupe_news(events: list) -> None:
    """같은 이벤트를 다룬 언론 기사는 1건만 남긴다. 공식 공지·직접 정리본이 있으면 기사는 모두 뺀다."""
    flat = lambda x: re.sub(r"[\s'\"‘’“”]", "", x or "").lower()
    for ex in {e["ex"] for e in events}:
        mine = [e for e in events if e["ex"] == ex and not e.get("excluded")]
        names = {flat(q) for e in mine for q in re.findall(r"['‘“\"]([^'’”\"]{3,20})['’”\"]", e["title"])}
        def feats(e):
            t = flat(e["title"])
            f = {n for n in names if n in t}
            if re.search(r"api.{0,6}수수료무료|수수료무료.{0,6}api|ai에맡긴", t):
                f.add("api수수료무료")
            return f
        groups = []  # 이름이 하나라도 겹치면 같은 묶음 (AI 트레이드 킷 ↔ API 수수료 무료)
        for e in mine:
            f = feats(e)
            if not f:
                continue
            hit = [g for g in groups if g[0] & f]
            merged = (set(f).union(*[g[0] for g in hit]), [x for g in hit for x in g[1]] + [e])
            groups = [g for g in groups if g not in hit] + [merged]
        for _, g in groups:
            news = [e for e in g if e.get("src", "").startswith("언론") and not e.get("curated")]
            if not news or len(g) < 2:
                continue
            news.sort(key=lambda e: (e.get("posted") or "", e["id"]))
            for e in (news if len(news) < len(g) else news[1:]):
                e["excluded"] = "같은 이벤트의 언론 기사 중복"
        # 따옴표로 묶인 이벤트 이름이 없는 기사: 총 보상 금액이 같거나 핵심 낱말이 2개 이상 겹치면 같은 이벤트
        news = sorted((e for e in mine if e.get("src", "").startswith("언론") and not e.get("curated") and not e.get("excluded")), key=lambda e: (e.get("posted") or "", e["id"]))
        full = lambda e: news_feats(e["title"] + " " + (e.get("title_ko") or ""))
        near = lambda a, b: a.get("curated") or b.get("curated") or not (a.get("posted") and b.get("posted")) \
            or abs((dt.date.fromisoformat(a["posted"]) - dt.date.fromisoformat(b["posted"])).days) <= 10
        def short(x, y):  # "금토큰 거래 이벤트 열어"처럼 내용이 한두 낱말뿐인 기사: 그 낱말이 며칠 안에 시작한 확인된 이벤트에 모두 들어 있으면 같은 이벤트
            a, w = x[0], x[1][1]
            if not (y[0].get("curated") or not str(y[0].get("src", "")).startswith("언론")) or x[1][0] or not w or not w <= y[1][1] or w <= COIN_WORDS:
                return False
            d = y[0].get("start") or y[0].get("posted")
            return bool(d and a.get("posted")) and -2 <= (dt.date.fromisoformat(a["posted"]) - dt.date.fromisoformat(d)).days <= 5
        same = lambda x, y: (x[1][0] & y[1][0] or len(x[1][1] & y[1][1]) >= 2 or short(x, y)) and near(x[0], y[0])
        groups = [[(e, full(e))] for e in mine if e not in news and not e.get("excluded") and not (e.get("end") and e["end"] < today_str())]
        for e in news:  # 기사 하나가 두 묶음을 이어 줄 수 있으므로 겹치는 묶음은 모두 합침
            x = (e, full(e))
            hit = [g for g in groups if any(same(x, y) for y in g)]
            groups = [g for g in groups if g not in hit] + [[y for g in hit for y in g] + [x]]
        for g in groups:
            arts = [y[0] for y in g if y[0] in news]
            for e in (arts if len(arts) < len(g) else arts[1:]):
                e["excluded"] = "같은 이벤트의 언론 기사 중복"


COIN_PROGRAM = re.compile(r"^(launchpool|token splash|puzzle hunt):\s*(\S+)", re.I)
ROUND = re.compile(r"(?:phase|round|season|episode|ep|part|vol|week|month|edition|day|candydrop|시즌|제|#)[\s.#]*(\d{1,4})(?![\d,.%])|(?<![\d,.])(\d{1,4})(?:st|nd|rd|th|기|회차|차|탄)(?![a-z가-힣])", re.I)


def rounds(t: str) -> set:
    """제목에 적힌 회차 번호 (Phase 11, 10기, Week 2, #3, 197th …)."""
    return {int(x) for m in ROUND.finditer(t or "") for x in m.groups() if x}


def title_sim(a: str, b: str) -> float:
    ca, cb = COIN_PROGRAM.match(a or ""), COIN_PROGRAM.match(b or "")
    if ca and cb and (ca[1].lower(), ca[2]) != (cb[1].lower(), cb[2]):
        return 0.0  # 같은 프로그램이라도 코인이 다르면 다른 이벤트
    ra, rb = rounds(a), rounds(b)
    if ra and rb and not ra & rb:
        return 0.0  # 회차가 다르면 다른 이벤트 (이율 100% 같은 숫자가 겹쳐도)
    x, y = _tokens(a), _tokens(b)
    # 회차·시즌 번호가 서로 다르면 다른 이벤트 (예: 시즌16 vs 시즌17, Episode 21 vs 22)
    nx = {w for w in x if w.isdigit() and len(w) <= 4 and not w.startswith("20")}
    ny = {w for w in y if w.isdigit() and len(w) <= 4 and not w.startswith("20")}
    if nx and ny and not (nx & ny):
        return 0.0
    j = len(x & y) / max(1, len(x | y))
    tick = set(re.findall(r"\b[A-Z]{2,6}\b", a)) & set(re.findall(r"\b[A-Z]{2,6}\b", b))
    num = {w for w in x & y if w.isdigit() and not w.startswith("20")}
    if (x & y & PROGRAM) and (tick - {"USDT", "USDC", "USD", "APR", "NEW"} or num):
        return max(j, 0.6)  # 같은 프로그램 + 같은 코인/회차
    return j

def url_key(u: str) -> str:
    """쿼리·언어 경로를 무시한 공지 식별키 (같은 공지의 다른 주소를 하나로)."""
    p = urllib.parse.urlparse(u or "")
    path = p.path.rstrip("/")
    key = path.rsplit("/", 1)[-1].lower() if path else (u or "")
    q = urllib.parse.parse_qs(p.query)
    for k in ("id", "pid", "noticeId", "ev"):
        if q.get(k):
            key += f"?{k}={q[k][0]}"
    return p.netloc.split(".")[-2] + ":" + key if p.netloc.count(".") >= 1 else key


def base_title(t: str) -> str:
    """회차 번호를 뺀 제목."""
    return re.sub(r"[\W_]+", "", ROUND.sub(" ", t or "").lower())


def stale(e: dict) -> bool:
    """종료일을 모르는 이벤트를 언제까지 둘지. 게이트 공지는 기간이 공개되지 않는 경우가 있어 더 짧게 둔다."""
    if e.get("end"):
        return False
    ago = lambda d: (now_kst() - dt.timedelta(days=d)).strftime("%Y-%m-%d")
    if e.get("ongoing") and (e.get("seen") or "") >= ago(10):
        return False  # '별도 공지 시까지'이고 거래소 목록에 아직 있음
    if e.get("src") == "공식 API (Gate 공지)" and not e.get("ongoing"):
        h = re.search(r"\b(\d{2,3})[- ]hour", e.get("title", ""), re.I)
        return e.get("posted", "9999") < ago(int(h[1]) // 24 + 2 if h else GATE_NO_PERIOD_DAYS)
    return e.get("posted", "9999") < ago(NEW_WINDOW_DAYS)


def norm_title(t: str) -> str:
    """같은 제목인지 비교용. 앞부분만 비교하면 뒤에 회차가 적힌 새 이벤트를 놓치므로 전체를 쓴다."""
    return re.sub(r"[\W_]+", "", t.lower())[:300]


def collect(sources=SOURCES, fetch_detail=detail_text):
    events = load_json(EVENTS_FILE, [])
    # 기존 자동 수집분도 현재 필터로 다시 거름 (수동 정리본은 유지)
    events = [e for e in events if e.get("curated") or ((is_event(e["title"]) or (e.get("api_ok") and not any(w in e["title"].lower() for w in HARD_EXCLUDE))) and not stale(e))]
    for e in events:  # 게이트 공지 상대주소 저장분 보정
        if e.get("url", "").startswith("/"):
            e["url"] = urllib.parse.urljoin("https://www.gate.com", e["url"])
        m = COIN_PROGRAM.match(e["title"])
        if m and e["ex"] == "bybit" and not e.get("curated") and "/trade/spot/" in e["url"] and "?ev=" not in e["url"]:
            e["url"] = spotx_url(e["url"], m[2], e.get("start") or "")  # 옛 저장분: 코인별 주소·번호로 전환
            e["id"] = ev_id(e["ex"], e["url"])
    curated_keys = {url_key(e["url"]) for e in events if e.get("curated")}
    events = [e for e in events if e.get("curated") or url_key(e["url"]) not in curated_keys]
    by_url = {}
    for e in events:
        by_url[e.get("url")] = e
        by_url.setdefault(url_key(e.get("url")), e)
    titles = {(e["ex"], norm_title(e["title"])) for e in events}
    skip = {k: v for k, v in load_json(SKIP_FILE, {}).items() if not re.search(r"이미 종료 v\d+$", v) or v.endswith(f"v{AZ.VERSION}")}  # 기간 규칙이 바뀌면 '이미 종료' 판정은 다시
    status = {"lastRun": now_kst().isoformat(timespec="seconds"), "runner": os.environ.get("RUNNER", "github"), "sources": {}}
    fresh, late = [], []
    today = today_str()
    old_cutoff = (now_kst() - dt.timedelta(days=OLD_WINDOW_DAYS)).strftime("%Y-%m-%d")
    cutoff = (now_kst() - dt.timedelta(days=NEW_WINDOW_DAYS)).strftime("%Y-%m-%d")

    prev_status = load_json(STATUS_FILE, {})
    for name, fn in sources.items():
        if name == "news" and os.environ.get("RUNNER") == "imac":
            last = (prev_status.get("sources", {}).get("news") or {}).get("at", "")
            if last and last > (now_kst() - dt.timedelta(hours=3)).isoformat(timespec="seconds"):
                status["sources"][name] = {**prev_status["sources"]["news"], "skipped": "3시간마다 조회(429 방지)"}
                continue
        try:
            try:
                items = fn()
            except (requests.ConnectionError, requests.Timeout) as e:  # 인터넷이 순간 끊긴 경우 잠시 뒤 1회 재시도
                print(f"[{name}] 연결 끊김, 20초 뒤 재시도: {type(e).__name__}", file=sys.stderr)
                time.sleep(20)
                items = fn()
            if os.environ.get("DEBUG_DIR"):
                Path(os.environ["DEBUG_DIR"]).mkdir(parents=True, exist_ok=True)
                (Path(os.environ["DEBUG_DIR"]) / f"list-{name}.json").write_text(
                    json.dumps([{k: i.get(k) for k in ("title", "url", "posted", "end")} for i in items], ensure_ascii=False, indent=0), encoding="utf-8")
            for i in items:
                if i.get("api_event") or i.get("api_detail"):
                    i["api_ok"] = True
            items = [i for i in items if not any(w in (i.get("title") or "").lower() for w in HARD_EXCLUDE)]
            got = [i for i in items if i.get("url") and i.get("title") and (is_event(i["title"]) or (
                i.pop("api_event", False) and not REGION_RE.search(" " + i["title"].lower() + " ")
                and not any(w in i["title"].lower() for w in DONE_WORDS)))]
            status["sources"][name] = {"ok": True, "seen": len(items), "events": len(got), "at": now_kst().isoformat(timespec="seconds"),
                                       "hist": ((prev_status.get("sources", {}).get(name) or {}).get("hist") or [])[-47:] + [len(items)]}
        except Exception as e:  # noqa: BLE001
            pv = prev_status.get("sources", {}).get(name) or {}
            status["sources"][name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}", "fails": pv.get("fails", 0) + 1, "hist": pv.get("hist") or []}
            print(f"[{name}] 실패: {e}", file=sys.stderr)
            continue
        for i in got:
            key = (i["ex"], norm_title(i["title"]))
            old = by_url.get(i["url"]) or by_url.get(url_key(i["url"]))
            if old:  # 기존 항목: 비어 있던 기간만 채움
                if not old.get("curated"):
                    old["seen"] = today  # 거래소 목록에 아직 올라 있음
                for k in ("start", "end", "period"):
                    if i.get(k) and not old.get(k):
                        old[k] = i[k]
                if i.get("api_ok"):
                    old["api_ok"] = True
                if i.get("body") and not old.get("curated") and old.get("src") == "공식 API (Gate 공지)":
                    old["brief"] = i["body"][:4000]
                    given_period(old, i.get("chan"))
                elif (i.get("chan") or {}).get("exact"):
                    given_period(old, i["chan"])
                if i.get("api_detail") and not old.get("curated"):  # 공식 API 값은 매번 최신으로 (연장·시각·풀 현황)
                    for k in ("title", "start", "end", "period_kst", "period_basis", "reward", "eligibility", "how", "summary", "detail", "api_strategy"):
                        if i.get(k):
                            old[k] = i[k]
                continue
            if url_key(i["url"]) in skip:
                continue
            if i.get("api_event") and i.get("src", "").startswith("공식 API (Bybit") and any(
                    e["ex"] == i["ex"] and title_sim(e["title"], i["title"]) >= 0.6 for e in events):
                continue
            if key in titles or (i.get("end") and i["end"] < today):
                continue
            if i["posted"] < cutoff and not i.get("end"):  # 오래된 공지: 본문을 한 번만 읽어 아직 진행 중인지 확인 (연장된 이벤트·상시 혜택)
                if i["posted"] >= old_cutoff and i.get("src") == "공식 공지":
                    titles.add(key)
                    late.append(i)
                continue
            titles.add(key)
            fresh.append(i)

    detail_budget, ai_budget = MAX_DETAIL_FETCH, MAX_AI_ENRICH
    for i in fresh:
        cat = classify(i["title"])
        ev = {"summary": "", "reward": "", "eligibility": "", "how": "", "rules": [], "detail": [],
              **i, "id": ev_id(i["ex"], i["url"]), "cat": i.get("cat") or cat, "addedAt": now_kst().isoformat(timespec="seconds")}
        text, chan = ev.pop("body", ""), ev.pop("chan", None)
        if text and ev["src"] == "공식 API (Gate 공지)":
            text = ev["brief"] = text[:4000]
            first = text[:(GATE_PART.search(text) or re.search(r"$", text)).start()]
            fill_period(ev, first)
            given_period(ev, chan)
            fill_fields(ev, first)
            ev["reward"] = AZ.reward_of(ev["title"], text) or ev.get("reward", "")
            gate_source(ev, text)
            debug_dump(ev, text)
        elif text:  # 목록 API가 본문까지 준 경우 (고팍스) — 웹 페이지를 다시 읽지 않음
            fill_period(ev, text)
            fill_fields(ev, text)
            debug_dump(ev, text)
        elif detail_budget > 0 and not ev["src"].startswith("언론") and not ev.get("api_detail") and ev["src"] != "공식 API (Gate 공지)":
            detail_budget -= 1
            try:
                text = fetch_detail(ev["url"], ev["ex"])
                fill_period(ev, text)
                fill_fields(ev, text)
                debug_dump(ev, text)
                time.sleep(1)
            except Exception as e:  # noqa: BLE001
                print(f"  본문 읽기 실패 {ev['url']}: {e}", file=sys.stderr)
        if ev.get("api_detail") and not ev.get("period_basis"):
            ev["period_basis"] = "공식 API"
        if (chan or {}).get("exact"):
            given_period(ev, chan)
        ev["strategy"] = analyze(ev, text)
        if text and ai_budget > 0:
            ai = ai_enrich(ev, text)
            if ai:
                ai_budget -= 1
                for k in ("period", "start", "end", "reward", "eligibility", "how", "summary"):
                    if isinstance(ai.get(k), str) and ai[k].strip():
                        ev[k] = ai[k].strip()
                if isinstance(ai.get("title"), str) and ai["title"].strip():
                    ev["title_ko"] = ai["title"].strip()
                for k in ("rules", "detail"):
                    if isinstance(ai.get(k), list):
                        ev[k] = ai[k]
                if isinstance(ai.get("strategy"), dict):
                    ev["strategy"] = {**ai["strategy"], "auto": False, "ai": True, "at": now_kst().strftime("%Y-%m-%d %H:%M")}
        if ev.get("end") and ev["end"] < today:  # 이미 끝난 공지는 새로 올리지 않고, 매번 다시 읽지 않도록 기록
            skip[url_key(ev["url"])] = f"{today} 이미 종료 v{AZ.VERSION}"
            continue
        if ev.get("end") and any(e["ex"] == ev["ex"] and e.get("end") == ev["end"] and e.get("start") == ev.get("start") and e["url"] != ev["url"]
                                 and base_title(e["title"]) == base_title(ev["title"]) for e in events):
            skip[url_key(ev["url"])] = f"{today} 같은 캠페인의 다른 회차 공지 (기간 같음)"
            continue
        if not ev["summary"]:
            ev["summary"] = "자동 수집된 공지입니다. 조건·보상은 '원문 공지 열기'로 확인하세요."
        events.append(ev)

    for i in late[:MAX_OLD_CHECK]:
        if detail_budget <= 0:
            break
        ev = {"summary": "", "reward": "", "eligibility": "", "how": "", "rules": [], "detail": [],
              **i, "id": ev_id(i["ex"], i["url"]), "cat": classify(i["title"]), "addedAt": now_kst().isoformat(timespec="seconds"), "seen": today}
        text, chan = ev.pop("body", ""), ev.pop("chan", None)
        try:
            if not text:
                detail_budget -= 1
                text = fetch_detail(ev["url"], ev["ex"])
                time.sleep(1)
            fill_period(ev, text)
            fill_fields(ev, text)
            given_period(ev, chan)
        except Exception as e:  # noqa: BLE001
            print(f"  오래된 공지 확인 실패 {ev['url']}: {e}", file=sys.stderr)
            continue
        if (ev.get("end") or "") >= today or (ev.get("ongoing") and not ev.get("end")):
            debug_dump(ev, text)
            ev["strategy"] = analyze(ev, text)
            events.append(ev)
        else:
            skip[url_key(ev["url"])] = f"{today} 이미 종료 v{AZ.VERSION}" if ev.get("end") else f"{today} 오래된 공지 — 진행 중인지 확인 안 됨"

    today_kst = now_kst().strftime("%Y-%m-%d")
    known_bodies = load_json(BODIES_FILE, {})
    # 기간이 비어 있는 기존 자동 수집 이벤트: 본문을 다시 읽어 기간 보강 (이벤트당 최대 3회 시도)
    for ev in events:
        if ev.get("curated"):
            continue
        if ev.get("api_detail") or ev.get("src", "").startswith("언론") or ev.get("src") == "공식 API (Gate 공지)":
            brief = ""
            if ev.get("src") == "공식 API (Gate 공지)":  # 게이트 공지는 목록 요약(200자 안팎)이 유일한 원문
                brief = ev.get("brief") or ("" if (ev.get("summary") or "").startswith("자동 수집된 공지") else ev.get("summary") or "")
            grown = bool(brief) and ev.get("bkey") != hashlib.md5(brief.encode()).hexdigest()[:10] and ev.get("url") not in known_bodies  # 중문 요약·채널 글이 새로 붙음
            if ev.get("api_strategy") or (ev.get("strategy") or {}).get("v") != AZ.VERSION or (brief and not ev.get("nkey")) or grown:
                if brief and ev.get("url") not in known_bodies:
                    ev["reward"] = AZ.reward_of(ev["title"], brief)
                    gate_source(ev, brief)
                ev["strategy"] = analyze(ev, brief)
            continue
        if ev.get("end") and ev["end"] < today_kst:
            if (ev.get("strategy") or {}).get("v") != AZ.VERSION:
                ev["strategy"] = analyze(ev, "")
            continue
        if ev.get("end") and not ev.get("period_kst") and ev["end"] > (now_kst() + dt.timedelta(days=200)).strftime("%Y-%m-%d"):
            ev.pop("end", None); ev.pop("period", None); ev.pop("period_basis", None)
        need = (not ev.get("ongoing") and not ev.get("end")) or not ev.get("detail") or (ev.get("strategy") or {}).get("v") != AZ.VERSION \
            or not ev.get("period_kst")
        if not need or (ev.get("tries", 0) >= 4 and (ev.get("strategy") or {}).get("v") == AZ.VERSION):
            continue
        if detail_budget <= 0:
            continue  # 본문 읽기 한도 — 접속이 필요 없는 재분석(위쪽)은 계속 진행
        detail_budget -= 1
        ev["tries"] = ev.get("tries", 0) + 1
        try:
            text = fetch_detail(ev["url"], ev["ex"])
            if len((text or "").strip()) < 40:
                raise RuntimeError("본문이 비어 있음")  # 기존 값을 지우지 않도록 여기서 멈춤
            changed = (ev.get("strategy") or {}).get("v") != AZ.VERSION
            old = {k: ev.pop(k) for k in ("start", "end", "period", "period_kst", "period_basis", "ongoing") if k in ev} if changed or not ev.get("period_basis") else {}
            if changed:
                for k in ("reward", "eligibility", "how", "detail", "summary", "excerpt"):  # 규칙이 바뀌면 본문 해석도 새로
                    ev.pop(k, None)
            fill_period(ev, text)
            fill_fields(ev, text)
            if not ev.get("end") and not ev.get("ongoing"):  # 다시 읽어도 못 찾으면 예전 값 유지
                for k, v in old.items():
                    ev.setdefault(k, v)
            if not (ev.get("strategy") or {}).get("ai"):
                ev["strategy"] = analyze(ev, text)
            debug_dump(ev, text)
            time.sleep(1)
        except Exception as e:  # noqa: BLE001
            print(f"  기간 보강 실패 {ev['url']}: {e}", file=sys.stderr)
            if ev["tries"] >= 4 and (ev.get("strategy") or {}).get("v") != AZ.VERSION and not (ev.get("strategy") or {}).get("ai"):
                ev["strategy"] = analyze(ev, "")  # 본문을 끝내 못 읽으면 남은 정보로 재분석 (매번 재시도하지 않도록)

    # 카테고리는 매 실행 제목으로 다시 매김 (분류 규칙이 바뀌어도 기존 이벤트에 반영). 수동본은 규칙이 '기타'면 기존 값 유지
    for e in events:
        c = classify(e.get("title", ""))
        if e.get("curated") and c == "기타":
            c = OLD_CAT.get(e.get("cat"), e.get("cat") or "기타")
        e["cat"] = c

    # 한글 제목 (Claude 예약 작업이 채움) — docs/data/titles_ko.json {url: 한글 제목}
    tko = load_json(DATA / "titles_ko.json", {})
    for e in events:
        if tko.get(e.get("url")) and not e.get("curated"):
            e["title_ko"] = tko[e["url"]]

    # 외부에서 읽어 온 본문(게이트 등 자동 접속이 막힌 공지) 반영 — docs/data/fetched_bodies.json {url: text}
    bodies = load_json(BODIES_FILE, {})
    body_mark = lambda b: hashlib.md5(f"{b}{AZ.VERSION}·2".encode()).hexdigest()[:10]  # 표시 방식을 바꾸면 끝 숫자를 올림
    for e in events:
        b = bodies.get(e.get("url"))
        if not b or e.get("curated") or e.get("body_src") == body_mark(b):
            continue
        for k in ("start", "end", "period", "period_kst", "period_basis", "reward", "eligibility", "how", "detail", "summary"):
            e.pop(k, None)
        fill_period(e, b)
        if e.get("period_kst") and e.get("period_basis", "").startswith("공지 원문"):
            e["period_basis"] = e["period_basis"].replace("공지 원문", "공지 원문 (Claude가 읽어 옴)")
        fill_fields(e, b)
        e["detail"] = brief_detail(e, b) or e.get("detail") or []
        e["strategy"] = analyze(e, b)
        e["body_src"] = body_mark(b)

    check_curated(events, fetch_detail)

    # 수동 정리본은 직접 쓴 전략을 유지하되, 강력추천 여부만 같은 규칙으로 판정
    for e in events:
        if e.get("curated") and e.get("strategy"):
            txt = " ".join([e.get("summary", ""), e.get("reward", ""), e.get("eligibility", ""), e.get("how", "")] +
                           [" ".join(d.get("items", [])) for d in e.get("detail") or []])
            r = AZ.build_strategy(e, txt)
            e["strategy"]["must"] = r.get("must", False)
            if r.get("must"):
                e["strategy"]["verdict"] = "강력추천"
                e["strategy"]["reasons"] = r["reasons"][:1] + (e["strategy"].get("reasons") or [])[:3]
        if e.get("src") == "공식 API (Gate 공지)" and GATE_LISTING.search(e.get("title", "")):
            e["excluded"] = "게이트 런치풀은 전용 API로 수집"

    # 수동 정리본과 같은 이벤트(제목 유사)는 자동 수집분을 지우고, 수동본에 없는 기간만 채움
    for c in [e for e in events if e.get("curated")]:
        for a in events:
            if a.get("curated") or a.get("excluded") or a["ex"] != c["ex"] or title_sim(a["title"], c["title"]) < 0.5:
                continue
            if c.get("end") and a.get("end") and abs((dt.date.fromisoformat(c["end"]) - dt.date.fromisoformat(a["end"])).days) > 1:
                continue  # 종료일이 다르면 다른 회차
            if c.get("end") and (a.get("posted") or "") > c["end"]:
                continue  # 끝난 뒤에 올라온 공지는 다음 회차
            for k in ("start", "end", "period_kst", "period_basis"):
                if a.get(k) and not c.get(k):
                    c[k] = a[k]
            a["excluded"] = True

    dedupe_news(events)

    # 종료 후 오래된 항목 정리
    drop_before = (now_kst() - dt.timedelta(days=KEEP_ENDED_DAYS)).strftime("%Y-%m-%d")
    for e in events:
        if e.get("excluded") or (e.get("end") and e["end"] < drop_before):
            skip[url_key(e["url"])] = f"{now_kst():%Y-%m-%d} {e.get('excluded') if isinstance(e.get('excluded'), str) else '중복/종료'}"
    skip = {k: v for k, v in skip.items() if v[:10] >= (now_kst() - dt.timedelta(days=90)).strftime("%Y-%m-%d")}
    save_json(SKIP_FILE, skip)
    events = [e for e in events if (not e.get("end") or e["end"] >= drop_before) and not e.get("excluded")]
    apply_notes(events)
    close_registration(events)  # 정리본을 반영한 뒤에도 신청 마감이 우선
    write_fetch_queue(events)  # 제외 처리 뒤에 만들어야 제외된 공지가 대기열에 안 들어감
    need = gate_need(events)
    save_json(GATE_NEED_FILE, need)
    events.sort(key=lambda e: (e.get("end") or "9999", e.get("posted") or ""))
    try:
        status["logos"] = ensure_logos()
    except Exception as e:  # noqa: BLE001
        status["logos"] = {"error": str(e)[:100]}
    try:  # iMac 로컬 AI(Ollama) 사용 가능 여부 점검 (번역 기능 준비용, 조회만 함)
        r = requests.get("http://localhost:11434/api/tags", timeout=3)
        status["ollama"] = [m.get("name") for m in r.json().get("models", [])]
    except Exception as e:  # noqa: BLE001
        status["ollama"] = f"없음: {type(e).__name__}"
    status["added"] = len(fresh)
    status["total"] = len(events)
    status["gate"] = {**GATE_STATE, "need": len(need)}
    status["reader"] = reader_run()
    try:  # 자동 점검: 겉으로 성공했지만 내용이 틀린 경우를 잡아 상태에 남김
        import audit
        status["audit"] = audit.run(events, status, load_json(QUEUE_FILE, {}), now_kst().isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001
        status["audit"] = {"ok": False, "issues": [f"점검 오류: {type(e).__name__}: {str(e)[:100]}"]}
    save_json(EVENTS_FILE, events)
    save_json(STATUS_FILE, status)
    return events, fresh, status


# ─────────────────────────────── 텔레그램 알림 ───────────────────────────────
EX_KO = {"upbit": "업비트", "bithumb": "빗썸", "coinone": "코인원", "korbit": "디지털엑스", "gopax": "고팍스", "binance": "바이낸스",
         "bybit": "바이빗", "okx": "OKX", "bitget": "비트겟", "gate": "게이트"}


def tg_send(text: str, post=requests.post) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    for chunk in [text[i:i + 3800] for i in range(0, len(text), 3800)]:
        r = post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                 json={"chat_id": chat, "text": chunk, "disable_web_page_preview": True})
        if getattr(r, "status_code", 200) >= 400:
            print(f"텔레그램 전송 실패: {getattr(r, 'text', '')[:200]}", file=sys.stderr)
            return False
    return True


def alert_ready(e: dict) -> bool:
    """원문 정리 대기 중이면 알림을 미룬다. 단 14시간이 지났거나 마감이 하루 안이면 '원문 확인 전' 표시를 달아 보낸다."""
    if (e.get("strategy") or {}).get("note") != "wait":
        return True
    old = (e.get("addedAt") or "") < (now_kst() - dt.timedelta(hours=14)).isoformat(timespec="seconds")
    return old or bool(e.get("end") and e["end"] <= (now_kst() + dt.timedelta(days=1)).strftime("%Y-%m-%d"))


def notify(events, fresh, post=requests.post, site_url=None):
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return []  # 알림 설정이 없는 실행기는 알림 기록을 건드리지 않음 (다른 실행기가 보낼 수 있게)
    state = load_json(STATE_FILE, None)
    first_run = state is None
    state = state or {"new": [], "d1": [], "d1_day": ""}
    site_url = site_url or os.environ.get("SITE_URL", "")
    sent_new = set(state["new"])
    msgs = []
    if first_run:  # 처음 실행: 기존 목록으로 알림 폭탄이 가지 않도록 '이미 알림'으로 표시만
        sent_new.update(e["id"] for e in events)
    else:
        today = now_kst().strftime("%Y-%m-%d")
        new = [e for e in events if e["id"] not in sent_new and not (e.get("end") and e["end"] < today)
               and (e.get("strategy") or {}).get("must") and alert_ready(e)]  # 알림은 '강력추천' 중 원문 재확인을 통과한 것만
        sent_new.update(e["id"] for e in events if e.get("end") and e["end"] < today)
        if new:
            lines = [f"⭐ 강력추천 이벤트 {len(new)}건"]
            for e in new[:15]:
                pk = re.search(r"~ (\d{4}-(\d\d-\d\d \d\d:\d\d))", e.get("period_kst") or "")
                end = f" · ~{pk.group(2)} KST" if pk else (f" · ~{e['end'][5:]}" if e.get("end") else "")
                st = e.get("strategy") or {}
                vd = f"\n{st['verdict']}: {st.get('summary', '')[:60]}" if st.get("verdict") and st.get("verdict") != "종료" else ""
                if st.get("note") == "wait":
                    vd += "\n⚠ 원문 확인 전 — 대상·최소 금액·묶이는 기간을 확인하세요"
                lines.append(f"\n[{EX_KO.get(e['ex'], e['ex'])}] {e.get('title_ko') or e['title']}{end}{vd}\n{e['url']}")
            if len(new) > 15:
                lines.append(f"\n외 {len(new) - 15}건")
            msgs.append("\n".join(lines))
            sent_new.update(e["id"] for e in new)
    # 마감 하루 전 알림: KST 09시 이후 그날 첫 실행에서 1회
    now = now_kst()
    tomorrow = (now + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    if now.hour >= 9 and state.get("d1_day") != now.strftime("%Y-%m-%d"):
        due = [e for e in events if e.get("end") == tomorrow and e["id"] not in state["d1"] and (e.get("strategy") or {}).get("must")]
        if due:
            lines = [f"⏰ 강력추천 이벤트 내일({tomorrow[5:]}) 마감 {len(due)}건"]
            for e in due:
                lines.append(f"\n[{EX_KO.get(e['ex'], e['ex'])}] {e.get('title_ko') or e['title']}\n{e['url']}")
            msgs.append("\n".join(lines))
            state["d1"] = (state["d1"] + [e["id"] for e in due])[-500:]
        state["d1_day"] = now.strftime("%Y-%m-%d")
    for m in msgs:
        tg_send(m + (f"\n\n📋 {site_url}" if site_url else ""), post=post)
    state["new"] = sorted(sent_new)[-2000:]
    save_json(STATE_FILE, state)
    return msgs


if __name__ == "__main__":
    evs, fresh, st = collect()
    print(json.dumps(st, ensure_ascii=False, indent=1))
    notify(evs, fresh)
