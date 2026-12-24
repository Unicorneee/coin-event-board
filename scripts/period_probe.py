"""기간이 없는 게이트 이벤트를 채울 수 있는 공개 경로를 찾는 1회용 점검(임시). 응답은 debug 폴더에만 저장한다.

쓰는 곳: 게이트가 공개한 뉴스 도구(로그인·키 없음), 오데일리 등 언론의 공개 속보, 텔레그램 공개 페이지.
게이트 웹사이트(gate.com)는 열지 않는다.
"""
import concurrent.futures as cf
import json
import os
import time
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (coin-event-board personal use)", "Accept": "*/*"}
NEWS = "https://api.gatemcp.ai/mcp/news"
HANDLES = ["Gate", "Gate_zh", "GateDEX", "Gate_Launch"]
T0, LIMIT = time.time(), 300


class Mcp:
    """MCP(Streamable HTTP) 최소 클라이언트."""

    def __init__(self, url):
        self.url, self.h, self.i = url, {**UA, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}, 1
        self.hello = self.post("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "coin-event-board", "version": "1.0"}})
        self.post("notifications/initialized", None)

    def post(self, method, params):
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            self.i += 1
            body.update(id=self.i, params=params)
        r = requests.post(self.url, json=body, headers=self.h, timeout=70)
        if r.headers.get("Mcp-Session-Id"):
            self.h["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
        t = r.content.decode("utf-8", "replace")
        if "event-stream" in r.headers.get("Content-Type", ""):
            t = "\n".join(x[5:].strip() for x in t.splitlines() if x.startswith("data:"))
        return [r.status_code, t[:200000]]


def tool(name, args):
    if time.time() - T0 > LIMIT:
        return ["tool", name, args, 0, "시간 초과로 건너뜀"]
    try:
        s, t = Mcp(NEWS).post("tools/call", {"name": name, "arguments": args})
        return ["tool", name, args, s, t]
    except Exception as e:  # noqa: BLE001
        return ["tool", name, args, 0, f"{type(e).__name__}: {str(e)[:200]}"]


def page(url):
    if time.time() - T0 > LIMIT:
        return ["page", url, "", 0, "시간 초과로 건너뜀"]
    try:
        r = requests.get(url, headers=UA, timeout=25)
        return ["page", url, r.url, r.status_code, r.content.decode("utf-8", "replace")[:900000]]
    except Exception as e:  # noqa: BLE001
        return ["page", url, "", 0, f"{type(e).__name__}: {str(e)[:200]}"]


def run(debug_dir, items):
    jobs = []
    with cf.ThreadPoolExecutor(6) as ex:
        for u in ["https://www.odaily.news/zh-CN/search?keywords=Gate", "https://www.odaily.news/zh-CN/search?keywords=Gate&page=2", "https://www.odaily.news/zh-CN/newsflash/550747",
                  "https://rss.odaily.news/rss/newsflash", "https://www.odaily.news/zh-CN/newsflash", "https://www.odaily.news/zh-CN/activity",
                  "https://www.chaincatcher.com/rss/clist", "https://www.chaincatcher.com/news", "https://www.techflowpost.com/rss.aspx",
                  "https://api.jinse.cn/noah/v2/lives?limit=100&reading=false&source=web&flag=down&id=0&category=0",
                  *[f"https://www.odaily.news/zh-CN/activity/{i}" for i in range(3144, 3164)],
                  *[f"https://t.me/s/{c}" for c in ("Gate_zh", "Gate_Launch", "GateLaunch", "GateDEX", "GateWeb3", "GateCard", "Gate_Korea", "GateKorea", "GateETF", "GateCopyTrading", "GateStocks")]]:
            jobs.append(ex.submit(page, u))
        for u in ("/rewards/activity/activity-type", "/rewards/activity/activity-list?recommend_type=hot&page=1&page_size=20", "/rewards/activity/my-activity-entry", "/rewards/getUserIdentity",
                  "/launch/candydrop/activity-list", "/launch/project-list"):  # 공식 이벤트 목록(시작·종료 시각 포함)이 실제로 열려 있는지: 키 없이 부르면 '키가 필요하다'는 응답이 와야 정상
            for host in ("https://api.gateio.ws/api/v4", "https://fx-api.gateio.ws/api/v4"):
                jobs.append(ex.submit(page, host + u))
        for no, en, zh in items:
            q = (f'Find the official Gate exchange post about the campaign "{en}" (Chinese title: "{zh}"). Quote the exact campaign period (活动时间: start and end date, time and time zone) '
                 "as written in the post text or in the poster image, and the minimum requirement and reward per user. If no post states the period, answer NOT FOUND.")
            jobs.append(ex.submit(tool, "news_feed_search_x", {"query": q, "days": 6, "allowed_handles": HANDLES, "enable_image_understanding": True, "lang": "en"}))
            jobs.append(ex.submit(tool, "news_feed_search_ugc", {"query": en, "platform": "all", "quality_tier": "all", "time_range": "7d", "limit": 10}))
            jobs.append(ex.submit(tool, "news_feed_search_ugc", {"query": "Gate " + zh, "platform": "all", "quality_tier": "all", "time_range": "7d", "limit": 10}))
            jobs.append(ex.submit(tool, "news_feed_web_search", {"query": f"Gate 官方公告《{zh}》的活动时间（开始与结束，UTC+8）、参与门槛和奖励是什么？", "mode": "analysis", "time_range": "7d", "lang": "zh", "limit": 10}))
        out = [j.result() for j in jobs]
    for u in ("https://api.gatemcp.ai/mcp/docs", "https://api.gatemcp.ai/mcp/info"):  # 게이트 문서 도구가 공지 본문을 주는지
        try:
            m = Mcp(u)
            out += [["mcp", u, "hello", *m.hello], ["mcp", u, "tools", *m.post("tools/list", {})]]
        except Exception as e:  # noqa: BLE001
            out.append(["mcp", u, "", 0, f"{type(e).__name__}: {str(e)[:200]}"])
    out.append(["time", round(time.time() - T0), "", 0, ""])
    Path(debug_dir, "period-probe.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


def main():
    data = Path(__file__).resolve().parents[1] / "docs" / "data"
    rows = json.loads((data / "events.json").read_text(encoding="utf-8"))
    cn = json.loads((data / "gate_extra.json").read_text(encoding="utf-8")).get("cn", {})
    items = []
    for e in rows:
        if e["ex"] == "gate" and not (e.get("end") or e.get("ongoing")):
            no = e["url"].rsplit("/", 1)[-1]
            items.append((no, e["title"], (cn.get(no) or e["title"]).split(" — ")[0]))
    run(os.environ.get("DEBUG_DIR", "."), items)


if __name__ == "__main__":
    main()
