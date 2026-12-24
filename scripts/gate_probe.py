"""게이트 공식 텔레그램 채널(공개 웹 미리보기)의 글 형식을 확인하는 1회용 점검."""
import json
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (coin-event-board personal use)", "Accept-Language": "en"}


def run(debug_dir):
    out, before = [], None
    for _ in range(12):
        r = requests.get("https://t.me/s/GateOfficialNews", params={"before": before} if before else {}, headers=UA, timeout=25)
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
        time.sleep(1.5)
    Path(debug_dir, "gate-channel.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
