"""게이트 목록: 공식 API, 공식 채널(gate_channel.py), 뉴스 속보(gate_news.py)를 한 공지로 묶는다."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

import requests
from bs4 import BeautifulSoup

import analyze as AZ
from base import _num, DATA, http_get, item, load_json, ms_to_date, ms_to_kst, now_kst, save_json, TIMEOUT, UA, walk
from words import is_event
from wrapup import note_key


def _gate_launchpool_detail(it, raw):
    pools = raw.get("reward_pools") or []
    lines, elig = [], []
    for p in pools:
        lines.append(f"{p.get('coin')} 예치 풀 — 연 {p.get('rate_year')}% · 1인 최대 {_num(p.get('personal_max_amount'))} {p.get('coin')}")
        cfg = p.get("transaction_config") or []
        if cfg:
            elig.append(f"{p.get('coin')} 풀: 최근 거래량 {_num(cfg[0].get('transaction_amount'))} USDT 이상이면 최대 {_num(cfg[0].get('mortgage_limit'))}까지 예치")
    it["reward"] = f"총 {_num(raw.get('total_amount'))} {raw.get('name')} (예치 비례 배분)"
    it["eligibility"] = " / ".join(elig) or "거래량 조건 없음 (공식 API 기준)"
    it["how"] = "게이트 Launchpool 페이지에서 원하는 풀에 예치"
    it["summary"] = f"{raw.get('name')} Launchpool — {raw.get('days', '')}일간 예치하면 {raw.get('name')} 보상을 시간 단위로 나눠 받는 이벤트."
    it["detail"] = [{"h": "예치 풀 (공식 API 실시간)", "items": lines}] + ([{"h": "대상·예치 한도", "items": elig}] if elig else [])
    it["cat"] = "런치풀"
    it["api_detail"] = True
    it["api_strategy"] = AZ.pool_strategy(raw.get("name") or "", [
        {"coin": str(p.get("coin")), "apr": float(p.get("rate_year") or 0), "need": float(((p.get("transaction_config") or [{}])[0]).get("transaction_amount") or 0)} for p in pools])
    it["api_strategy"]["risks"].append("해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인")


GATE_LISTING = re.compile(r"launchpool project|(?:to list |initial listing)(?!.*(?:candydrop|hodler|airdrop))", re.I)  # 상장만 알리는 공지·런치풀(전용 API로 수집)
GATE_STATE = {}  # 이번 실행의 게이트 보충 자료 상태 (자동 점검용)
GATE_PART = re.compile(r"\n\[(?:중문 요약|(?:공식 채널|언론 보도) \d\d-\d\d)\] ")


def _gate_ann_items(data, extra=None):
    """공지 목록 → 이벤트 후보. 본문(body) = 영문 요약 + 중문 요약 + 공식 채널 글 + 공식 발표를 인용한 속보 (공지 번호로 합침)."""
    import gate_channel as G
    import gate_news as GN
    out, extra = [], extra or {}
    for raw in walk(data):
        if not isinstance(raw, dict):
            continue
        t = raw.get("title") or raw.get("name")
        aid = raw.get("id") or raw.get("article_id")
        url = raw.get("url") or raw.get("link") or (f"/announcements/article/{aid}" if aid else "")
        url = urllib.parse.urljoin("https://www.gate.com", url) if url else ""
        if not t or not url or not isinstance(t, str) or GATE_LISTING.search(t):
            continue
        ts = raw.get("release_time") or raw.get("publish_time") or raw.get("created_at") or raw.get("time") or ""
        posted = ms_to_date(int(ts) * (1000 if int(ts) < 10**11 else 1)) if str(ts).isdigit() else str(ts)[:10]
        it = item("gate", t, url, posted, src="공식 API (Gate 공지)")
        body = raw.get("content") or raw.get("body") or raw.get("brief") or raw.get("summary") or ""
        body = (BeautifulSoup(body, "html.parser").get_text(" ", strip=True) if "<" in str(body) else str(body).strip())[:20000]
        cn, posts, news = (extra.get("cn") or {}).get(str(aid)), (extra.get("posts") or {}).get(str(aid)) or [], (extra.get("news") or {}).get(str(aid)) or []
        if cn:
            body += "\n[중문 요약] " + cn
        for p in posts:
            body += f"\n[공식 채널 {p['at'][5:10]}] " + re.sub(r"\s*\n\s*", " / ", p["text"])
        for n in news:
            body += f"\n[{'공식 채널' if n.get('ch') else '언론 보도'} {n['at'][5:10]}] {n['title']} — {n['text']}"
        if len(body) > 80:
            it["body"] = body
        per = next((x for x in map(G.period, posts) if x), None) or next((x for x in map(GN.period_of, news) if x), None)
        if per:
            it["chan"] = per
        out.append(it)
    return out


def _gate_list(lang: str, page: int) -> list:
    """게이트 공식 공지 목록 (POST /ann/list_article, 키 불필요). 제목과 200자 요약까지만 준다."""
    r = requests.post("https://api.gateio.ws/api/v4/ann/list_article", timeout=TIMEOUT, headers={**UA, "Accept": "application/json", "Content-Type": "application/json"},
                      json={"page": str(page), "size": "50", "lang": lang, "pinned": 0})
    r.raise_for_status()
    return [a for a in walk(r.json()) if a.get("id") and a.get("title")]


def _gate_extra(rows: list, errs: list) -> dict:
    """공지 번호별 보충 자료 {cn: 중문 요약, posts: 공식 채널 글, news: 속보}. 한 번 붙은 글은 저장해 두어 접속이 끊겨도 내용이 바뀌지 않는다."""
    import gate_channel as G
    import gate_news as GN
    path = DATA / "gate_extra.json"
    st = {"last": 0, "cn": {}, "posts": {}, "news": {}, "wait": [], **load_json(path, {})}
    want = {str(a["id"]) for a in rows if is_event(a["title"]) and not GATE_LISTING.search(a["title"])}
    try:
        for page in (1, 2):
            for a in _gate_list("cn", page):
                if str(a["id"]) in want and len(a.get("brief") or "") > 20:
                    st["cn"].setdefault(str(a["id"]), re.sub(r"\s+", " ", f"{a['title']} — {a['brief']}").strip())  # 중문 제목에만 있는 조건(당첨률·인원)도 있음
            time.sleep(0.5)
    except Exception as e:  # noqa: BLE001
        errs.append(f"중문 요약 {type(e).__name__}: {str(e)[:80]}")
    try:
        new = G.fetch(http_get, st["last"])
        posts = [p for p in st["wait"] if not any(q["id"] == p["id"] for q in new)] + new
        hit = G.match(posts, [{"id": a["id"], "title": a["title"], "posted": str(a.get("release_time") or "")[:10]} for a in rows if a.get("release_time")])
        used = set()
        for nid, ps in hit.items():
            used |= {p["id"] for p in ps}
            if nid in want:
                st["posts"][nid] = G.keep(st["posts"].get(nid) or [], ps)
        cut = (now_kst() - dt.timedelta(days=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        st["wait"] = [p for p in posts if p["id"] not in used and p["at"] >= cut]  # 공지보다 글이 먼저 올라온 경우를 위해 이틀 보관
        st["last"] = max([st["last"]] + [p["id"] for p in posts])
        st["at"] = now_kst().isoformat(timespec="seconds")
    except Exception as e:  # noqa: BLE001
        errs.append(f"공식 채널 {type(e).__name__}: {str(e)[:80]}")
    day = lambda a: str(a.get("release_time") or "")[:10]
    ann = [{"id": a["id"], "title": a["title"] + " " + (a.get("brief") or ""), "cn": st["cn"].get(str(a["id"]), ""), "posted": day(a)} for a in rows if day(a)]
    # 중문 공식 채널: 기간이 적힌 글만 쓴다 (나머지는 홍보 글)
    try:
        new = G.fetch(http_get, st.get("zlast", 0), 12 if st.get("zlast") else 4, G.URL_ZH)
        posts = [p for p in st.get("zwait") or []] + [x for x in map(GN.from_post, new) if GN.period_of(x)]
        hit, used = GN.match(posts, ann), set()
        for nid, xs in hit.items():
            used |= {x["id"] for x in xs}
            if nid in want:
                st["news"][nid] = GN.keep(st["news"].get(nid) or [], xs)
        cut = (now_kst() - dt.timedelta(days=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        st["zwait"] = [x for x in posts if x["id"] not in used and x["at"] >= cut]
        st["zlast"] = max([st.get("zlast", 0)] + [p["id"] for p in new])
    except Exception as e:  # noqa: BLE001
        errs.append(f"공식 채널(중문) {type(e).__name__}: {str(e)[:80]}")
    # 속보: 공식 자료에 기간이 없는 최근 공지가 있을 때만, 50분에 한 번
    recent = (now_kst() - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    need = [a for a in rows if str(a["id"]) in want and day(a) >= recent and not any(map(G.period, st["posts"].get(str(a["id"])) or []))
            and not any(map(GN.period_of, st["news"].get(str(a["id"])) or []))]
    if need and (st.get("news_at") or "") < (now_kst() - dt.timedelta(minutes=50)).isoformat(timespec="seconds"):
        try:
            arts = GN.fetch(requests.post, (now_kst() - dt.timedelta(days=8)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"))
            hit = GN.match(arts, ann)
            for nid, xs in hit.items():
                if nid in want:
                    st["news"][nid] = GN.keep(st["news"].get(nid) or [], xs)
            st["news_at"] = now_kst().isoformat(timespec="seconds")
        except Exception as e:  # noqa: BLE001
            errs.append(f"속보 {type(e).__name__}: {str(e)[:80]}")
    floor = max([int(a["id"]) for a in rows] or [0]) - 900  # 오래된 공지 자료는 정리
    for k in ("cn", "posts", "news"):
        st[k] = {i: v for i, v in st[k].items() if int(i) >= floor}
    save_json(path, st)
    GATE_STATE.update(channel_at=st.get("at", ""), linked=len(st["posts"]), news_at=st.get("news_at", ""), news=len(st["news"]),
                      errors=[x for x in errs if x.startswith(("중문", "공식 채널", "속보"))][:3])
    return st


def src_gate():
    """게이트: 공식 API(런치풀·공지 목록) + 공식 텔레그램 채널 글. 웹 공지 페이지는 프로그램 접속이 막혀 있어(403) 열지 않는다."""
    out, errs = [], []
    dbg = os.environ.get("DEBUG_DIR")
    base = "https://api.gateio.ws/api/v4"
    # 1) 런치풀 (응답 구조 확인됨)
    try:
        data = http_get(base + "/launch/project-list", headers={"Accept": "application/json"}).json()
        if dbg:
            Path(dbg).mkdir(parents=True, exist_ok=True)
            (Path(dbg) / "gate-launchpool.json").write_text(json.dumps(data, ensure_ascii=False)[:30000], encoding="utf-8")
        for raw in (data if isinstance(data, list) else walk(data)):
            if not isinstance(raw, dict) or not raw.get("name") or "reward_pools" not in raw:
                continue
            st, en = raw.get("start_timest", ""), raw.get("end_timest", "")
            ms = lambda v: int(v) * (1000 if int(v) < 10**11 else 1) if str(v).isdigit() else None
            s_, e_ = ms_to_date(ms(st)) if ms(st) else "", ms_to_date(ms(en)) if ms(en) else ""
            coins = "·".join(str(p.get("coin")) for p in raw.get("reward_pools") or [])
            it = item("gate", f"Launchpool: {raw['name']} 받기 — {coins} 예치", f"https://www.gate.com/launchpool?pid={raw.get('pid')}",
                      s_, s_, e_, src="공식 API (Gate Launchpool)", period=f"{s_} ~ {e_}")
            if ms(st) and ms(en):
                it["period_kst"] = f"{ms_to_kst(ms(st))} ~ {ms_to_kst(ms(en))} (KST)"
                it["period_basis"] = "공식 API (시각 포함)"
            _gate_launchpool_detail(it, raw)
            it["api_event"] = True
            out.append(it)
    except Exception as e:  # noqa: BLE001
        errs.append(f"launchpool {type(e).__name__}: {str(e)[:90]}")
    # 2) 공지 목록 100건 + 중문 요약 + 공식 텔레그램 채널 글. 셋 다 로그인·키·승인이 필요 없다.
    #    (캔디드롭·HODLer 목록 API는 회원 키가 있어야 응답: 2026-12-24 "Missing required header: KEY" 재확인)
    rows = []
    for page in (1, 2):
        try:
            rows += _gate_list("en", page)
        except Exception as e:  # noqa: BLE001
            errs.append(f"공지 {page}쪽 {type(e).__name__}: {str(e)[:90]}")
            break
    if rows:
        out += _gate_ann_items(rows, _gate_extra(rows, errs))
    else:
        errs.append("ann: 항목 0")
    if dbg:
        Path(dbg).mkdir(parents=True, exist_ok=True)
        (Path(dbg) / "gate-errors.txt").write_text("\n".join(errs), encoding="utf-8")
    if out:
        return out
    raise RuntimeError("Gate 실패 — " + " | ".join(errs)[:300])


def gate_source(ev: dict, brief: str) -> None:
    """게이트 공지: 처음엔 요약뿐이다가 나중에 중문 요약·채널 글이 붙는다. 앞 단계에서 쓴 정리본도 '보충 대기'로 계속 보여 주도록 지문을 남긴다."""
    cuts = [m.start() for m in GATE_PART.finditer(brief)]
    ev["nkey_prev"] = [k for k in (note_key(ev.get("title", ""), brief[:c]) for c in cuts) if k]
    ev["bkey"] = hashlib.md5(brief.encode()).hexdigest()[:10]
