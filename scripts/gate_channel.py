"""게이트 공식 텔레그램 채널(@GateOfficialNews)의 공개 웹페이지에서 공지의 기간·조건을 보충한다.

게이트 공지 본문은 프로그램 접속이 막혀 있고(403), 공식 API는 제목과 200자 요약만 준다.
같은 이벤트를 알리는 공식 채널 글에는 기간·최소 금액·보상이 적혀 있는 경우가 많아, 이 글을 공지에 붙여 원문으로 쓴다.
로그인·API 키·승인이 필요 없는 공개 페이지이며, 게이트 커뮤니티 페이지(gate.com/community)에 공식 채널로 올라 있다.
"""
import datetime as dt
import math
import re
import time

from bs4 import BeautifulSoup

URL = "https://t.me/s/GateOfficialNews"
STOP = set("gate the and for with your you are now live join trade trading trader traders earn win get up to of on in at by is it our from new event events usdt reward rewards share "
           "every each more all that this day days here out one two who how what why can will per plus only has have its their them".split())
FOOTER = re.compile(r"\n+\s*(?:💰\s*Official Website|\*\* Remember|#\w+(?:\s+#\w+)*\s*$)", re.S)


def words(t: str) -> set:
    t = re.sub(r"(?<=\d),(?=\d)", "", (t or "").lower().replace("&", " "))
    out = {re.sub(r"(?:ing|ers|er|es|s)$", "", w) if len(w) > 5 else w for w in re.findall(r"[a-z]{3,}|\d{2,}", t)}
    return {w for w in out if w not in STOP}


def clean(t: str) -> str:
    """꼬리말(공식 링크 모음·해시태그)을 뺀 글."""
    t = re.split(r"💰\s*Official Website|\*\* Remember", t or "")[0]
    t = re.sub(r"(?:\s*#\w+)+\s*$", "", t.strip())
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", t)).strip()


def parse(html: str) -> list:
    out = []
    for m in BeautifulSoup(html, "html.parser").select(".tgme_widget_message[data-post]"):
        body, tm = m.select_one(".tgme_widget_message_text"), m.select_one("time[datetime]")
        if not body or not tm:
            continue
        for br in body.find_all("br"):
            br.replace_with("\n")
        raw = body.get_text()
        links = " ".join(a["href"] for a in m.select("a[href]")) + " " + raw
        out.append({"id": int(m["data-post"].rsplit("/", 1)[-1]), "at": tm["datetime"][:19], "text": clean(raw)[:1500],
                    "art": sorted(set(re.findall(r"announcements/article/(\d+)", links)))})
    return out


URL_ZH = "https://t.me/s/GateZhNews"  # 'Gate 官方公告' (gate.com/community에 올라 있는 중문 공식 채널) — 큰 행사는 여기에 기간이 적힌다


def fetch(get, last: int = 0, max_pages: int = 12, url: str = "") -> list:
    """last보다 새 글만 받는다. 처음(last=0)에는 여러 쪽을 거슬러 읽고, 그다음부터는 보통 한 쪽이면 된다."""
    have, before = {}, None
    for _ in range(max_pages):
        rows = parse(get((url or URL) + (f"?before={before}" if before else "")).text)
        if not rows:
            break
        for p in rows:
            if p["id"] > last:
                have[p["id"]] = p
        before = min(p["id"] for p in rows)
        if before <= last:
            break
        time.sleep(1)
    return [have[k] for k in sorted(have)]


def match(posts: list, notices: list) -> dict:
    """{공지 번호: [글, …]} — 공지 번호가 적힌 글은 그대로, 없는 글은 제목이 충분히 겹치고 2등과 차이가 날 때만 잇는다."""
    ann = {str(n["id"]): n for n in notices}
    T = {i: words(n["title"]) for i, n in ann.items()}
    df = {}
    for s in T.values():
        for w in s:
            df[w] = df.get(w, 0) + 1
    idf = lambda w: math.log(1 + len(T) / df[w]) if w in df else math.log(1 + len(T))
    out = {}
    for p in posts:
        ids = [a for a in p["art"] if a in ann]
        if len(p["art"]) == 1 and ids:
            out.setdefault(ids[0], []).append(p)
            continue
        if p["art"]:
            continue  # 여러 공지를 모은 글
        g = coin_drop(p, ann) or guess(p, ann, T, idf)
        if g:
            out.setdefault(g, []).append(p)
    return out


def coin_drop(p, ann):
    """캔디드롭 글은 코인 기호($STAR)로 상장 공지("Starpower (STAR) … Launch CandyDrop")와 잇는다."""
    head = p["text"].split("\n")[0]
    m = re.search(r"\$([A-Z0-9]{2,12})\b", head)
    if not m or "candydrop" not in head.lower():
        return None
    day = (dt.datetime.fromisoformat(p["at"]) + dt.timedelta(hours=8)).date()
    hit = [i for i, n in ann.items() if re.search(r"candydrop", n["title"], re.I) and re.search(rf"\({m[1]}\)", n["title"])
           and 0 <= (day - dt.date.fromisoformat(n["posted"])).days <= 12]
    return max(hit) if hit else None  # 상장 공지와 캔디드롭 단독 공지가 모두 있으면 나중 것


RECAP = re.compile(r"what.s new on gate|this week|year in review|weekly|quiz\b|reply, screenshot", re.I)


def guess(p, ann, T, idf):
    """제목 낱말(드문 낱말일수록 무겁게)이 글에 얼마나 들어 있는지로 고른다. 확신이 없으면 None."""
    head = p["text"].split("\n")[0]
    if RECAP.search(head):
        return None
    day = (dt.datetime.fromisoformat(p["at"]) + dt.timedelta(hours=8)).date()  # 게이트 공지일은 UTC+8 기준
    first, full = words(head), words(p["text"])
    best = []
    for i, n in ann.items():
        d = (day - dt.date.fromisoformat(n["posted"])).days
        if not 0 <= d <= 10 or len(T[i]) < 3:
            continue
        tot = sum(idf(w) for w in T[i])
        cover = sum(idf(w) for w in T[i] & full) / tot
        lead = sum(idf(w) for w in T[i] & first) / max(1e-9, min(tot, sum(idf(w) for w in first) or 1e-9))
        best.append((0.6 * cover + 0.4 * lead, cover, i))
    best.sort(reverse=True)
    if not best:
        return None
    s, cover, i = best[0]
    gap = s - (best[1][0] if len(best) > 1 else 0)
    short = len(T[i]) <= 4  # 짧은 제목은 낱말이 거의 다 있어야 인정
    if (s >= 0.62 and gap >= 0.12 and cover >= (0.9 if short else 0.45)) or (cover >= 0.7 and gap >= 0.2 and not short):
        return i
    return None


MARK = re.compile(r"⏰|🗓|📅|⌚|⏳|\bperiod\b|\butc\b|duration|\bends?\b|deadline|until", re.I)
NOT_EVENT = re.compile(r"quiz time|claim time|deposit deadline|draw time|snapshot", re.I)
MONTH = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_D = r"(?:(20\d\d)[/.-](\d{1,2})[/.-](\d{1,2})|([A-Z][a-z]{2,8})\.? (\d{1,2})(?:,? (20\d\d))?)"
_T = r"(?:,? (?:at )?(\d{1,2}):(\d{2})\s*([AaPp][Mm])?)?"
_S = r"\s*(?:–|—|-|~|→|to|until)\s*"


def _posted(p) -> dt.date:
    return (dt.datetime.fromisoformat(p["at"]) + dt.timedelta(hours=8)).date()


def _day(y, m, d, mon, d2, y2, near: dt.date):
    """날짜 조각 → date. 연도가 없으면 글 올린 날과 가장 가까운 해로 본다."""
    try:
        if y:
            return dt.date(int(y), int(m), int(d))
        mo = MONTH.get((mon or "")[:3].lower())
        if not mo:
            return None
        if y2:
            return dt.date(int(y2), mo, int(d2))
        return min((dt.date(near.year + k, mo, int(d2)) for k in (-1, 0, 1)), key=lambda x: abs((x - near).days))
    except ValueError:
        return None


def _clock(day, h, mi, ap, tz):
    h = int(h)
    if ap and h <= 12:
        h = h % 12 + (12 if ap.lower() == "pm" else 0)
    return dt.datetime.combine(day, dt.time(min(h, 23), int(mi))) + dt.timedelta(hours=9 - tz)


def period(p) -> dict | None:
    """채널 글에 적힌 이벤트 기간(KST). 글 올린 날과 동떨어진 날짜는 다른 일정으로 보고 버린다."""
    import analyze as Z
    near = _posted(p)
    t = " ".join(x.strip() for x in p["text"].split("\n") if MARK.search(x) and not NOT_EVENT.search(x))
    if not t:
        return None
    ok = lambda s, e: e and (not s or (s <= e and -25 <= (s - near).days <= 20)) and -1 <= (e - near).days <= 80
    tz = 8 if re.search(r"UTC ?\+ ?8", t) else 0
    r = Z.extract_times(t)
    if r and ok(r[0].date(), r[1].date()):
        return {"start": r[0].date().isoformat(), "end": r[1].date().isoformat(), "period_kst": Z.kst_period(t)}
    src = "UTC+8" if tz else "UTC"
    m = re.search(_D + _S + _D + _T, t)  # 시작은 날짜만: "2026/12/22 – 2027/01/04 23:59 (UTC+8)", "Dec 22 – Dec 29"
    if m:
        g = m.groups()
        e = _day(*g[6:12], near)
        s = _day(*g[0:6], e or near)
        if ok(s, e):
            if g[12]:
                k = _clock(e, g[12], g[13], g[14], tz)
                return {"start": s.isoformat(), "end": k.date().isoformat(), "period_kst": f"{s} ~ {k:%Y-%m-%d %H:%M} (KST) · 공지 {src} 기준을 한국 시간으로 환산"}
            return {"start": s.isoformat(), "end": e.isoformat(), "period_kst": f"{s} ~ {e} (공지에 시각 표기 없음)"}
    m = re.search(r"([A-Z][a-z]{2,8})\.? (\d{1,2})\s*(?:–|—|-)\s*(\d{1,2})(?:,? (20\d\d))?(?![:\d])", t)  # "Dec 16–23, 2026"
    if m and m[1][:3].lower() in MONTH:
        s, e = _day(None, None, None, m[1], m[2], m[4], near), _day(None, None, None, m[1], m[3], m[4], near)
        if s and ok(s, e):
            return {"start": s.isoformat(), "end": e.isoformat(), "period_kst": f"{s} ~ {e} (공지에 시각 표기 없음)"}
    m = re.search(r"(?:\bends?\b|deadline|until)[:\s]*(?:at |on |by )?([A-Z][a-z]{2,8})\.? (\d{1,2})(?:,? (20\d\d))?,?(?: at)? (\d{1,2}):(\d{2})\s*([AaPp][Mm])?(?:,? (20\d\d))?", t, re.I)  # "Ends Jan 4, 2027, at 08:00 (UTC)"
    if m and m[1][:3].lower() in MONTH:
        e = _day(None, None, None, m[1], m[2], m[3] or m[7], near)
        if ok(None, e):
            k = _clock(e, m[4], m[5], m[6], tz)
            return {"start": "", "end": k.date().isoformat(), "period_kst": f"시작일 미기재 ~ {k:%Y-%m-%d %H:%M} (KST) · 공지 {src} 기준을 한국 시간으로 환산"}
    return None


def keep(old: list, new: list) -> list:
    """공지 하나에 붙일 글: 처음 글 + (처음 글에 기간이 없으면) 기간이 적힌 첫 글. 나중 홍보 글로 내용이 계속 바뀌지 않게 한다."""
    allp = sorted({p["id"]: p for p in old + new}.values(), key=lambda p: p["id"])
    if not allp:
        return []
    out = [allp[0]]
    if not period(allp[0]):
        out += [p for p in allp[1:] if period(p)][:1]
    return [{"id": p["id"], "at": p["at"], "text": p["text"][:900]} for p in out]
