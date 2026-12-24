"""게이트 공식 무인증 API(광장 글 검색)가 이벤트 기간을 주는지 확인하는 1회용 점검 (응답은 debug 폴더에만 저장)."""
import json
import time
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (coin-event-board personal use)", "Accept": "application/json"}
B = "https://api.gateio.ws/api/v4"
KEYS = ["Dual Investment", "Dual Investment Phase 13", "双币投资", "CandyDrop", "CandyDrop CLO", "CandyDrop STAR", "Copy Trading Advanced Plan", "Lead Trading Challenge",
        "ANT 48-Hour", "ETF AI Stock Trading Challenge", "Gate Card", "Staking New User", "Event Period", "活动时间", "이벤트 기간"]


def run(debug_dir):
    out = []

    def call(method, path, **kw):
        try:
            r = requests.request(method, B + path, headers=UA, timeout=25, **kw)
            out.append([method, path, json.dumps(kw, ensure_ascii=False), r.status_code, r.text[:80000]])
        except Exception as e:  # noqa: BLE001
            out.append([method, path, json.dumps(kw, ensure_ascii=False), 0, f"{type(e).__name__}: {str(e)[:200]}"])
        time.sleep(0.5)

    for k in KEYS:
        call("GET", "/social/message/search", params={"keyword": k, "time_range": 2, "sort": 1, "limit": 50})
    call("GET", "/social/message/search", params={"keyword": "Dual Investment", "time_range": 2, "sort": 0, "limit": 50})
    call("GET", "/rewards/activity/activity-list", params={"recommend_type": "hot", "sort_by": "default", "page": 1, "page_size": 3})
    call("POST", "/ann/list_article", json={"page": "1", "size": "50", "lang": "ko", "pinned": 0})
    call("POST", "/ann/list_article", json={"page": "1", "size": "50", "lang": "tw", "pinned": 0})
    Path(debug_dir, "gate-square.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
