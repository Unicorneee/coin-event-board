"""공지 본문에서 시간(KST)·핵심 조건을 뽑고, 이벤트별 규칙 기반 참여 전략과 추천 판정을 만든다 (AI 미사용).

판정 원칙 (한국 거주 개인 투자자 기준, 의견):
- 자본이 들지 않는 이벤트(퀴즈·출석)는 추천
- 예치형은 공지의 연이율·상한으로 실제 이자를 계산해 제시
- 거래형은 '최소 거래량 과제'만 노리고, 순위 경쟁은 비추천
- 신규 전용·선착순·추첨은 판정에 반영하고 근거를 함께 표시
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import re

KST = dt.timezone(dt.timedelta(hours=9))
VERSION = 19  # 규칙이 바뀌면 올림 → 기존 이벤트 재분석
MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ─────────────── 시간 (시작·종료 시각을 KST로) ───────────────
_T = r"(\d{1,2}):(\d{2})(?::\d{2})?"
_ISO = r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})"
_ENG = r"([A-Z][a-z]{2,8})\.? (\d{1,2}),? (20\d\d)"
_SEP = r"\s*(?:\([^)]{0,6}\))?\s*(?:to|until|–|—|-|~|→|➡️?)\s*"


def _year_of(month: int) -> int:
    """연도가 없는 날짜: 올해로 보되, 6개월 넘게 차이 나면 다음 해·지난해."""
    now = dt.datetime.now(KST)
    return now.year + (1 if month < now.month - 6 else 0) - (1 if month > now.month + 6 else 0)


def _mk(y, m, d, hh="0", mm="0"):
    try:
        return dt.datetime(int(y), int(m), int(d), int(hh), int(mm))
    except ValueError:
        return None


def _tz_of(seg: str, ko: bool = False) -> int:
    """날짜 주변 글자에서 시간대를 읽음. 적혀 있지 않으면 국문 공지(ko)는 한국 시간, 영문 공지는 UTC로 봄."""
    s = seg.upper()
    if "UTC+8" in s or "GMT+8" in s or "UTC+08" in s:
        return 8
    if "KST" in s or "UTC+9" in s or "GMT+9" in s or "한국" in seg:
        return 9
    if "UTC" in s or "GMT" in s:
        return 0
    return 9 if ko or re.search(r"[가-힣]", seg) else 0


def _ko_dates(t: str) -> str:
    """국문 날짜+시각을 숫자 표기로 통일: '2026. 12. 24. (목) 11:00 ~ 12. 27. (일) 23:59', '2026년 12월 24일(목) 오전 11시' → '2026-12-24 11:00 …'"""
    day = r"(\d{1,2})\s?(?:\.|월)\s?(\d{1,2})\s?(?:\.|일)?\s?(?:\(\s?[월화수목금토일]\s?\))?,?\s?"
    h = lambda ap, hh, mm: f"{(int(hh) % 12 + 12) if ap == '오후' else (int(hh) % 12 if ap == '오전' else int(hh)):02d}:{mm or '00'}"
    clock = r"(오전|오후)?\s?(\d{1,2})(?:\s?:\s?(\d{2})(?::\d{2})?|\s?시(?:\s?(\d{1,2})분)?)"
    t = re.sub(r"(20\d\d)\s?(?:\.|년)\s?" + day + clock, lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d} " + h(m[4], m[5], m[6] or (m[7] or '').zfill(2)), t)
    # 종료일에 연도가 없는 경우: 시작일의 연도로 채움 (12월 → 1월이면 다음 해)
    def tail(m):
        y = int(m[1]) + (1 if int(m[4]) < int(m[2]) else 0)
        return f"{m[1]}-{m[2]}-{m[3]} ~ {y}-{int(m[4]):02d}-{int(m[5]):02d} " + h(m[6], m[7], m[8] or (m[9] or '').zfill(2))
    return re.sub(r"(20\d\d)-(\d\d)-(\d\d \d\d:\d\d)\s?(?:\((?:KST|한국 ?시간)\)\s?)?(?:부터|~|–|—|-)\s?~?\s?(?!20\d\d)" + day + clock, tail, t)


ROUND_LABEL = re.compile(r"\b(?:([1-9])(?:st|nd|rd|th)|(?:Phase|Round|Stage|Week|Part)\s?([1-9]))\s+(?:[A-Za-z][\w'&.$-]*\s+){0,6}?Period\s*[:：]\s*", re.I)


def round_times(text: str) -> list:
    """1차·2차로 나뉜 이벤트의 회차별 (번호, 시작, 종료, 시간대). 회차가 이어지지 않으면 빈 목록."""
    t = re.sub(r"\s+", " ", text or "")[:20000]
    out = {}
    for m in ROUND_LABEL.finditer(t):
        n = int(m[1] or m[2])
        nxt = ROUND_LABEL.search(t, m.end())
        r = n not in out and _one_period(t[m.end():min(m.end() + 130, nxt.start() if nxt else len(t))])
        if r:
            out[n] = (n, *r)
    rows, base = [out[n] for n in sorted(out)], _one_period(text)
    ok = len(rows) >= 2 and [r[0] for r in rows] == list(range(1, len(rows) + 1)) \
        and all(a[1] < b[1] and dt.timedelta(0) <= b[1] - a[2] <= dt.timedelta(days=3) for a, b in zip(rows, rows[1:]))
    # 전체 기간이 따로 적혀 있으면(현물 토너먼트의 1·2단계) 그 기간이 맞다. 1차만 읽혀 뒤 회차가 빠지는 경우에만 이어 붙인다
    return rows if ok and base and base[:2] == rows[0][1:3] and rows[-1][2] > base[1] else []


def extract_times(text: str):
    """(시작, 종료) datetime을 KST로 반환. 1차·2차로 이어지는 이벤트는 1차 시작부터 마지막 회차 종료까지."""
    rows = round_times(text)
    return (rows[0][1], rows[-1][2], rows[0][3]) if rows else _one_period(text)


def _one_period(text: str):
    """(시작, 종료) datetime을 KST로 반환. 시각이 없는 날짜만 있으면 None."""
    t = re.sub(r"\s+", " ", text or "")[:20000]
    t = re.sub(r"\s+,", ",", t)
    ko = len(re.findall(r"[가-힣]", t[:4000])) >= 20  # 국문 공지
    t = _ko_dates(t)
    t = re.sub(r"(20\d\d),? at (?=\d{1,2}:\d{2}|\d{1,2}\s?[AaPp][Mm])", r"\1 ", t)  # "December 15, 2026, at 18:00"
    t = re.sub(r"\b[A-Z](?=(?:January|February|March|April|May|June|July|August|September|October|November|December)\b)", "", t)  # 'NDecember' 같은 오타

    def _h24(m):  # 10AM / 11 PM / 8:30 p.m. → 24시간 표기
        h, mi, ap = int(m.group(1)), m.group(2) or "00", m.group(3).lower()
        h = (h % 12) + (12 if ap == "p" else 0)
        return f"{h:02d}:{mi}"
    t = re.sub(r"\b(\d{1,2})(?::\s?(\d{2}))?\s?([AaPp])\.?[Mm]\.?(?![a-z])", _h24, t)
    # "00:00 UTC on Nov 27, 2026" → "Nov 27, 2026 00:00 UTC"
    t = re.sub(r"(\d{1,2}:\d{2}) (UTC(?:[+-]\d{1,2})?|KST) on ([A-Z][a-z]{2,8}\.? \d{1,2}),? (20\d\d)", r"\3, \4 \1 \2", t)
    t = re.sub(r"(\d{1,2}:\d{2}) on ([A-Z][a-z]{2,8}\.? \d{1,2}),? (20\d\d)", r"\2, \3 \1", t)  # "19:00 on December 15, 2026"

    def _dmy(m):  # "17 Dec (16:00 UTC)" — 연도 없음 → 올해(6개월 넘게 앞선 달이면 다음 해)
        mo = MON.get(m.group(2)[:3].lower())
        if not mo:
            return m.group(0)
        return f"{m.group(2)} {m.group(1)}, {_year_of(mo)} {m.group(3)} {m.group(4)}"
    t = re.sub(r"\b(\d{1,2}) ([A-Z][a-z]{2,8})\.? \((\d{1,2}:\d{2}) (UTC(?:[+-]\d{1,2})?|KST)\)", _dmy, t)
    # 연도 없는 표기: "Dec 23, 08:00" · "08:00 Dec 23" · "08:00, Dec 23" → 연도를 채움
    noy = lambda mon, d, hm, m: f"{mon} {d}, {_year_of(MON[mon[:3].lower()])} {hm}" if mon[:3].lower() in MON else m.group(0)
    t = re.sub(r"\b([A-Z][a-z]{2,8})\.? (\d{1,2}),? (?:at )?(\d{1,2}:\d{2})(?![\d:])", lambda m: noy(m[1], m[2], m[3], m), t)
    t = re.sub(r"(\d{1,2}:\d{2})(?: \(?UTC\)?)?,? (?:on )?([A-Z][a-z]{2,8})\.? (\d{1,2})(?!\d|,? 20\d\d|:)", lambda m: noy(m[2], m[3], m[1], m), t)
    pats = [
        _ISO + r"(?:\s?\([^)]{1,3}\))?,?\s+" + _T + r"[^~–—]{0,20}?" + _SEP + r"(?:" + _ISO + r"(?:\s?\([^)]{1,3}\))?,?\s+)?" + _T,
        _ENG + r",? " + _T + r"[^~–—]{0,20}?" + _SEP + r"(?:" + _ENG + r",? )?" + _T,
        r"(\d{1,2}) ([A-Z][a-z]{2,8}) (20\d\d),? " + _T + _SEP + r"(?:(\d{1,2}) ([A-Z][a-z]{2,8}) (20\d\d),? )?" + _T,
    ]
    m1 = re.search(r"(?:streaming on|live on|airs on|stream time|ama time)[:\s]+" + _ENG + r",? " + _T, t, re.I)
    if m1:
        g = m1.groups()
        mo = MON.get(g[0][:3].lower())
        d0 = _mk(g[2], mo, g[1], g[3], g[4]) if mo else None
        if d0:
            off = dt.timedelta(hours=9 - _tz_of(t[m1.start(): m1.end() + 15], ko))
            return d0 + off, d0 + off + dt.timedelta(hours=1), _tz_of(t[m1.start(): m1.end() + 15], ko)
    for i, p in enumerate(pats):
        m = re.search(p, t)
        if not m:
            continue
        g = m.groups()
        tz = _tz_of(t[m.start(): m.end() + 25], ko)
        if i == 0:
            s = _mk(g[0], g[1], g[2], g[3], g[4])
            e = _mk(g[5] or g[0], g[6] or g[1], g[7] or g[2], g[8], g[9])
        elif i == 2:
            mo1, mo2 = MON.get(g[1][:3].lower()), MON.get((g[6] or g[1])[:3].lower())
            if not mo1 or not mo2:
                continue
            s = _mk(g[2], mo1, g[0], g[3], g[4])
            e = _mk(g[7] or g[2], mo2, g[5] or g[0], g[8], g[9])
        else:
            mo1 = MON.get(g[0][:3].lower())
            mo2 = MON.get((g[5] or g[0])[:3].lower()) if (g[5] or g[0]) else None
            if not mo1 or not mo2:
                continue
            s = _mk(g[2], mo1, g[1], g[3], g[4])
            e = _mk(g[7] or g[2], mo2, g[6] or g[1], g[8], g[9])
        if s and e and e < s and s.month >= 10 and e.month <= 3 and e.year == s.year:
            e = e.replace(year=e.year + 1)  # 연말 공지의 흔한 오타: "Dec 23, 2026 to Jan 6, 2026"
        if s and e and e > s:
            off = dt.timedelta(hours=9 - tz)
            return s + off, e + off, tz
    return None


def end_time(text: str, end: str, tz=None):
    """날짜만 확인된 종료일에 시각이 따로 적혀 있으면 (한국 시간, 원문 시간대). 없으면 None.

    예: '2026년 12월 31일 23:59:59(KST)까지', '2026. 12. 31. (목) 23:59까지', 'Enrollment ends: 2027-01-18 00:00 (UTC)'
    """
    t = re.sub(r"\s+", " ", text or "")[:20000]
    ko = r"(20\d\d)[-./년]\s?(\d{1,2})[-./월]\s?(\d{1,2})[.일]?,?\s?(?:\([월화수목금토일]\))?\s?" + _T
    for i, p in enumerate((ko, _ENG + r",? (?:at )?" + _T)):
        for m in re.finditer(p, t):
            g = m.groups()
            x = _mk(g[2], MON.get(g[0][:3].lower(), 0), g[1], g[3], g[4]) if i else _mk(*g[:5])
            if not x or x.date().isoformat() != end:
                continue
            before, after = t[max(0, m.start() - 60): m.start()], t[m.end(): m.end() + 16]
            if not (re.search(r"(?:\bends?\b|\buntil\b|\bending\b|\bclos(?:e|es|ing)\b|\bdeadline\b|종료|마감|~|–|—)[^.]{0,45}$", before, re.I)
                    or re.match(r"\s?(?:\([^)]{2,8}\))?\s?까지", after)):
                continue
            z = tz if tz is not None and not re.search(r"UTC|KST", t[m.start(): m.end() + 12]) else _tz_of(t[m.start(): m.end() + 25])
            return x + dt.timedelta(hours=9 - z), z
    return None


def kst_period(text: str) -> str:
    r = extract_times(text)
    if not r:
        return ""
    s, e, tz = r
    src = {0: "UTC", 8: "UTC+8", 9: "KST"}[tz]
    rows = round_times(text)
    note = " · " + ", ".join(f"{n}차 {x:%m-%d %H:%M}~{y:%m-%d %H:%M}" for n, x, y, _ in rows) if rows else ""
    note += "" if tz == 9 else f" · 공지 {src} 기준을 한국 시간으로 환산"
    m = re.search(_ENG + r"[^~]{0,30}?" + _SEP + _ENG, re.sub(r"\s+", " ", text or ""))
    if m and m.group(3) == m.group(6) and MON.get(m.group(1)[:3].lower(), 0) >= 10 and 0 < MON.get(m.group(4)[:3].lower(), 0) <= 3:
        note += " · 원문의 종료 연도는 오타로 보고 다음 해로 계산"
    return f"{s:%Y-%m-%d %H:%M} ~ {e:%Y-%m-%d %H:%M} (KST){note}"


# ─────────────── 조건 추출 ───────────────
def _num(s: str) -> float:
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return 0.0


def _fmt(x: float) -> str:
    r = f"{x:,.0f}" if x >= 100 else (f"{x:,.2f}" if x >= 1 else f"{x:.4f}")
    return re.sub(r"(\.\d*?)0+$", r"\1", r).rstrip(".") if "." in r else r


def clean_body(text: str, title: str = "") -> str:
    """본문 앞 메뉴·뒤 관련 공지 목록·심의필 문구를 잘라 오판(보상·순위·기간)을 막는다."""
    t = html.unescape(html.unescape(text or "")).replace("\xa0", " ")  # '&nbsp;'가 글자로 남아 날짜를 못 읽던 문제
    if title and len(title) >= 12:  # 본문 시작 = 제목 바로 뒤에 게시일이 붙은 곳 (메뉴·탭의 제목 반복은 건너뜀)
        key = re.escape(re.sub(r"\s+", " ", title)[:30])
        flat = re.sub(r"\s+", " ", t)
        starts = [m.start() for m in re.finditer(key, flat) if re.match(r".{0,60}?20\d\d[-./]\d{1,2}[-./]\d{1,2}", flat[m.end():m.end() + 90])]
        if starts:
            t = flat[starts[0]:]
    for cut in ("목록 공유하기", "목록으로", "Related Articles", "Related articles", "Related announcements", "Latest Activities",
                "Was this helpful", "Was this article helpful", "Share this article", "About Bitget", "이전글", "다음글"):
        i = t.find(cut)
        if i > 200:
            t = t[:i]  # 앞에서 자른 뒤에도 다음 컷을 계속 적용 → 결과적으로 가장 이른 지점
    t = re.sub(r"(20\d\d-\d\d-\d\d \d\d:\d\d) \d+ \d+ Share\b", r"\1", t)  # 비트겟 댓글·조회수
    return re.sub(r"(준법감시인 )?심사필[^)\n]{0,40}\([^)]*\)", "", t)


STABLE = r"USDT|USDC|FDUSD|USD1|USDe|USDS|USDG|USDGO|RLUSD|GUSD|\bU\b"


def _segments(t: str) -> list:
    """문장·과제 단위로 나눔. 과제마다 대상(친구·복귀·신규)과 조건이 달라서 한꺼번에 읽으면 남의 조건을 내 조건으로 오해한다."""
    t = re.sub(r"\b(min|max|approx|vs|e\.g|i\.e|No)\.\s", r"\1 ", t)
    return [x.strip() for x in re.split(r"(?<=[.;!?])\s+|\s(?=(?:Event|Task|Reward|Activity|Campaign|Promotion|Reward pool)\s?\d\b)", t) if x.strip()]


RANK = re.compile(r"leaderboard|\brank(?:s|ed|ing|ings)?\b|\btop \d+|순위|랭킹", re.I)
FRIEND = re.compile(r"\b(?:referr\w+|referees?|friends?|invit\w+)\b|추천인|친구", re.I)
BACK = re.compile(r"returning (?:users?|traders?)(?: only)?|복귀 (?:고객|회원)", re.I)
NEWBIE = re.compile(r"\bnew (?:\w+ ){0,2}(?:users?|traders?)\b|first[- ]time|never (?:traded|used)|신규", re.I)
DORMANT_TITLE = r"welcome back|comeback|returning|return for|restart|다시 오신|휴면"


def _volumes(t: str) -> list:
    n, u = r"\$?([\d,]+(?:\.\d+)?)", r"\s?(USDT|USDC|USDx|USD)\b"
    found = []
    m = re.search(n + r", (?:[\d,]+,? )?(?:and|or) [\d,]+\s?(USDT|USDC|USD) in (?:\w+ ){0,3}volume", t, re.I)  # "300, 2,000, and 5,000 USDT in … volume"
    if m and _num(m.group(1)) >= 10:
        found.append((_num(m.group(1)), m.group(2).upper()))
    for pat in (r"(?:minimum|min\.?|at least)\s(?:cumulative |total |eligible |net |daily |single )*(?:trading |trade |spot |futures |purchase )*(?:volume|amount)?(?: of| requirement)?[:\s]*" + n + "(?:" + u + ")?",
                r"(?:trades?|trading volume of|volume of|volume|each|every)\s(?:at least\s)?" + n + u,
                n + u + r" (?:in |of )?(?:\w+ ){0,3}?volume\b",
                r"(?:trade|every|each) " + n + r"() (?:in |of )?(?:\w+ ){0,2}?volume\b"):
        for m in re.finditer(pat, t, re.I):
            v, unit = _num(m.group(1)), (m.group(2) or "USDT")
            before, after = t[max(0, m.start() - 45):m.start()].lower(), t[m.end():m.end() + 30].lower()
            if v < 10 or (not m.group(2) and "$" not in m.group(0) and not re.search(r"volume", m.group(0), re.I)):
                continue
            if re.search(r"(?:deposit|hold(?:ing)?s?|subscri\w+|stake|premium|balance|invest\w*|순입금|purchase|(?:card|point|ticket)s? per)\W*(?:\w+\W+){0,3}$", before) or \
                    re.match(r"\W*(?:in |of )?(?:holdings?|net deposit|deposit|worth of rewards|position|voucher|prize|pool|bonus|stable)", after):
                continue
            found.append((v, unit.upper().replace("USDX", "USDx")))
    return found


def min_volume(t: str, title: str = ""):
    """내가 할 '가장 작은 거래 과제'의 금액. 친구·복귀 이용자·순위 경쟁에만 걸린 조건, 입금·보유 금액, 보상 금액은 제외."""
    # "first trade 50 USDT, cumulative 2,000 USDT" → 둘 다 채워야 하므로 누적 금액이 실제 조건
    t = re.sub(r"first (?:\w+ ){0,3}?(?:trade|swap) (?:of |at least )*\$?[\d,]+(?:\.\d+)?\s?(?:USDT|USDC|USD)?,? (?:and )?(?:a )?cumulative (?:volume |total )?(?:of )?(?:at least )?\$?([\d,]+)\s?(?:USDT|USDC|USD)?",
               r"cumulative volume of \1 USDT", t, flags=re.I)
    own, newbie = [], []
    for seg in _segments(t):
        if FRIEND.search(seg) or RANK.search(seg) or (BACK.search(seg) and not re.search(DORMANT_TITLE, title, re.I)):
            continue
        only_new = NEWBIE.search(seg) and not re.search(r"new and existing|existing and new|all users|open to new", seg, re.I)
        (newbie if only_new else own).extend(_volumes(seg))
    return min(own) if own else (min(newbie) if newbie else None)


def min_volume_krw(t: str):
    won = [_num(a) * {"천": 1e3, "만": 1e4, "억": 1e8}.get(b, 1) for seg in _segments(t) if not RANK.search(seg)
           for a, b in re.findall(r"([\d,]+(?:\.\d+)?)\s?(천|만|억)?\s?원 이상 (?:거래|매수)", seg)]
    return (min(won), "KRW") if won else None


def buy_min(t: str) -> float:
    """카드·환전·P2P로 '코인 사기'가 과제인 경우의 최소 금액(달러)."""
    v = [_num(x) for p in (r"(?:buy|purchase)(?: at least)? \$?([\d,]+)(?:\s?USDT?)? (?:worth )?of crypto",
                           r"(?:crypto purchase|fiat deposit|fiat conversion|buy crypto|p2p (?:buy|purchase|deposit))s? of (?:at least )?\$?([\d,]+)")
         for seg in _segments(t) if not RANK.search(seg) for x in re.findall(p, seg, re.I)]
    v = [x for x in v if x >= 5]
    return min(v) if v else 0


# 한국 이용자를 명시적으로 제외한 공지 (북한 '…People's Republic of Korea'는 제외)
_KR = r"(?:South Korea|Korea \(South\)|Korea, Republic of|(?<!People’s )(?<!People's )(?<!Peoples )Republic of Korea)"
KOREA_OUT = re.compile(r"(?:ineligible|not eligible|exclud\w+|restricted|prohibited|not available|unavailable|cannot (?:join|participate)|not open|unable to)[^.]{0,900}?" + _KR
                       + r"|" + _KR + r"[^.]{0,200}?(?:ineligible|not eligible|excluded|restricted|cannot (?:join|participate)|not available)"
                       r"|한국 (?:거주자|이용자|사용자)[^.]{0,30}(?:제외|불가|참여할 수 없)", re.I)


# ─────────────── 보상 문구 (한국어로 통일) ───────────────
_NOT_COIN = r"(?!(?:UTC|KST|VIP|API|APR|APY|AM|PM|ETF|CFD|AI|KYC|FAQ|TV|NEW|TO|ON|IN|OF|OR|AND|PRO|II|III)\b)"
_AMT = (r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:K|M|Million)\b)?(?: (?:worth of|in) " + _NOT_COIN + r"(?-i:[A-Z][A-Za-z0-9]{1,9})\b)?"
        r"|\d[\d,]*(?:\.\d+)?\s?(?:K |M |Million |만 ?|억 ?)?(?:USDx\b|" + _NOT_COIN + r"(?-i:[A-Z][A-Z0-9]{0,9})\b|만원|억원|원|포인트))")


def _amt(x: str) -> str:
    x = re.sub(r"\s+", " ", x.strip())
    m = re.match(r"\$\s?([\d,.]+)(\s?(?:K|M|Million))?(?: (?:worth of|in) (\w+))?$", x)
    if m:
        k = {"k": 1e3, "m": 1e6, "million": 1e6}.get((m[2] or "").strip().lower(), 1)
        return f"${_num(m[1]) * k:,.10g}".replace(".0", "") + (f" 상당 {m[3]}" if m[3] else "")
    m = re.match(r"([\d,.]+)\s?(K|M|Million) (\w+)$", x)
    if m:
        return f"{_num(m[1]) * {'k': 1e3, 'm': 1e6, 'million': 1e6}[m[2].lower()]:,.0f} {m[3]}"
    m = re.match(r"([\d,.]+)\s?([A-Za-z]\w*)$", x)
    return f"{m[1]} {m[2]}" if m and m[2] != "P" else x


def reward_of(title: str, text: str = "") -> str:
    """제목 → 본문 순으로 보상을 읽어 '총 …', '1인 최대 …', '최대 연 …%' 형태로 통일. 못 읽으면 빈 문자열."""
    tt = re.sub(r"\s+", " ", re.sub(r"\S*\.\.\.$|…$", "", title or "")).strip()
    body = re.sub(r"\s+", " ", text or "")[:6000]
    out = []
    m = re.search(r"(\d+(?:\.\d+)?)\s?% (?:APR|APY)|(?:APRs?|APYs?|yield|이율)[^\d%]{0,24}(\d+(?:\.\d+)?)\s?%|연\s?(\d+(?:\.\d+)?)\s?%", tt, re.I)
    if m:
        out.append(f"최대 연 {float(next(g for g in m.groups() if g)):g}%")
    m = re.search(r"(extra |추가 )?(\d+(?:\.\d+)?)\s?%\s?(?:\w+ )?(?:cashback|캐시백)", tt, re.I)
    if m:
        out.append(f"{'추가 ' if m[1] else ''}{float(m[2]):g}% 캐시백")
    m = re.search(r"(\d+)\s?% (?:less in fees|off (?:on )?(?:trading )?fees|fee (?:discount|reduction))", tt, re.I)
    if m:
        out.append(f"수수료 {m[1]}% 할인")
    ko = bool(re.search(r"[가-힣]", tt))
    share = re.search(r"(?:share(?: of| in| a| the| up to)*|pool of|worth|win from a|총)\s(" + _AMT + r")", tt, 0 if ko else re.I)
    each = re.search(r"(?:up to|max\.?|maximum of|최대)\s(?:an extra )?(" + _AMT + r")", tt, re.I)
    if share and each and share.start(1) == each.start(1) and re.match(r"\s(?:per|each)\b", tt[each.end():], re.I):
        share = None
    pool = share or re.search(r"(" + _AMT + r")\s(?:prize pool|reward pool|rewards?\b|to share|up for grabs|airdrop|in (?:\w+ )?(?:rewards|prizes)|경품)", tt, re.I) or \
        re.search(r"get (?!up to)(" + _AMT + r") (?:airdrop|to share)", tt, re.I)
    if pool and not share and each and pool.start(1) == each.start(1):
        pool = None  # 'Unlock Up to 100 USDT in Rewards' = 총액이 아니라 최대 보상
    if pool:
        more = re.match(r"\s?(?:&|\+|및|and)\s?(" + _AMT + r")", tt[pool.end(1):])
        out.append("총 " + _amt(pool[1]) + (" + " + _amt(more[1]) if more else ""))
    if each and not (pool and pool.start(1) == each.start(1)):
        per = re.match(r"\s(?:per|each)\b", tt[each.end():], re.I)
        out.append(("1인 " if per else "") + "최대 " + _amt(each[1]))
    if not out:
        m = re.search(r"(?:up to|as high as)\s(\d+(?:\.\d+)?)\s?% (?:APR|APY)", body, re.I)
        if m:
            out.append(f"최대 연 {float(m[1]):g}%")
        m = re.search(r"\bshare (?:of |a |the |a total of )?(" + _AMT + r")", body, re.I) or re.search(r"(?:shared|total|combined) (" + _AMT + r") pool", body, re.I)
        pools = re.findall(r"(?:total |prize |reward |rewards |campaign |airdrop )+pool(?: of|:| up to| is)?\s(" + _AMT + r")", body, re.I) + re.findall(r"(" + _AMT + r")\s(?:prize|reward) pool", body, re.I)
        if m or (len(set(pools)) == 1 and (len(pools) < 3 or re.search(r"from (?:a|the) " + re.escape(pools[0]), body))):  # 과제별 풀이 여러 개면 총액으로 쓰지 않음
            out.append("총 " + _amt(m[1] if m else pools[0]))
        for m in re.finditer(r"(?:up to|max(?:imum)?(?: of)?(?: up to)?|capped at|1인당? 최대)\s?(" + _AMT + r")(?: [a-z-]+){0,5}? ?(?:per (?:user|person|participant|trader)|까지)", body, re.I):
            if not re.search(r"APR|subscri|deposit|stak|fixed[- ]term|hold", body[max(0, m.start() - 70):m.start()], re.I) and not re.match(r" (?:is|are) counted", body[m.end():]):
                out.append("1인 최대 " + _amt(m[1]))
                break
    if not out:
        m = re.search(r"\bup to (" + _AMT + r") in ", body, re.I)
        if m:
            out.append("최대 " + _amt(m[1]))
    if not out:  # 제목의 단순 금액: '10 USDT for Your First Comment', 'Earn $100 Daily'
        m = re.search(r"(?:earn|win|get|claim|unlock)\s(" + _AMT + r")( daily)?|(" + _AMT + r") (?:for|on) your first", tt, re.I)
        if m:
            out.append(("하루 " if m[2] else "") + _amt(m[1] or m[3]))
    return " · ".join(dict.fromkeys(out))


def signals(text: str, title: str = "") -> dict:
    t = re.sub(r"\s+", " ", re.sub(r"(\*\*|~~|__)", "", f"{title} {clean_body(text, title)}"))[:25000]
    t = re.sub(r"(?<=[.;:])[^.;:]{0,120}\b(?:does not (?:say|state|define|mention|explain)|not stated|no new-user)\b[^.;]{0,120}[.;]", " ", t)
    low = t.lower()
    s = {}
    s["korea_out"] = bool(KOREA_OUT.search(re.sub(r"\s+", " ", f"{title} {text}")))
    s["new_only"] = bool(re.search(
        r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) new users|new users? only|only new users|new users who (?:have )?(?:registered|signed up|sign up)|never (?:traded|deposited|subscribed|staked)|"
        r"first[- ]time (?:users|traders)|have not (?:traded|deposited|subscribed)|신규 (?:가입자|회원|고객|유저|사용자)(?:만| 대상| 전용)|"
        r"생애 최초|거래 이력이 없는", low))
    if s["new_only"] and re.search(r"\(all users\)|all users can|open to all|모든 (?:회원|고객|사용자)|전체 (?:회원|고객)", low):
        s["new_only"], s["new_bonus"] = False, True  # 신규 전용 풀이 일부만 있는 경우
    if s["new_only"]:  # '이벤트 1만 신규 전용'처럼 일부 과제에만 걸린 경우는 신규 추가 혜택으로
        m0 = re.search(r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) (?:new |first-time )?users|never traded|new users? only|신규 (?:가입자|회원|고객|유저|사용자)", low)
        if m0 and re.search(r"(?:event|task|pool|reward) ?[1-9]|이벤트 ?[1-9]", low[max(0, m0.start() - 50):m0.start()]) and re.search(r"(?:event|task|이벤트) ?[2-9]", low):
            s["new_only"], s["new_bonus"] = False, True
    if s["new_only"] and not re.search(r"new user|newcomer|welcome|first|신규|웰컴|환영", (title or "").lower()):
        # 공지 요약에 '참여 대상' 줄이 따로 있고 거기에 신규 조건이 없으면, 본문의 신규 전용은 일부 상품에만 해당
        m = re.search(r"\b(?:who|eligibility):\s?(.{20,400}?)(?:\s[A-Z][a-z]+(?: \d)?(?: \w+)?:|$)", t)
        m = m or re.search(r"\b(?:Who|Eligibility):\s?(.{20,400}?)(?:\s[A-Z][a-z]+(?: \d)?(?: \w+)?:|$)", t)
        if m and not re.search(r"new|first|never|not (?:previously )?(?:traded|used)|registered", m.group(1).lower()):
            s["new_only"], s["new_bonus"] = False, True
    if s["new_only"] and re.search(r"only new users?[^.]{0,140}(?:claim|join|get|eligible for) (?:event|task|reward) ?[1-9]", low):
        s["new_only"], s["new_bonus"] = False, True
    if s["new_only"]:
        m = re.search(r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) new users|new users? only|신규 (?:가입자|회원|고객)?\s?(?:만|대상|전용)|생애 최초|이용 이력이 없는", low)
        if m and re.search(r"추가|bonus|extra|additional|보너스", low[max(0, m.start() - 80): m.end() + 80]) \
                and not re.search(r"신규|new user|welcome|웰컴|환영", (title or "").lower()):
            s["new_only"], s["new_bonus"] = False, True
    s["lock"] = bool(re.search(r"locked (?:product|staking|savings|earn)|lock(?:-up)? period|lock-?up: ?\d|fixed[- ]term|early redemption|락업|중도 해지 불가", low))
    s["first_come"] = bool(re.search(r"first[- ]come|선착순", low))
    s["lottery"] = bool(re.search(r"lucky draw|raffle|random(?:ly)? (?:selected|draw)|추첨|랜덤박스|mystery box", low))
    # 본문 각주의 '리더보드·순위' 언급 오판 방지: 2회 이상 나올 때만 순위형으로 봄
    s["leaderboard"] = len(re.findall(r"leaderboard|top \d[\d,]* (?:users|traders|participants)|ranked by|ranking|순위|랭킹|top \d+ 트레이딩", low)) >= 2
    s["dormant_only"] = bool(re.search(r"(?:최근|지난) \d+\s?(?:년|개월)간? 거래 ?이력(?:이)? 없는|휴면 (?:고객|회원)|다시 오신|comeback users?|returning users?|welcome back|last \w+ trade was more than \d+ days|haven't traded (?:in|for)|(?:no|made no) [\w ]{0,20}(?:trades?|trading) (?:for|in)(?: the past)? \d+ (?:consecutive )?days", low))
    s["pro_rata"] = bool(re.search(r"(?:trade|trading|stake|deposit) to share|pro[- ]rata|proportional(?:ly)?|based on (?:your )?(?:share of |proportion of )?(?:the )?(?:total )?(?:eligible )?(?:trading )?volume|비례 (?:배분|지급)", low))
    s["cashback"] = bool(re.search(r"cashback|캐시백", (title or "").lower()))
    s["auto_entry"] = bool(re.search(r"신청(?:이|을)? 없어도|자동으로 참여|자동 참여|no registration (?:is )?required|automatically (?:enrolled|entered|participate)", low))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s?(천|만|억)?\s?원 이상 순입금", t)
    if m:
        s["min_deposit"] = _num(m.group(1)) * {"천": 1e3, "만": 1e4, "억": 1e8}.get(m.group(2) or "", 1)
        m2 = re.search(r"(?:순입금액|인정 금액)의 ([\d.]+)\s?%", t)
        if m2:
            s["deposit_pct"] = float(m2.group(1))
    s["quiz"] = bool(re.search(r"\bquiz\b|word of the day|learn (?:&|and) earn|퀴즈", low))
    s["kyc"] = bool(re.search(r"identity verification|kyc|verified users|고객확인|본인인증", low))
    s["zero_fee"] = bool(re.search(r"(?<!non-)(?:zero|0)[- ](?:trading |spot )?fees?\b|fee[- ]free|수수료 (?:무료|0)", (title or "").lower())
                         or re.search(r"enjoy (?:zero|0) (?:\w+ ){0,3}fees?", low))
    vol = min_volume_krw(t) or min_volume(t, title)
    if vol:
        s["min_volume"] = vol
    if buy_min(t):
        s["buy"] = buy_min(t)
    # '이벤트 3은 복귀 이용자만'처럼 일부 과제에만 걸린 조건은 전체 조건으로 보지 않음
    if s["dormant_only"] and not re.search(DORMANT_TITLE, (title or "").lower()):
        m = re.search(r"comeback users?|returning users?|welcome back|last \w+ trade was more than|휴면|거래 ?이력(?:이)? 없는", low)
        if m and re.search(r"(?:event|task|pool|reward|이벤트) ?[1-9]", low[max(0, m.start() - 45):m.start()]) and re.search(r"(?:event|task|reward|이벤트) ?[2-9]", low):
            s["dormant_only"], s["dormant_bonus"] = False, True
    # 거래소 신규가 아니라 '그 상품을 처음 쓰는 사람' (기존 회원도 대상이 될 수 있음)
    s["first_product"] = bool(re.search(r"never (?:traded|used|staked|subscribed)|have not (?:previously )?(?:traded|used)|first[- ]time (?:users|traders|lead)", low))
    # 큰손 전용: 예치·전환 최소 금액이 큰 경우
    big = [_num(x) for x in re.findall(r"minimum (?:conversion|subscription|investment|deposit) (?:size|amount)[:\s]*\$?([\d,]+)\s?(?:USDT|USDC|USD)", t, re.I)]
    big += [_num(x) for x in re.findall(r"net deposits?\)?[^.]{0,40}?USDT ([\d,]+)", t, re.I)]
    big += [_num(x) for x in re.findall(r"net deposit.{0,300}?≥ ?([\d,]+) USDT", t, re.I)]
    if big and min(big) >= 10_000:
        s["whale"] = min(big)
    s["selected"] = bool(re.search(r"only selected (?:eligible )?users|open only to specific user groups|invited users only|초대받은 (?:고객|회원)만", low))
    m = re.search(r"min(?:imum)?\.? (?:daily )?(?:qualifying )?hold(?:ing)? (?:value|amount)[:\s]*(?:USD|USDT)?\s?([\d,]+)", t, re.I)
    if m:
        s["min_hold"] = _num(m.group(1))
    m = re.search(r"(?:maximum|max\.?) (?:reward|rewards|airdrop)(?: per user| per participant)?( per (?:UTC )?day)?[:\s]*([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})", t, re.I)
    if m:
        s["cap_reward"] = (_num(m.group(2)), m.group(3) + (" /일" if m.group(1) else ""))
        m = None
    m = m or \
        re.search(r"(?:up to|capped at|maximum of)\s([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8}) per (?:user|participant|person)", t) or \
        re.search(r"1인(?:당)? 최대\s?([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8}|원)", t)
    if m and "cap_reward" not in s:
        s["cap_reward"] = (_num(m.group(1)), m.group(2))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s?%\s?(?:APR|APY|연)", t) or re.search(r"연(?:이율)?\s?([\d.]+)\s?%", t) or \
        re.search(r"(?:APRs?|APYs?):? (?:up to |as high as |of )?([\d.]+)\s?%", t)
    if m and not re.search(r"example|assum|illustrat|suppose|예시|가정", t[max(0, m.start() - 220):m.start()], re.I):  # 계산 예시에 쓴 이율은 실제 이율이 아님
        s["apr"] = _num(m.group(1))
    m = re.search(r"Tier \d+\s?[-–]\s?([\d,]+)\s?([A-Z]{2,8})", t) or \
        re.search(r"(?:up to|maximum|cap(?:ped)? (?:at|of))\s([\d,]+)\s?([A-Z]{2,8})\s(?:subscription|deposit|staking|per user)", t, re.I) or \
        re.search(r"1인 최대\s?([\d,]+)\s?([A-Z]{2,8}) (?:예치|스테이킹)", t)
    if m:
        s["apr_cap"] = (_num(m.group(1)), m.group(2))
    m = re.search(r"(?:total |prize )?(?:reward )?pool of ([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})|share (?:a total of |up to )?([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})", t, re.I)
    if m:
        s["pool"] = (_num(m.group(1) or m.group(3)), (m.group(2) or m.group(4)))
    return s


# ─────────────── 전략·판정 ───────────────
def reg_deadline(text: str):
    """참여 신청 마감일 (이벤트 종료일과 다를 때가 많음). 없으면 None."""
    m = re.search(r"(?:신청|등록|응모|registration)\s?(?:기간|마감|deadline|period)?\s?[:：]?[^~\n]{0,40}~\s?(20\d\d)-(\d\d)-(\d\d)", re.sub(r"\s+", " ", clean_body(text)), re.I)
    try:
        return dt.date(*map(int, m.groups())) if m else None
    except ValueError:
        return None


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


# ─────────────── 정리용 원문 발췌와 지문 ───────────────
def _note_parts(title: str, text: str, n: int = 3000) -> tuple[str, str]:
    """(상투적인 약관을 뺀 본문 전체, 뒤쪽에 있는 대상 제한 문장)"""
    t = re.sub(r"\s+", " ", clean_body(text, title)).strip()
    t = re.sub(r"(?:Disclaimer: )?This is a general announcement.{0,260}?Terms and conditions apply\.|Fellow Binancians,|Disclaimer: This is not available for users in the EEA\.", " ", t)
    i = t.find("Listing Billboard")  # 바이빗 상단 메뉴
    if 0 <= i < 1500:
        t = t[i + len("Listing Billboard"):]
    m = re.search(r"Terms (?:&|and) Conditions:? These terms|For More Information:|Risk Warning and Disclaimer", t)
    if m and m.start() > 500:
        t, tail = t[:m.start()], t[m.start():]
    else:
        tail = t[n:]
    t = re.sub(r"\s+", " ", t).strip()
    tail = (t[n:] + " " + tail) if len(t) > n else tail
    keep = [x.strip()[:260] for x in re.split(r"(?<=[.!?])\s+", tail) if re.search(r"South Korea|Korea \(South|한국 거주|only (?:for |open to )?new users|new users who|selected users|not eligible|신규 (?:회원|고객)", x)][:3]
    return t, (" …(뒤쪽 조건) " + " / ".join(keep) if keep else "")


def note_text(title: str, text: str, n: int = 3000) -> str:
    """정리용 원문 발췌: 상투적인 약관은 빼고, 뒤쪽에 있는 대상 제한 문장은 끝에 덧붙인다."""
    t, keep = _note_parts(title, text, n)
    return t[:n] + keep


def _bare(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def _md5(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()[:10]


def note_key(title: str, text: str) -> str:
    """원문 지문. 글자·숫자만 보므로 띄어쓰기나 문장부호가 달라져도 같다."""
    t = note_text(title, text) if text else ""
    return _md5(_bare(t)) if len(t) >= 60 else ""


def same_source(title: str, text: str, key: str, n: int = 3000, span: int = 90) -> bool:
    """이전 지문과 사실상 같은 원문인지. 긴 공지는 3,000자에서 자르는데, 띄어쓰기만 바뀌어도 자르는 곳이 몇 글자 밀려
    지문이 달라진다(2026-12-24 비트겟 6건·OKX 1건). 자르는 곳을 조금씩 옮겨 보아 하나라도 맞으면 같은 원문이다."""
    if not key or not text:
        return False
    t, keep = _note_parts(title, text, n)
    full, cut, end = _bare(t), len(_bare(t[:n])), _bare(keep)
    if len(t) <= n:  # 잘리지 않은 짧은 공지는 그대로 비교 — 끝에 한 문장이 더해진 것도 바뀐 것으로 본다
        span = 0
    return any(_md5(full[:cut + s] + end) == key for s in range(-span, span + 1) if 0 < cut + s <= len(full))


def strip_links(t: str) -> str:
    """발췌에서 페이지 주소를 뺀다 — 정리 작업이 주소를 열면 승인 창이 뜨므로, 아예 열 주소가 없게 한다."""
    return re.sub(r"\s*(?:https?://|www\.|(?:gate|bybit|bitget|okx|binance)\.com/|t\.me/)[^\s)\]]*", "", t)
