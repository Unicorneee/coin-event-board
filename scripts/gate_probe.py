"""게이트 공식 무인증 경로가 실제로 무엇을 주는지 확인하는 1회용 점검 (응답을 debug 폴더에만 저장)."""
import json
import os
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (coin-event-board personal use)", "Accept": "application/json"}
B = "https://api.gateio.ws/api/v4"


def mcp(url, calls, out, tag):
    """MCP(Streamable HTTP) 최소 클라이언트: initialize → initialized → tools/list·tools/call."""
    h = {**UA, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

    def post(body):
        r = requests.post(url, json=body, headers=h, timeout=40)
        if r.headers.get("Mcp-Session-Id"):
            h["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
        t = r.text
        if "event-stream" in r.headers.get("Content-Type", ""):
            t = "\n".join(x[5:].strip() for x in r.content.decode("utf-8", "replace").splitlines() if x.startswith("data:"))
        return r.status_code, t

    out.append([tag, "initialize", *post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "coin-event-board", "version": "1.0"}}})])
    post({"jsonrpc": "2.0", "method": "notifications/initialized"})
    for i, (m, p) in enumerate(calls, 2):
        try:
            s, t = post({"jsonrpc": "2.0", "id": i, "method": m, "params": p})
            out.append([tag, m, json.dumps(p, ensure_ascii=False), s, t[:60000]])
        except Exception as e:  # noqa: BLE001
            out.append([tag, m, json.dumps(p, ensure_ascii=False), 0, f"{type(e).__name__}: {str(e)[:200]}"])


def run(debug_dir):
    out = []

    def call(method, path, **kw):
        try:
            r = requests.request(method, B + path, headers=UA, timeout=25, **kw)
            out.append([method, path, json.dumps(kw), r.status_code, r.text[:60000]])
            return r.json() if r.ok else None
        except Exception as e:  # noqa: BLE001
            out.append([method, path, json.dumps(kw), 0, f"{type(e).__name__}: {str(e)[:200]}"])

    d = call("GET", "/launch/candydrop/activity-list")
    call("GET", "/launch/candydrop/activity-list", params={"status": "ongoing"})
    rows = d if isinstance(d, list) else (d or {}).get("data") or (d or {}).get("list") or []
    rows = rows if isinstance(rows, list) else rows.get("list", [])
    for r in rows[:2]:
        call("GET", "/launch/candydrop/activity-rules", params={"activity_id": r.get("id")})
    call("GET", "/launch/hodler-airdrop/project-list")
    call("GET", "/rewards/activity/activity-type")
    call("GET", "/rewards/activity/activity-list", params={"page": 1, "page_size": 20})
    for lang in ("kr", "ko", "cn"):
        call("POST", "/ann/list_article", json={"page": "1", "size": "3", "lang": lang})
    call("POST", "/ann/list_article", json={"page": "1", "size": "3", "lang": "en", "title_query": "Dual Investment Phase 13"})
    news = [("tools/list", {}),
            ("tools/call", {"name": "news_feed_get_exchange_announcements", "arguments": {"exchange": "gate", "announcement_type": "all", "limit": 20}}),
            ("tools/call", {"name": "news_feed_get_exchange_announcements", "arguments": {"exchange": "gate", "query": "Dual Investment Phase 13", "limit": 5}}),
            ("tools/call", {"name": "news_feed_get_exchange_announcements", "arguments": {"platform": "gate", "limit": 5}})]
    for url, calls, tag in (("https://api.gatemcp.ai/mcp/news", news, "news"), ("https://api.gatemcp.ai/mcp", [("tools/list", {})], "public")):
        try:
            mcp(url, calls, out, tag)
        except Exception as e:  # noqa: BLE001
            out.append([tag, url, "", 0, f"{type(e).__name__}: {str(e)[:200]}"])
    Path(debug_dir, "gate-official.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    run(os.environ.get("DEBUG_DIR", "."))
