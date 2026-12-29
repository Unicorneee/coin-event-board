"""거래소 이벤트 수집기의 시작점: python scripts/collect.py (iMac이 약 30분마다 실행).
어느 파일에 무엇이 있는지는 CLAUDE.md의 '파일 지도'를 본다."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

import analyze as AZ
import korea
import pick
import worth
from alerts import ensure_logos, notify
from base import BODIES_FILE, DATA, debug_dump, ev_id, EVENTS_FILE, GATE_NEED_FILE, KEEP_ENDED_DAYS, load_json, MAX_AI_ENRICH, MAX_DETAIL_FETCH, MAX_OLD_CHECK, NEW_WINDOW_DAYS, now_kst, OLD_WINDOW_DAYS, QUEUE_FILE, ROOT, save_json, SKIP_FILE, STATUS_FILE, today_str, url_key
from ex_gate import GATE_LISTING, GATE_PART, gate_source, GATE_STATE, src_gate
from ex_global import spotx_url, src_binance, src_binance_new, src_bitget, src_bitget_promo, src_bybit, src_bybit_launchpool, src_bybit_puzzle, src_bybit_splash, src_okx
from ex_korea import src_bithumb, src_coinone, src_digitalx, src_gopax, src_upbit
from ex_news import dedupe_news, src_news
from page import brief_detail, detail_text, fill_fields
from period import fill_period, given_period
from words import base_title, classify, CLOSED_RE, COIN_PROGRAM, DONE_WORDS, HARD_EXCLUDE, is_event, is_news_event, next_title, norm_title, OLD_CAT, REGION_RE, title_sim
from wrapup import ai_enrich, analyze, apply_notes, check_curated, close_registration, ended, gate_need, reader_run, stale, write_fetch_queue


SOURCES = {
    "binance": src_binance, "binance_new": src_binance_new, "bybit": src_bybit, "bybit_launchpool": src_bybit_launchpool, "bybit_splash": src_bybit_splash, "bybit_puzzle": src_bybit_puzzle, "bitget": src_bitget, "bitget_promo": src_bitget_promo, "gate": src_gate, "okx": src_okx,
    "upbit": src_upbit, "bithumb": src_bithumb, "coinone": src_coinone, "digitalx": src_digitalx, "gopax": src_gopax, "news": src_news,
}


def _saved():
    """저장된 이벤트를 불러와 지금 규칙으로 다시 거르고, 주소·제목 찾아보기 표를 만든다."""
    events = load_json(EVENTS_FILE, [])
    # 기존 자동 수집분도 현재 필터로 다시 거름 (수동 정리본은 유지)
    keep = lambda e: is_news_event(e["title"]) if str(e.get("src", "")).startswith("언론") else is_event(e["title"])
    events = [e for e in events if e.get("curated") or ((keep(e) or (e.get("api_ok") and not any(w in e["title"].lower() for w in HARD_EXCLUDE))) and not stale(e))]
    for e in events:  # 게이트 공지 상대주소 저장분 보정
        if e.get("url", "").startswith("/"):
            e["url"] = urllib.parse.urljoin("https://www.gate.com", e["url"])
        m = COIN_PROGRAM.match(e["title"])
        if m and e["ex"] == "bybit" and not e.get("curated") and "/trade/spot/" in e["url"] and "?ev=" not in e["url"]:
            e["url"] = spotx_url(e["url"], m[2], e.get("start") or "")  # 옛 저장분: 코인별 주소·번호로 전환
            e["id"] = ev_id(e["ex"], e["url"])
    curated_keys = {url_key(e["url"]) for e in events if e.get("curated")}
    events = [e for e in events if e.get("curated") or url_key(e["url"]) not in curated_keys]
    by_url = {}
    for e in events:
        by_url[e.get("url")] = e
        by_url.setdefault(url_key(e.get("url")), e)
    titles = {(e["ex"], norm_title(e["title"])) for e in events}
    skip = {k: v for k, v in load_json(SKIP_FILE, {}).items() if not re.search(r"이미 종료 v\d+$", v) or v.endswith(f"v{AZ.VERSION}")}  # 기간 규칙이 바뀌면 '이미 종료' 판정은 다시
    return events, by_url, titles, skip


def _gather(sources, events, by_url, titles, skip, status):
    """거래소 목록을 모두 읽는다. 이미 있는 공지는 값만 채우고 (새 공지, 기간을 확인할 오래된 공지)를 돌려준다."""
    fresh, late = [], []
    today = today_str()
    old_cutoff = (now_kst() - dt.timedelta(days=OLD_WINDOW_DAYS)).strftime("%Y-%m-%d")
    cutoff = (now_kst() - dt.timedelta(days=NEW_WINDOW_DAYS)).strftime("%Y-%m-%d")

    prev_status = load_json(STATUS_FILE, {})
    for name, fn in sources.items():
        if name == "news" and os.environ.get("RUNNER") == "imac":
            last = (prev_status.get("sources", {}).get("news") or {}).get("at", "")
            if last and last > (now_kst() - dt.timedelta(hours=3)).isoformat(timespec="seconds"):
                status["sources"][name] = {**prev_status["sources"]["news"], "skipped": "3시간마다 조회(429 방지)"}
                continue
        try:
            try:
                items = fn()
            except (requests.ConnectionError, requests.Timeout) as e:  # 인터넷이 순간 끊긴 경우 잠시 뒤 1회 재시도
                print(f"[{name}] 연결 끊김, 20초 뒤 재시도: {type(e).__name__}", file=sys.stderr)
                time.sleep(20)
                items = fn()
            if os.environ.get("DEBUG_DIR"):
                Path(os.environ["DEBUG_DIR"]).mkdir(parents=True, exist_ok=True)
                (Path(os.environ["DEBUG_DIR"]) / f"list-{name}.json").write_text(
                    json.dumps([{k: i.get(k) for k in ("title", "url", "posted", "end")} for i in items], ensure_ascii=False, indent=0), encoding="utf-8")
            for i in items:  # 거래소가 제목에 '종료'라고 적은 이벤트는 공지된 기간이 남아 있어도 끝난 것 (선착순 소진·조기 종료)
                old = by_url.get(i.get("url")) or by_url.get(url_key(i.get("url") or ""))
                if old and not ended(old) and CLOSED_RE.search(i.get("title") or ""):
                    old["closed"] = today
                    if not old.get("end") or old["end"] > today:
                        old["end"] = today
            for i in items:
                if i.get("api_event") or i.get("api_detail"):
                    i["api_ok"] = True
            items = [i for i in items if not any(w in (i.get("title") or "").lower() for w in HARD_EXCLUDE)]
            got = [i for i in items if i.get("url") and i.get("title") and (is_event(i["title"]) or (
                i.pop("api_event", False) and not REGION_RE.search(" " + i["title"].lower() + " ")
                and not any(w in i["title"].lower() for w in DONE_WORDS)))]
            status["sources"][name] = {"ok": True, "seen": len(items), "events": len(got), "at": now_kst().isoformat(timespec="seconds"),
                                       **({"out": [i["title"][:70] for i in items if i not in got and not CLOSED_RE.search(i["title"])][:12]} if name in ("digitalx", "upbit", "coinone") else {}),  # 이벤트가 아니라고 본 제목 (놓친 게 없는지 확인용)
                                       "hist": ((prev_status.get("sources", {}).get(name) or {}).get("hist") or [])[-47:] + [len(items)]}
        except Exception as e:  # noqa: BLE001
            pv = prev_status.get("sources", {}).get(name) or {}
            status["sources"][name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}", "fails": pv.get("fails", 0) + 1, "hist": pv.get("hist") or []}
            print(f"[{name}] 실패: {e}", file=sys.stderr)
            continue
        for i in got:
            key = (i["ex"], norm_title(i["title"]))
            old = by_url.get(i["url"]) or by_url.get(url_key(i["url"]))
            if old:  # 기존 항목: 비어 있던 기간만 채움
                if not old.get("curated"):
                    old["seen"] = today  # 거래소 목록에 아직 올라 있음
                for k in ("start", "end", "period"):
                    if i.get(k) and not old.get(k):
                        old[k] = i[k]
                if i.get("api_ok"):
                    old["api_ok"] = True
                if i.get("body") and not old.get("curated") and old.get("src") == "공식 API (Gate 공지)":
                    old["brief"] = i["body"][:4000]
                    given_period(old, i.get("chan"))
                elif (i.get("chan") or {}).get("exact"):
                    given_period(old, i["chan"])
                if i.get("api_detail") and not old.get("curated"):  # 공식 API 값은 매번 최신으로 (연장·시각·풀 현황)
                    for k in ("title", "start", "end", "period_kst", "period_basis", "reward", "eligibility", "how", "summary", "detail", "api_strategy"):
                        if i.get(k):
                            old[k] = i[k]
                continue
            if url_key(i["url"]) in skip:
                continue
            if i.get("api_event") and i.get("src", "").startswith("공식 API (Bybit") and any(
                    e["ex"] == i["ex"] and title_sim(e["title"], i["title"]) >= 0.6 for e in events):
                continue
            if key in titles or (i.get("end") and i["end"] < today):
                continue
            if i["posted"] < cutoff and not i.get("end"):  # 오래된 공지: 본문을 한 번만 읽어 아직 진행 중인지 확인 (연장된 이벤트·상시 혜택)
                if i["posted"] >= old_cutoff and i.get("src") == "공식 공지":
                    titles.add(key)
                    late.append(i)
                continue
            titles.add(key)
            fresh.append(i)
    return fresh, late


def _add_new(events, fresh, skip, budget, fetch_detail):
    """새 공지의 본문을 읽어 기간·보상·판정을 채우고 events에 넣는다. 이미 끝났거나 같은 캠페인이면 skip에 적는다."""
    today = today_str()
    for i in fresh:
        cat = classify(i["title"])
        ev = {"summary": "", "reward": "", "eligibility": "", "how": "", "rules": [], "detail": [],
              **i, "id": ev_id(i["ex"], i["url"]), "cat": i.get("cat") or cat, "addedAt": now_kst().isoformat(timespec="seconds"), "seen": today}  # seen이 없으면 오래된 상시 이벤트가 다음 회차에 지워졌다가 다시 들어오기를 되풀이함
        text, chan = ev.pop("body", ""), ev.pop("chan", None)
        if text and ev["src"] == "공식 API (Gate 공지)":
            text = ev["brief"] = text[:4000]
            first = text[:(GATE_PART.search(text) or re.search(r"$", text)).start()]
            fill_period(ev, first)
            given_period(ev, chan)
            fill_fields(ev, first)
            ev["reward"] = AZ.reward_of(ev["title"], text) or ev.get("reward", "")
            gate_source(ev, text)
            debug_dump(ev, text)
        elif text:  # 목록 API가 본문까지 준 경우 (고팍스) — 웹 페이지를 다시 읽지 않음
            fill_period(ev, text)
            fill_fields(ev, text)
            debug_dump(ev, text)
        elif budget["detail"] > 0 and not ev["src"].startswith("언론") and not ev.get("api_detail") and ev["src"] != "공식 API (Gate 공지)":
            budget["detail"] -= 1
            try:
                text = fetch_detail(ev["url"], ev["ex"])
                fill_period(ev, text)
                fill_fields(ev, text)
                debug_dump(ev, text)
                time.sleep(1)
            except Exception as e:  # noqa: BLE001
                print(f"  본문 읽기 실패 {ev['url']}: {e}", file=sys.stderr)
        if ev.get("api_detail") and not ev.get("period_basis"):
            ev["period_basis"] = "공식 API"
        if (chan or {}).get("exact"):
            given_period(ev, chan)
        ev["strategy"] = analyze(ev, text)
        if text and budget["ai"] > 0:
            ai = ai_enrich(ev, text)
            if ai:
                budget["ai"] -= 1
                for k in ("period", "start", "end", "reward", "eligibility", "how", "summary"):
                    if isinstance(ai.get(k), str) and ai[k].strip():
                        ev[k] = ai[k].strip()
                if isinstance(ai.get("title"), str) and ai["title"].strip():
                    ev["title_ko"] = ai["title"].strip()
                for k in ("rules", "detail"):
                    if isinstance(ai.get(k), list):
                        ev[k] = ai[k]
                if isinstance(ai.get("strategy"), dict):
                    ev["strategy"] = {**ai["strategy"], "auto": False, "ai": True, "at": now_kst().strftime("%Y-%m-%d %H:%M")}
        if ev.get("end") and ev["end"] < today:  # 이미 끝난 공지는 새로 올리지 않고, 매번 다시 읽지 않도록 기록
            skip[url_key(ev["url"])] = f"{today} 이미 종료 v{AZ.VERSION}"
            continue
        if ev.get("end") and any(e["ex"] == ev["ex"] and e.get("end") == ev["end"] and e.get("start") == ev.get("start") and e["url"] != ev["url"]
                                 and base_title(e["title"]) == base_title(ev["title"]) for e in events):
            skip[url_key(ev["url"])] = f"{today} 같은 캠페인의 다른 회차 공지 (기간 같음)"
            continue
        if not ev["summary"]:
            ev["summary"] = "자동 수집된 공지입니다. 조건·보상은 '원문 공지 열기'로 확인하세요."
        events.append(ev)


def _check_late(events, late, skip, budget, fetch_detail):
    """오래된 공지는 본문을 한 번만 읽어 아직 진행 중인 것만 넣는다."""
    today = today_str()
    for i in late[:MAX_OLD_CHECK]:
        if budget["detail"] <= 0:
            break
        ev = {"summary": "", "reward": "", "eligibility": "", "how": "", "rules": [], "detail": [],
              **i, "id": ev_id(i["ex"], i["url"]), "cat": classify(i["title"]), "addedAt": now_kst().isoformat(timespec="seconds"), "seen": today}
        text, chan = ev.pop("body", ""), ev.pop("chan", None)
        try:
            if not text:
                budget["detail"] -= 1
                text = fetch_detail(ev["url"], ev["ex"])
                time.sleep(1)
            fill_period(ev, text)
            fill_fields(ev, text)
            given_period(ev, chan)
        except Exception as e:  # noqa: BLE001
            print(f"  오래된 공지 확인 실패 {ev['url']}: {e}", file=sys.stderr)
            continue
        if (ev.get("end") or "") >= today or (ev.get("ongoing") and not ev.get("end")):
            debug_dump(ev, text)
            ev["strategy"] = analyze(ev, text)
            events.append(ev)
        else:
            skip[url_key(ev["url"])] = f"{today} 이미 종료 v{AZ.VERSION}" if ev.get("end") else f"{today} 오래된 공지 — 진행 중인지 확인 안 됨"


def _refill(events, budget, fetch_detail):
    """기간이 비었거나 규칙(VERSION)이 바뀐 기존 이벤트를 다시 읽는다."""
    today_kst = now_kst().strftime("%Y-%m-%d")
    known_bodies = load_json(BODIES_FILE, {})
    # 기간이 비어 있는 기존 자동 수집 이벤트: 본문을 다시 읽어 기간 보강 (이벤트당 최대 3회 시도)
    for ev in events:
        if ev.get("curated"):
            continue
        if ev.get("api_detail") or ev.get("src", "").startswith("언론") or ev.get("src") == "공식 API (Gate 공지)":
            brief = ""
            if ev.get("src") == "공식 API (Gate 공지)":  # 게이트 공지는 목록 요약(200자 안팎)이 유일한 원문
                brief = ev.get("brief") or ("" if (ev.get("summary") or "").startswith("자동 수집된 공지") else ev.get("summary") or "")
            grown = bool(brief) and ev.get("bkey") != hashlib.md5(brief.encode()).hexdigest()[:10] and ev.get("url") not in known_bodies  # 중문 요약·채널 글이 새로 붙음
            if ev.get("api_strategy") or (ev.get("strategy") or {}).get("v") != AZ.VERSION or (brief and not ev.get("nkey")) or grown:
                if brief and ev.get("url") not in known_bodies:
                    ev["reward"] = AZ.reward_of(ev["title"], brief)
                    gate_source(ev, brief)
                ev["strategy"] = analyze(ev, brief)
            continue
        if ev.get("end") and ev["end"] < today_kst:
            if (ev.get("strategy") or {}).get("v") != AZ.VERSION:
                ev["strategy"] = analyze(ev, "")
            continue
        if ev.get("end") and not ev.get("period_kst") and ev["end"] > (now_kst() + dt.timedelta(days=200)).strftime("%Y-%m-%d"):
            ev.pop("end", None); ev.pop("period", None); ev.pop("period_basis", None)
        need = (not ev.get("ongoing") and not ev.get("end")) or not ev.get("detail") or (ev.get("strategy") or {}).get("v") != AZ.VERSION \
            or not ev.get("period_kst")
        if not need or (ev.get("tries", 0) >= 4 and (ev.get("strategy") or {}).get("v") == AZ.VERSION):
            continue
        if budget["detail"] <= 0:
            continue  # 본문 읽기 한도 — 접속이 필요 없는 재분석(위쪽)은 계속 진행
        budget["detail"] -= 1
        ev["tries"] = ev.get("tries", 0) + 1
        try:
            text = fetch_detail(ev["url"], ev["ex"])
            if len((text or "").strip()) < 40:
                raise RuntimeError("본문이 비어 있음")  # 기존 값을 지우지 않도록 여기서 멈춤
            changed = (ev.get("strategy") or {}).get("v") != AZ.VERSION
            old = {k: ev.pop(k) for k in ("start", "end", "period", "period_kst", "period_basis", "ongoing") if k in ev} if changed or not ev.get("period_basis") else {}
            if changed:
                for k in ("reward", "eligibility", "how", "detail", "summary", "excerpt"):  # 규칙이 바뀌면 본문 해석도 새로
                    ev.pop(k, None)
            fill_period(ev, text)
            fill_fields(ev, text)
            if not ev.get("end") and not ev.get("ongoing"):  # 다시 읽어도 못 찾으면 예전 값 유지
                for k, v in old.items():
                    ev.setdefault(k, v)
            elif old.get("start") and not ev.get("start") and ev.get("end") == old.get("end"):  # 종료일은 같은데 본문에 시작일이 없으면 예전 기간 유지
                ev.update(old)
            if not (ev.get("strategy") or {}).get("ai"):
                ev["strategy"] = analyze(ev, text)
            debug_dump(ev, text)
            time.sleep(1)
        except Exception as e:  # noqa: BLE001
            print(f"  기간 보강 실패 {ev['url']}: {e}", file=sys.stderr)
            if ev["tries"] >= 4 and (ev.get("strategy") or {}).get("v") != AZ.VERSION and not (ev.get("strategy") or {}).get("ai"):
                ev["strategy"] = analyze(ev, "")  # 본문을 끝내 못 읽으면 남은 정보로 재분석 (매번 재시도하지 않도록)


def _apply_files(events):
    """유형을 다시 매기고, Claude가 채운 한글 제목(titles_ko.json)과 본문 요점(fetched_bodies.json)을 반영한다."""
    # 카테고리는 매 실행 제목으로 다시 매김 (분류 규칙이 바뀌어도 기존 이벤트에 반영). 수동본은 규칙이 '기타'면 기존 값 유지
    for e in events:
        c = classify(e.get("title", ""))
        if e.get("curated") and c == "기타":
            c = OLD_CAT.get(e.get("cat"), e.get("cat") or "기타")
        e["cat"] = c

    # 한글 제목 (Claude 예약 작업이 채움) — docs/data/titles_ko.json {url: 한글 제목}
    tko = load_json(DATA / "titles_ko.json", {})
    for e in events:
        if tko.get(e.get("url")) and not e.get("curated"):
            e["title_ko"] = tko[e["url"]]
    for e in events:  # 정리 전이라도 지난 회차가 있으면 한글 제목을 이어 쓴다
        if not e.get("curated") and not e.get("title_ko") and not re.search(r"[가-힣]", e.get("title", "")):
            ko = next_title(e["title"], [(x["title"], x["title_ko"]) for x in reversed(events) if x["ex"] == e["ex"] and x.get("title_ko")])
            if ko:
                e["title_ko"] = ko

    # 외부에서 읽어 온 본문(게이트 등 자동 접속이 막힌 공지) 반영 — docs/data/fetched_bodies.json {url: text}
    bodies = load_json(BODIES_FILE, {})
    body_mark = lambda b: hashlib.md5(f"{b}{AZ.VERSION}·2".encode()).hexdigest()[:10]  # 표시 방식을 바꾸면 끝 숫자를 올림
    for e in events:
        b = bodies.get(e.get("url"))
        if not b or e.get("curated") or e.get("body_src") == body_mark(b):
            continue
        for k in ("start", "end", "period", "period_kst", "period_basis", "reward", "eligibility", "how", "detail", "summary"):
            e.pop(k, None)
        fill_period(e, b)
        if e.get("period_kst") and e.get("period_basis", "").startswith("공지 원문"):
            e["period_basis"] = e["period_basis"].replace("공지 원문", "공지 원문 (Claude가 읽어 옴)")
        fill_fields(e, b)
        e["detail"] = brief_detail(e, b) or e.get("detail") or []
        e["strategy"] = analyze(e, b)
        e["body_src"] = body_mark(b)


def _settle_curated(events):
    """수동 정리본의 강력추천 여부를 규칙으로 판정하고, 같은 이벤트의 자동 수집분을 지운다."""
    # 수동 정리본은 직접 쓴 전략을 유지하되, 강력추천 여부만 같은 규칙으로 판정
    for e in events:
        if e.get("curated") and e.get("strategy"):
            txt = " ".join([e.get("summary", ""), e.get("reward", ""), e.get("eligibility", ""), e.get("how", "")] +
                           [" ".join(d.get("items", [])) for d in e.get("detail") or []])
            r = AZ.build_strategy(e, txt)
            e["strategy"]["must"] = r.get("must", False)
            own = [x for x in e["strategy"].get("reasons") or [] if not x.startswith("강력추천 기준 충족")]  # 지난 회차에 붙인 줄이 쌓이지 않게
            if r.get("must"):
                e["strategy"]["verdict"] = "강력추천"
                e["strategy"]["reasons"] = r["reasons"][:1] + own[:3]
            elif e["strategy"].get("reasons"):  # 조건에서 벗어나거나 끝나면 표시도 함께 내림
                e["strategy"]["reasons"] = own
                if e["strategy"].get("verdict") == "강력추천":
                    e["strategy"]["verdict"] = "추천"
        if e.get("src") == "공식 API (Gate 공지)" and GATE_LISTING.search(e.get("title", "")):
            e["excluded"] = "게이트 런치풀은 전용 API로 수집"

    # 수동 정리본과 같은 이벤트(제목 유사)는 자동 수집분을 지우고, 수동본에 없는 기간만 채움
    for c in [e for e in events if e.get("curated")]:
        for a in events:
            if a.get("curated") or a.get("excluded") or a["ex"] != c["ex"] or title_sim(a["title"], c["title"]) < 0.5:
                continue
            if c.get("end") and a.get("end") and abs((dt.date.fromisoformat(c["end"]) - dt.date.fromisoformat(a["end"])).days) > 1:
                continue  # 종료일이 다르면 다른 회차
            if c.get("end") and (a.get("posted") or "") > c["end"]:
                continue  # 끝난 뒤에 올라온 공지는 다음 회차
            for k in ("start", "end", "period_kst", "period_basis"):
                if a.get(k) and not c.get(k):
                    c[k] = a[k]
            a["excluded"] = True


def _drop_old(events, skip):
    """끝난 지 오래됐거나 중복인 이벤트를 빼고 skip.json에 적는다."""
    # 종료 후 오래된 항목 정리
    drop_before = (now_kst() - dt.timedelta(days=KEEP_ENDED_DAYS)).strftime("%Y-%m-%d")
    for e in events:
        if e.get("excluded") or (e.get("end") and e["end"] < drop_before):
            skip[url_key(e["url"])] = f"{now_kst():%Y-%m-%d} {e.get('excluded') if isinstance(e.get('excluded'), str) else '중복/종료'}"
    skip = {k: v for k, v in skip.items() if v[:10] >= (now_kst() - dt.timedelta(days=90)).strftime("%Y-%m-%d")}
    save_json(SKIP_FILE, skip)
    events = [e for e in events if (not e.get("end") or e["end"] >= drop_before) and not e.get("excluded")]
    return events


def _report(events, fresh, status, need):
    """로고·독자(Claude 정리) 기록·자동 점검(audit.py) 결과를 상태에 담는다."""
    events.sort(key=lambda e: (e.get("end") or "9999", e.get("posted") or ""))
    try:
        status["logos"] = ensure_logos()
    except Exception as e:  # noqa: BLE001
        status["logos"] = {"error": str(e)[:100]}
    try:  # iMac 로컬 AI(Ollama) 사용 가능 여부 점검 (번역 기능 준비용, 조회만 함)
        r = requests.get("http://localhost:11434/api/tags", timeout=3)
        status["ollama"] = [m.get("name") for m in r.json().get("models", [])]
    except Exception as e:  # noqa: BLE001
        status["ollama"] = f"없음: {type(e).__name__}"
    status["added"] = len(fresh)
    status["total"] = len(events)
    status["gate"] = {**GATE_STATE, "need": len(need)}
    status["reader"] = reader_run()
    status["rates"] = {k: v for k, v in load_json(DATA / "rates.json", {}).items() if k != "won"}  # 최소 금액을 셈한 시세의 시각과 출처
    m = re.search(r'BUILD="([^"]+)"', (ROOT / "docs" / "index.html").read_text(encoding="utf-8"))
    status["app"] = m[1] if m else ""  # 켜 둔 앱이 자기 버전과 다르면 스스로 새 화면을 받는다
    try:  # 자동 점검: 겉으로 성공했지만 내용이 틀린 경우를 잡아 상태에 남김
        import audit
        status["audit"] = audit.run(events, status, load_json(QUEUE_FILE, {}), now_kst().isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001
        status["audit"] = {"ok": False, "issues": [f"점검 오류: {type(e).__name__}: {str(e)[:100]}"]}


def collect(sources=SOURCES, fetch_detail=detail_text):
    """한 회차. 위 단계를 차례로 부르기만 한다 — 고칠 때는 해당 단계 함수만 보면 된다."""
    events, by_url, titles, skip = _saved()
    status = {"lastRun": now_kst().isoformat(timespec="seconds"), "runner": os.environ.get("RUNNER", "github"), "sources": {}}
    fresh, late = _gather(sources, events, by_url, titles, skip, status)
    budget = {"detail": MAX_DETAIL_FETCH, "ai": MAX_AI_ENRICH}  # 한 회차에 본문을 읽을 수 있는 횟수
    _add_new(events, fresh, skip, budget, fetch_detail)
    _check_late(events, late, skip, budget, fetch_detail)
    _refill(events, budget, fetch_detail)
    _apply_files(events)
    check_curated(events, fetch_detail)
    _settle_curated(events)
    dedupe_news(events)
    events = _drop_old(events, skip)
    for e in events:  # 본문을 다시 읽어 예전 기간이 돌아와도 '종료' 표시를 지킴
        if e.get("closed") and (not e.get("end") or e["end"] > e["closed"]):
            e["end"] = e["closed"]
    korea.mark(events)  # 한국에서 참여할 수 없는 이벤트 표시 — 아래 정리·대기열·알림·점검이 모두 이 표시를 본다
    apply_notes(events)
    close_registration(events)  # 정리본을 반영한 뒤에도 신청 마감이 우선
    pick.mark(events)
    write_fetch_queue(events)  # 제외 처리 뒤에 만들어야 제외된 공지가 대기열에 안 들어감
    need = gate_need(events)
    save_json(GATE_NEED_FILE, need)
    _report(events, fresh, status, need)
    save_json(EVENTS_FILE, events)
    save_json(STATUS_FILE, status)
    return events, fresh, status


if __name__ == "__main__":
    worth.refresh()  # 강력추천의 최소 금액을 셈할 원화 시세
    evs, fresh, st = collect()
    print(json.dumps(st, ensure_ascii=False, indent=1))
    notify(evs, fresh)
