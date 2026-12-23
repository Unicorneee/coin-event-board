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

    def call(method, path, headers=None, **kw):
        try:
            r = requests.request(method, B + path, headers={**UA, **(headers or {})}, timeout=25, **kw)
            out.append([method, path, json.dumps(kw, ensure_ascii=False), r.status_code, r.text[:60000]])
        except Exception as e:  # noqa: BLE001
            out.append([method, path, json.dumps(kw, ensure_ascii=False), 0, f"{type(e).__name__}: {str(e)[:200]}"])

    import time
    ts = {"Timestamp": str(int(time.time()))}  # 문서상 '로그인 불필요'인데 이 헤더만 요구해서 확인
    call("GET", "/launch/candydrop/activity-list", headers=ts, params={"status": "ongoing"})
    call("GET", "/launch/hodler-airdrop/project-list", headers=ts)
    call("POST", "/ann/list_article", json={"page": "1", "size": "40", "lang": "cn", "pinned": 0})
    s = lambda name, **a: ("tools/call", {"name": name, "arguments": a})
    news = [s("news_feed_search_news", query="Gate Dual Investment Phase 13 Earn $100 Daily", time_range="7d", limit=10),
            s("news_feed_search_news", query="Gate ETF AI Stock Trading Challenge 3x points", time_range="7d", limit=10),
            s("news_feed_search_news", query="Gate 双币投资 第13期 活动 每日 100 美元", time_range="7d", limit=10),
            s("news_feed_search_news", query="Gate campaign trading challenge USDT prize pool register", platform="gate", time_range="7d", limit=20),
            s("news_feed_web_search", query="Gate.com announcement 'Dual Investment Phase 13: Earn $100 Daily' event period, tasks and rewards", lang="en", time_range="7d", limit=5),
            s("news_feed_web_search", query="Gate.com announcement 'Gate ETF AI Stock Trading Challenge: Unlock 3x Points & Win Up to 500 USDT' event period, tasks and rewards", lang="en", time_range="7d", limit=5)]
    try:
        mcp("https://api.gatemcp.ai/mcp/news", news, out, "news")
    except Exception as e:  # noqa: BLE001
        out.append(["news", "", "", 0, f"{type(e).__name__}: {str(e)[:200]}"])
    Path(debug_dir, "gate-official2.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    run(os.environ.get("DEBUG_DIR", "."))
