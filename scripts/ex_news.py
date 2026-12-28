"""언론 기사 목록과 중복 제거(dedupe_news)."""
from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse

from bs4 import BeautifulSoup

from base import http_get, item, KST, today_str
from words import is_news_event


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
            if not any(n in title for n in names) or not is_news_event(title) or not any(w in title for w in strong):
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
