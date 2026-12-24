"""공지 페이지를 글로 바꾸고(detail_text), 글에서 대상·할 일·보상 칸을 뽑는다(fill_fields)."""
from __future__ import annotations

import html
import itertools
import json
import os
import re
import urllib.parse
from pathlib import Path

from bs4 import BeautifulSoup, Comment

import analyze as AZ
from base import http_get, item, walk
from period import _d, MONTHS
from words import REGION_RE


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
