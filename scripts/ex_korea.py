"""국내 거래소 목록: 업비트·빗썸·코인원·고팍스·디지털엑스."""
from __future__ import annotations

import datetime as dt
import re
import sys
import urllib.parse

from bs4 import BeautifulSoup

from base import http_get, item, KST, ms_to_date, walk
from page import anchors, soup_text
from period import _d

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
