"""1회용 점검: 게이트 공식 텔레그램 채널 형식, 게이트 과거 공지, 디지털엑스·고팍스 공식 API, 빠진 공지 원문."""
import json
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept-Language": "ko,en"}


def _save(d, name, obj):
    Path(d, name).write_text(json.dumps(obj, ensure_ascii=False, indent=0), encoding="utf-8")


def _get(url, **kw):
    try:
        r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=25, **kw)
        return r
    except Exception as e:  # noqa: BLE001
        return type("R", (), {"status_code": 0, "text": f"{type(e).__name__}: {str(e)[:200]}", "url": url, "headers": {}})()


def channel(d):
    out, before = [], None
    for _ in range(12):
        r = _get("https://t.me/s/GateOfficialNews", params={"before": before} if before else {})
        soup = BeautifulSoup(r.text, "html.parser")
        rows = []
        for m in soup.select(".tgme_widget_message[data-post]"):
            body = m.select_one(".tgme_widget_message_text")
            tm = m.select_one("time[datetime]")
            if body:
                for br in body.find_all("br"):
                    br.replace_with("\n")
            rows.append({"id": int(m["data-post"].rsplit("/", 1)[-1]), "at": tm["datetime"] if tm else "", "text": body.get_text() if body else "",
                         "links": sorted({a["href"] for a in m.select("a[href]") if "t.me/GateOfficialNews" not in a["href"]})[:12]})
        out.append({"status": r.status_code, "len": len(r.text), "title": (soup.title.get_text() if soup.title else "")[:80], "rows": rows})
        if not rows:
            break
        before = min(x["id"] for x in rows)
        time.sleep(1.2)
    _save(d, "p3-channel.json", out)


def gate_lists(d):
    out = {}
    for lang in ("en", "cn"):
        rows = []
        for page in range(1, 9):
            try:
                r = requests.post("https://api.gateio.ws/api/v4/ann/list_article", json={"page": str(page), "size": "50", "lang": lang, "pinned": 0},
                                  headers={**UA, "Accept": "application/json", "Content-Type": "application/json"}, timeout=25)
                L = (r.json().get("data") or {}).get("list") or []
            except Exception as e:  # noqa: BLE001
                rows.append({"error": str(e)[:200]})
                break
            rows += [{k: a.get(k) for k in ("id", "title", "brief", "release_time", "release_timestamp", "cate_id", "tags")} for a in L]
            if len(L) < 10:
                break
            time.sleep(0.6)
        out[lang] = rows
    _save(d, "p3-gate-lists.json", out)


def pages(d):
    out = {}
    for u in ["https://api.digitalx.miraeasset.com/v2/notices", "https://api.korbit.co.kr/v2/notices", "https://digitalx.miraeasset.com/v2/notices",
              "https://digitalx.miraeasset.com/events/", "https://digitalx.miraeasset.com/notice/", "https://docs.digitalx.miraeasset.com/",
              "https://api.gopax.co.kr/notices?limit=20&page=0&type=0", "https://api.gopax.co.kr/notices?limit=20&page=0&type=3", "https://www.gopax.co.kr/notice",
              "https://coinone.co.kr/info/notice/5702", "https://coinone.co.kr/info/notice/5677", "https://feed.bithumb.com/notice/1655990",
              "https://www.bitget.com/support/articles/12560603902191",
              "https://api.bitget.com/api/v2/public/annoucements?language=en_US&annType=latest_news"]:
        r = _get(u)
        t = r.text
        if "<html" in t[:3000].lower():
            soup = BeautifulSoup(t, "html.parser")
            links = [[a.get_text(" ", strip=True)[:120], a["href"]] for a in soup.find_all("a", href=True) if re.search(r"notice|event", a["href"])][:80]
            nd = soup.find("script", id="__NEXT_DATA__")
            for s in soup(["script", "style", "noscript"]):
                s.extract()
            out[u] = {"status": r.status_code, "final": r.url, "text": soup.get_text(" ", strip=True)[:9000], "links": links, "next": (nd.get_text()[:6000] if nd else "")}
        else:
            out[u] = {"status": r.status_code, "final": r.url, "text": t[:9000]}
        time.sleep(0.8)
    # 디지털엑스 공지 상세도 몇 건 읽어 봄
    for u in list(out):
        if u.endswith("/v2/notices") and out[u]["status"] == 200:
            try:
                L = json.loads(_get(u).text)
                L = L.get("data") if isinstance(L, dict) else L
                out["dx-list"] = L
                for a in [x for x in L if re.search(r"이벤트|에어드|리워드|수수료|혜택|받아", x.get("title", ""))][:8]:
                    r = _get(a["url"])
                    soup = BeautifulSoup(r.text, "html.parser")
                    for s in soup(["script", "style", "noscript"]):
                        s.extract()
                    out["dx:" + a["url"]] = {"status": r.status_code, "title": a["title"], "text": soup.get_text(" ", strip=True)[:6000]}
                    time.sleep(0.8)
            except Exception as e:  # noqa: BLE001
                out["dx-error"] = f"{type(e).__name__}: {str(e)[:200]}"
            break
    _save(d, "p3-pages.json", out)


def okx_old(d):
    import collect as C
    out = []
    try:
        for i in C.src_okx():
            if "2026-08-01" <= (i.get("posted") or "") < "2026-11-10" and C.is_event(i["title"]):
                try:
                    t = C.detail_text(i["url"], "okx")
                    out.append([i["posted"], i["title"], i["url"], C.extract_period(t), t[:2500]])
                except Exception as e:  # noqa: BLE001
                    out.append([i["posted"], i["title"], i["url"], str(e)[:120], ""])
                time.sleep(0.8)
    except Exception as e:  # noqa: BLE001
        out.append(["오류", str(e)[:300]])
    _save(d, "p3-okx.json", out)


def run(d):
    for f in (channel, gate_lists, pages, okx_old):
        try:
            f(d)
        except Exception as e:  # noqa: BLE001
            Path(d, f"p3-{f.__name__}-error.txt").write_text(f"{type(e).__name__}: {e}", encoding="utf-8")
