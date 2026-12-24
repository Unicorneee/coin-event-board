"""공개 뉴스 API가 게이트 이벤트 기간을 주는지 확인하는 1회용 점검 (응답은 debug 폴더에만 저장)."""
import json
import time
from pathlib import Path

import requests

UA = {"User-Agent": "coin-event-board/1.0 (personal use)", "Content-Type": "application/json", "Accept": "application/json"}


def run(debug_dir):
    out = []

    def call(method, url, headers=None, **kw):
        try:
            r = requests.request(method, url, headers={**UA, **(headers or {})}, timeout=30, **kw)
            out.append([method, url, json.dumps({**kw, "h": headers}, ensure_ascii=False), r.status_code, r.text[:400000]])
        except Exception as e:  # noqa: BLE001
            out.append([method, url, json.dumps({**kw, "h": headers}, ensure_ascii=False), 0, f"{type(e).__name__}: {str(e)[:200]}"])
        time.sleep(1)

    P = "https://universal-api.panewslab.com"  # PANews가 공개한 읽기 도구(github.com/panewslab/skills)가 쓰는 주소, 키 불필요
    for lang in ("zh", "en"):
        h = {"PA-Accept-Language": lang, "PA-Content-Format": "markdown"}
        for q in ("Gate", "Gate 活动" if lang == "zh" else "Gate campaign", "CandyDrop"):
            call("POST", P + "/search/results", h, json={"query": q, "mode": "time", "type": ["NORMAL", "NEWS"], "take": 50, "publishedFrom": "2026-12-14T00:00:00.000Z"})
    call("GET", P + "/articles?take=100&type=NEWS", {"PA-Accept-Language": "zh", "PA-Content-Format": "markdown"})
    call("GET", "https://api.theblockbeats.news/v1/open-api/open-flash?size=50&page=1&type=push&lang=cn")
    call("GET", "https://api.theblockbeats.news/v1/open-api/open-flash?size=50&page=1&lang=cn")
    Path(debug_dir, "news-probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
