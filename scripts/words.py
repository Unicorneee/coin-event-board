"""제목 낱말로 가리기: 이벤트인지(is_event), 어느 유형인지(classify), 같은 이벤트인지(title_sim)."""
from __future__ import annotations

import re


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
              "rewards distribution", "delist", "discontinu", "early termination", "조기 종료"]
ALWAYS_WORDS = ["launchpool", "launchpad", "candydrop", "hodler", "megadrop", "airdrop", "에어드랍", "에어드롭"]
REGION_RE = re.compile(r"(?<![a-z])(" + "|".join(re.escape(w.strip(" ()]")) for w in REGION_WORDS) + r")(?![a-z])")


HARD_EXCLUDE = ["wealth radar", "share consolidation", "strategy series"]  # 프로모션 목록에 있어도 이벤트가 아닌 것


# 기능 변경 안내("Gate CFD Update: Zero-Fee Mode Now Live …")는 보상 낱말이 없으면 이벤트가 아님
FEATURE_RE = re.compile(r"\bupdates?\s*:|^\s*update\b|\bupdate (?:on|to|regarding)\b|\bmode now live\b", re.I)
GAIN_RE = re.compile(r"reward|\bwin\b|\bshare\b|prize|bonus|airdrop|up to|\bearn\b|voucher|gift|raffle|draw|campaign|challenge|competition|promotion", re.I)


# 거래소 이벤트를 다룬 기사지만 참여할 이벤트가 아닌 것 (세금·소송·제재·사고)
NEWS_BAD = re.compile(r"과세|세금|국세|조세|소송|항소|상고|판결|승소|패소|법원|검찰|경찰|기소|고발|제재|과징금|과태료|금감원|금융위|공정위|국감|논란|의혹|피해|해킹|사고|오류|먹통|실적|영업이익|순이익|점유율 (?:하락|급락)|칼럼|사설|인터뷰")


def is_news_event(title: str) -> bool:
    return is_event(title) and not NEWS_BAD.search(title)


# 상장·보안 안내에 흔한 말이라 빼지만, 경품이 함께 적혀 있으면 이벤트다 ("원화 마켓 추가 기념 … 경품 받아가세요")
SOFT = ("신규 거래지원", "원화 마켓 추가", "마켓 추가", "상장 안내", "보안", "new listing", "listing:", "lists ", "trading pairs", "now support", "will support")
PRIZE_RE = re.compile(r"경품|받아가세요|드립니다|드려요|추첨|에어드|챌린지|랭킹|거래 미션|기념.{0,20}이벤트|trade to share|\bshare \$?\d|prize pool|giveaway|\bto win\b", re.I)
# 거래소가 끝났다고 제목에 적은 것
CLOSED_RE = re.compile(r"이벤트 ?종료|조기 ?종료|종료 및 결과|[\[(]종료[\])]|has (?:ended|concluded)|early termination|ended early", re.I)
# 영어는 낱말 첫머리부터 맞춰 본다 (withdraw의 draw, learn의 earn, april의 apr에 걸리지 않게)
EVENT_RE = re.compile("|".join((r"(?<![a-z])" if w[0].isascii() else "") + re.escape(w) for w in EVENT_WORDS))
NOT_EVENT = re.compile(r"\bapril\b|\bshareholders?\b", re.I)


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
    prize = bool(PRIZE_RE.search(title))
    if any(w in t for w in EXCLUDE_WORDS if not (prize and w in SOFT)):
        return False
    return bool(EVENT_RE.search(NOT_EVENT.sub(" ", t)))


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
    if re.search(r"\b(?:earn|enjoy|get) (?:up to )?\d+(?:\.\d+)?\s?%|\byield boost\b", t) and not re.search(r"cashback|\bfees?\b|\btrad(?:e|ing)\b|deposit cash|off\b", t):
        return "예치·Earn"
    if re.search(r"\btrad(?:e|ing)\b.{0,40}\b(?:share|earn|win|airdrop|get|for|rewards?)\b", t) and not re.search(r"\bfees?\b", t):
        return "거래량 이벤트" if not re.search(r"leaderboard|tournament|competition|championship", t) else "거래대회(순위)"
    for cat, words in CATS:
        if any(w in t for w in words):
            return cat
    return "기타"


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


def base_title(t: str) -> str:
    """회차 번호를 뺀 제목."""
    return re.sub(r"[\W_]+", "", ROUND.sub(" ", t or "").lower())


def next_title(title: str, peers: list) -> str:
    """같은 이벤트의 지난 회차에 붙인 한글 제목에서 회차만 바꾼 제목 ('캔디봄 카니발 25회 …' → '26회 …'). peers: [(영문 제목, 한글 제목)], 없으면 빈 문자열."""
    now = rounds(title)
    for en, ko in peers if len(now) == 1 else []:
        old = rounds(en)
        if len(old) == 1 and base_title(en) == base_title(title):
            out, n = re.subn(rf"(?<!\d){min(old)}(?=\s?(?:회|기|차|탄|호))|(?<=시즌){min(old)}(?!\d)|(?<=시즌 ){min(old)}(?!\d)", str(min(now)), ko)
            if n == 1:
                return out
    return ""


def norm_title(t: str) -> str:
    """같은 제목인지 비교용. 앞부분만 비교하면 뒤에 회차가 적힌 새 이벤트를 놓치므로 전체를 쓴다."""
    return re.sub(r"[\W_]+", "", t.lower())[:300]
