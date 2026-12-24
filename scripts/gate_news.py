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


# ─────────────── 받기 · 공지와 잇기 ───────────────
def fetch(post, since: str) -> list:
    """since(UTC ISO) 이후 'Gate' 기사를 최신순 50건까지. 게이트 이벤트로 보이는 제목만 남긴다."""
    r = post(API, json={"query": "Gate", "mode": "time", "type": ["NORMAL", "NEWS"], "take": 50, "publishedFrom": since},
             headers={"Content-Type": "application/json", "PA-Accept-Language": "zh", "PA-Content-Format": "markdown", "User-Agent": "coin-event-board/1.0 (personal use)"}, timeout=30)
    r.raise_for_status()
    out = []
    for i in r.json().get("items") or []:
        a = i.get("article") or {}
        t = (a.get("title") or "").strip()
        if re.search(r"Gate(?![A-Za-z])", t) and a.get("publishedAt"):
            out.append({"id": a.get("id"), "at": a["publishedAt"][:19] + "Z", "title": t, "text": re.sub(r"\s+", " ", a.get("desc") or "")[:1200]})
    return out


def drop_no(t: str) -> str:
    """캔디드롭 회차 번호: 'CandyDrop 197th' · '(#199)' · '第 199 期 CandyDrop' · 'CandyDrop 第 199 期'."""
    if not re.search(r"candy\s?drop", t or "", re.I):
        return ""
    m = re.search(r"第\s*(\d{2,4})\s*期|#\s?(\d{2,4})|candy\s?drop\s*(?:round\s*)?(\d{2,4})(?:st|nd|rd|th)?\b|\b(\d{2,4})(?:st|nd|rd|th)\s+(?:round|candy)", t, re.I)
    return next((x for x in m.groups() if x), "") if m else ""


def period_of(a: dict) -> dict | None:
    # 행사 이름으로 이은 기사는 그 이름이 나온 문장의 기간만 쓴다 (다른 행사의 기간을 잘못 붙이지 않도록)
    p = period(a.get("sent") or a["title"] + "。" + a["text"], a["at"])
    if p and (a.get("ch") or a.get("press")):
        p = {**p, "basis": "게이트 공식 중문 채널 글" if a.get("ch") else f"언론 보도({a['press']}) — 게이트 공식 발표 인용"}
    return p


def from_post(p: dict) -> dict:
    """중문 공식 채널 글을 기사와 같은 모양으로."""
    head, _, rest = p["text"].partition("\n")
    return {"id": f"zh{p['id']}", "at": p["at"][:19] + "Z", "title": head.strip(), "text": re.sub(r"\s*\n\s*", " / ", rest).strip()[:900], "art": p.get("art") or [], "ch": 1}


def keep(old: list, new: list, cap: int = 1) -> list:
    """공지 하나에 기사 1건만: 이미 기간이 있는 기사가 있으면 그대로, 없으면 기간이 있는 새 기사로 바꾼다."""
    if any(map(period_of, old)):
        return old
    rows = sorted(old + [n for n in new if all(o["id"] != n["id"] for o in old)], key=lambda a: a["at"])
    return ([a for a in rows if period_of(a)] or rows)[:cap]


def _grams(t: str) -> set:
    t = re.sub(r"(?<=\d),(?=\d{3})", "", (t or "").lower())
    out = set(re.findall(r"[a-z]{2,}|\d+(?:\.\d+)?", t))
    for w in re.findall(r"[\u4e00-\u9fff]+", t):
        out |= {w[k:k + 2] for k in range(len(w) - 1)}
    return out


def _flat(t: str) -> str:
    return re.sub(r"[\s\"'“”‘’「」『』《》()（）·,，、。!！&｜|]", "", (t or "").lower())


def core_name(cn: str) -> str:
    """중문 제목에서 행사 이름만: 'A 股港股合约挑战：首单有礼，…' → 'a股港股合约挑战'."""
    h = _flat(re.split(r"[:：，！!]", (cn or "").split(" — ")[0])[0])
    h = re.sub(r"(?:火热|现已|正式|限时|重磅)?(?:开启|上线|来袭|启动)$", "", re.sub(r"^gate(?:web3)?", "", h))
    return h if len(h) >= 6 and re.search(r"[\u4e00-\u9fff]{3,}", h) else ""


def by_name(a: dict, notices: list) -> tuple:
    """기사에 행사 이름이 그대로 나오면 (공지 번호, 이름이 나온 문장). 여러 공지가 걸리면 쓰지 않는다."""
    day, flat, hit = dt.date.fromisoformat(a["at"][:10]), _flat(a["title"] + a["text"]), {}
    for n in notices:
        h = core_name(n.get("cn") or "")
        if h and h in flat and n.get("posted") and -3 <= (day - dt.date.fromisoformat(n["posted"])).days <= 14:
            hit[str(n["id"])] = h
    hit = {k: h for k, h in hit.items() if not any(h != x and h in x for x in hit.values())}
    if len(hit) != 1:
        return "", ""
    (k, h), = hit.items()
    sents = [x for x in re.split(r"(?<=[。；;])", a["title"] + "。" + a["text"]) if h in _flat(x)]
    return k, " ".join(sents)


def match(news: list, notices: list) -> dict:
    """기사 → 공지 번호. 캔디드롭은 회차 번호로, 행사 이름이 그대로 나오면 그 이름으로, 나머지는 중문 제목이 충분히 겹치고 후보가 하나일 때만 잇는다."""
    import math
    cn = {str(n["id"]): (n.get("cn") or "").split(" — ")[0] for n in notices}
    g = {k: _grams(v) for k, v in cn.items()}
    df: dict = {}
    for s in g.values():
        for x in s:
            df[x] = df.get(x, 0) + 1
    w = lambda x: math.log((len(g) + 1) / df.get(x, 0.5))
    out: dict = {}
    for a in news:
        if a.get("art"):  # 공지 번호가 적힌 글: 하나일 때만 그대로 잇고, 여러 공지를 모은 글은 쓰지 않음
            if len(a["art"]) == 1 and a["art"][0] in g:
                out.setdefault(a["art"][0], []).append(a)
            continue
        no, text = drop_no(a["title"] + " " + a["text"]), a["title"] + " " + a["text"]
        if no:
            hit = [str(n["id"]) for n in notices if drop_no(n["title"] + " " + (n.get("cn") or "")) == no]
        elif (named := by_name(a, notices))[0]:
            hit, a = [named[0]], ({**a, "sent": named[1]} if period(named[1], a["at"]) or core_name(cn[named[0]]) not in _flat(a["title"]) else a)
        else:
            day, have, sc = dt.date.fromisoformat(a["at"][:10]), _grams(text), []
            for n in notices:
                k = str(n["id"])
                if not g[k] or not n.get("posted") or not -3 <= (day - dt.date.fromisoformat(n["posted"])).days <= 6:
                    continue
                tot = sum(map(w, g[k]))
                nums = {x for x in g[k] if x[0].isdigit() and len(x) >= 3}
                if tot and not (nums - have):  # 제목의 금액이 기사에 모두 있어야 함
                    sc.append((sum(w(x) for x in g[k] & have) / tot, k))
            sc.sort(reverse=True)
            hit = [sc[0][1]] if sc and sc[0][0] >= 0.6 and (len(sc) < 2 or sc[0][0] - sc[1][0] >= 0.15) else []
        if len(hit) == 1:
            out.setdefault(hit[0], []).append(a)
    return out
