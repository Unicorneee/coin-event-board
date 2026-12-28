"""공지 글에서 날짜·시각을 읽어 한국 시간으로 바꾼다(회차·종료 시각·기간 문구)."""
from __future__ import annotations

import datetime as dt
import re

KST = dt.timezone(dt.timedelta(hours=9))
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


def _skip_signup(t: str) -> str:
    """'신청 기간'이 '이벤트 기간'보다 먼저 적힌 국문 공지: 두 마감일이 다르면 신청 기간을 건너뛰고 이벤트 기간부터 읽는다(신청 마감은 reg_end로 따로 표시)."""
    a, b = re.search(r"신청 ?기간\s?[:：]?\s?(?=20\d\d)", t), re.search(r"(?:이벤트|행사|진행) ?기간\s?[:：]?\s?(?=20\d\d)", t)
    if not a or not b or b.start() < a.start():
        return t
    end = lambda x: (m := re.search(r"[~–—]\s*(?:20\d\d\s?[-./년]\s?)?(\d{1,2})\s?[-./월]\s?(\d{1,2})", t[x.end(): x.end() + 90])) and (int(m[1]), int(m[2]))
    return t[b.start():] if end(a) != end(b) else t


def _one_period(text: str):
    """(시작, 종료) datetime을 KST로 반환. 시각이 없는 날짜만 있으면 None."""
    t = _skip_signup(re.sub(r"\s+", " ", text or "")[:20000])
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
        r"(\d{1,2}) ([A-Z][a-z]{2,8}) (20\d\d),? " + _T + r"[^~–—]{0,8}?" + _SEP + r"(?:(\d{1,2}) ([A-Z][a-z]{2,8}) (20\d\d),? )?" + _T,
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
    flat = re.sub(r"\b(\d{1,2}) ([A-Z][a-z]{2,8}) (20\d\d)", r"\2 \1, \3", re.sub(r"\s+", " ", text or ""))  # '28 Dec 2026' → 'Dec 28, 2026'
    m = re.search(_ENG + r"[^~]{0,30}?" + _SEP + _ENG, flat)
    if m and m.group(3) == m.group(6) and MON.get(m.group(1)[:3].lower(), 0) >= 10 and 0 < MON.get(m.group(4)[:3].lower(), 0) <= 3:
        note += " · 원문의 종료 연도는 오타로 보고 다음 해로 계산"
    return f"{s:%Y-%m-%d %H:%M} ~ {e:%Y-%m-%d %H:%M} (KST){note}"
