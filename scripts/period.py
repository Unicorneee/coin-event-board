"""공지 글에서 이벤트 기간을 찾아 이벤트에 채운다(fill_period). 날짜 해석 규칙은 times.py."""
from __future__ import annotations

import datetime as dt
import re

import analyze as AZ
from base import now_kst


# ─────────────────────────────── 기간 추출 ───────────────────────────────
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _d(y, m, d) -> str:
    try:
        return dt.date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


def _near(posted: str | None) -> dt.date:
    """연도 없는 날짜의 기준일: 공지일, 모르면 오늘."""
    try:
        return dt.date.fromisoformat((posted or "")[:10])
    except ValueError:
        return now_kst().date()


def _year_near(m, d, near: dt.date) -> int:
    """연도 없는 월·일이 기준일과 가장 가까워지는 해 (12월 30일 공지의 '1월 2일'은 다음 해, 1월 3일 공지의 '12월 20일'은 지난해)."""
    days = [x for x in (_d(near.year + k, m, d) for k in (-1, 0, 1)) if x]
    return int(min(days, key=lambda x: abs((dt.date.fromisoformat(x) - near).days))[:4]) if days else near.year


def extract_period(text: str, year_hint: int | None = None, posted: str | None = None) -> tuple[str, str]:
    """공지 본문에서 (시작일, 종료일) 추출. 못 찾으면 빈 문자열. 연도가 없으면 year_hint, 그것도 없으면 공지일(posted)에 가까운 해로 본다."""
    if not text:
        return "", ""
    t = re.sub(r"\s+", " ", text)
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
        turn = 1 if int(m2) < int(m1) else 0  # 12월 → 1월
        y1 = int(y2) - turn if y2 else year_hint or _year_near(m1, d1, _near(posted))
        y2 = int(y2) if y2 else y1 + turn
        s, e = _d(y1, m1, d1), _d(y2, m2, d2)
        if s and e and e >= s:
            return s, e
    return "", ""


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
    s, e = extract_period(text, posted=ev.get("posted"))
    if not e:
        return
    ev["start"] = ev.get("start") or s or ""
    ev["end"] = e
    ev["period_basis"] = ev.get("period_basis") or ("공지 원문 (기간 n개월·주 표기로 계산)" if re.search(r"for (?:\d{1,2}|one|two|three) (?:month|week|day)", text, re.I) else "공지 원문")
    if not ev.get("period"):
        tz = " (공지 시간 UTC 기준 — 한국 시간은 +9시간)" if "UTC" in text[:6000] else ""
        ev["period"] = (f"{s} ~ {e}" if s else f"~ {e} 종료") + tz


def given_period(ev: dict, chan: dict | None) -> None:
    """공지 본문이 아닌 곳에서 얻은 기간. 거래소가 데이터로 준 값(exact)은 항상 쓰고, 공식 채널 글의 기간은 본문에 기간이 없을 때만 쓴다."""
    if chan and (chan.get("exact") or not ev.get("end")):
        ev.update(start=chan.get("start") or ev.get("start") or "", end=chan["end"], period_kst=chan["period_kst"], period_basis=chan.get("basis") or "게이트 공식 채널 글")
        ev.pop("ongoing", None)
