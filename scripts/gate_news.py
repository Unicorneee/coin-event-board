"""게이트 이벤트 기간 보충 2: PANews 속보 (게이트 공식 발표를 인용한 기사).

게이트 공지 목록 API와 공식 채널에 기간이 없을 때만 쓴다. PANews가 공개한 읽기 도구
(github.com/panewslab/skills)가 쓰는 검색 주소라 로그인·키가 필요 없고, 게이트 사이트에는 접속하지 않는다.
"""
from __future__ import annotations

import datetime as dt
import re

KST = dt.timezone(dt.timedelta(hours=9))
CST = dt.timezone(dt.timedelta(hours=8))
API = "https://universal-api.panewslab.com/search/results"
MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_Z = r"(?:(20\d\d)\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(\d{1,2})\s*[:：]\s*(\d{2})"
_TZ = r"\s*(?:[（(]\s*UTC\s*\+?\s*8\s*[)）])?"
_E = r"(\d{1,2}):(\d{2})" + _TZ + r"\s+on\s+([A-Z][a-z]{2,8})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d\d))?"
_E2 = r"([A-Z][a-z]{2,8})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d\d))?,?\s+(?:at\s+)?(\d{1,2}):(\d{2})"


def _dt(y, mo, d, hh, mm, near: dt.datetime):
    """연도가 없으면 기사 날짜와 가장 가까운 해로 채움. 24:00은 다음 날 0시."""
    try:
        mo, d, hh, mm = int(mo), int(d), int(hh), int(mm)
        add = dt.timedelta(days=1) if hh == 24 else dt.timedelta()
        hh %= 24
        if y:
            return dt.datetime(int(y), mo, d, hh, mm, tzinfo=CST) + add
        c = [dt.datetime(near.year + k, mo, d, hh, mm, tzinfo=CST) + add for k in (-1, 0, 1)]
        return min(c, key=lambda x: abs((x - near).total_seconds()))
    except ValueError:
        return None


def period(text: str, at: str) -> dict | None:
    """기사 문장에서 이벤트 시작·종료를 읽음 (표기가 UTC+8이거나 시간대가 없는 중화권 속보 → 한국 시간은 +1시간)."""
    near = dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(CST)
    t = re.sub(r"\s+", " ", text or "")
    if re.search(r"UTC(?!\s*\+?\s*8)", t):  # 다른 시간대가 섞여 있으면 쓰지 않음
        return None
    found = []
    for m in re.finditer(_Z + _TZ + r"(?P<mid>[^。；;]{0,24}?)(?:至|到|~|～|-|–|—)\s*" + _Z.replace("(20", "(20"), t):
        g = m.groups()
        found.append((m.start(), _dt(*g[:5], near), _dt(g[6] or None, *g[7:11], near), bool(g[6])))
    for pat, order in ((_E, (4, 2, 3, 0, 1)), (_E2, (2, 0, 1, 3, 4))):
        for m in re.finditer(pat + _TZ + r"\s*(?:to|until|through|-|–|—)\s*" + pat, t):
            g = m.groups()
            pick = lambda k: [g[k + i] for i in order]
            a, b = pick(0), pick(5)
            a[1], b[1] = MON.get(a[1][:3].lower()), MON.get(b[1][:3].lower())
            if a[1] and b[1]:
                found.append((m.start(), _dt(*a, near), _dt(*b, near), bool(b[0])))
    for _, s, e, has_year in sorted(found, key=lambda x: x[0]):
        if not s or not e:
            continue
        if e <= s and not has_year:
            e = e.replace(year=e.year + 1)
        if dt.timedelta(hours=1) <= e - s <= dt.timedelta(days=120) and abs((s - near).days) <= 45:
            return _out(s, e)
    m = re.search(r"(?:持续至|截止至|截至|截止时间为?|活动将?于)\s*" + _Z + _TZ + r"(?P<tail>\s*(?:结束|截止)?)", t)
    if m and (m["tail"].strip() or not m[0].startswith("活动")):
        e = _dt(*m.groups()[:5], near)
        if e and dt.timedelta(0) < e - near <= dt.timedelta(days=120):
            return _out(None, e)
    return None


def _out(s, e) -> dict:
    s, e = s and s.astimezone(KST), e.astimezone(KST)
    return {"start": s.date().isoformat() if s else "", "end": e.date().isoformat(),
            "period_kst": f"{s:%Y-%m-%d %H:%M} ~ {e:%Y-%m-%d %H:%M} (KST)" if s else f"시작일 미기재 ~ {e:%Y-%m-%d %H:%M} (KST)", "basis": "언론 보도(PANews) — 게이트 공식 발표 인용"}
