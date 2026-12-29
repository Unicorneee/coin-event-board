"""마무리: 규칙 판정(analyze), Claude 정리본 반영(apply_notes), 정리 대기열(write_fetch_queue), 수동 정리본 확인(check_curated)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys

import requests

import analyze as AZ
from base import BODIES_FILE, DATA, debug_dump, GATE_NO_PERIOD_DAYS, KST, load_json, NEW_WINDOW_DAYS, now_kst, QUEUE_FILE, ROOT, save_json, today_str
from period import extract_period


def reader_run(line: str | None = None) -> dict:
    """마지막 '공지 정리' 실행 기록. 예약 작업이 커밋 제목에 남긴 건수·게이트 본문·그 밖의 웹 열람·승인 요청 횟수를 읽는다(기록이 없으면 그 값은 뺌)."""
    if line is None:
        try:
            line = subprocess.run(["git", "log", "-1", "--grep=^data(claude)", "--format=%cI|%s"], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return {}
    at, _, text = line.partition("|")
    try:
        out = {"at": dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(KST).isoformat(timespec="seconds")}
    except ValueError:
        return {}
    for key, pat in (("n", r"정리 (\d+)건"), ("gate", r"게이트 본문 (\d+)건"), ("web", r"웹 (\d+)회"), ("ask", r"승인 (\d+)회")):
        m = re.search(pat, text)
        if m:
            out[key] = int(m[1])
    return out


# ─────────────────────────────── AI 보강 (선택) ───────────────────────────────
AI_MODEL = os.environ.get("AI_MODEL", "claude-haiku-5-5")


def ai_enrich(ev: dict, text: str) -> dict | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not text:
        return None
    prompt = (
        "아래는 암호화폐 거래소 이벤트 공지 본문이다. 공지에 있는 사실만 써서 JSON 하나로 답하라. 없는 값은 빈 문자열.\n"
        '{"title":"한국어 제목","period":"기간(KST로 환산, 한 줄)","start":"YYYY-MM-DD","end":"YYYY-MM-DD",'
        '"reward":"보상 한 줄","eligibility":"대상 한 줄","how":"참여 방법 한 줄","summary":"2~3문장 요약",'
        '"rules":["핵심 유의사항"],"detail":[{"h":"소제목","items":["공지 수치·조건을 항목별로"]}],'
        '"strategy":{"verdict":"추천|선택|소액만|비추천","summary":"한 줄 결론","steps":["실행 순서"],'
        '"capital":"필요 자본·수수료 비용 vs 기대 보상(숫자)","risks":["리스크"]}}\n'
        "전략은 한국 거주 개인투자자 관점(수수료 대비 보상, 선착순, 국내 경품 제세공과금 22%, 해외 거래소의 한국 거주자 참여 가능 여부).\n\n"
        f"거래소: {ev['ex']}\n제목: {ev['title']}\nURL: {ev['url']}\n본문:\n{text[:12000]}"
    )
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=90, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": AI_MODEL, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        txt = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        m = re.search(r"\{.*\}", txt, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:  # noqa: BLE001 — 보강 실패는 무시하고 템플릿 유지
        print(f"  AI 보강 실패: {e}", file=sys.stderr)
        return None


note_text, note_key = AZ.note_text, AZ.note_key


def set_note_source(ev: dict, text: str) -> None:
    """이 이벤트를 정리할 때 쓸 원문 발췌와 그 지문(key)을 남긴다. 정리본이 이미 있으면 발췌는 저장하지 않는다."""
    t = note_text(ev.get("title", ""), text) if text else ""
    rd = AZ.reg_deadline(text) if text else None
    if rd:
        ev["reg_end"] = rd.isoformat()
    if len(t) >= 60:
        if not AZ.same_source(ev.get("title", ""), text, ev.get("nkey") or ""):  # 띄어쓰기만 바뀐 경우에는 이전 지문을 그대로 둠
            ev["nkey"] = note_key(ev.get("title", ""), text)
        ev["ntext"] = t


def analyze(ev: dict, text: str) -> dict:
    """규칙으로 만든 초안. 화면에는 원문을 읽고 쓴 정리본(notes.json)이 있으면 그것이 우선한다."""
    if ev.get("api_strategy"):
        over = bool(ev.get("end") and ev["end"] < today_str())
        return {**ev["api_strategy"], **({"verdict": "종료", "summary": "이미 종료된 이벤트"} if over else {}), "must": False, "auto": True, "rule": True, "api": True,
                "v": AZ.VERSION, "at": now_kst().strftime("%Y-%m-%d %H:%M")}
    set_note_source(ev, text)
    return AZ.build_strategy(ev, text)


def needs_note(e: dict) -> bool:
    return not (e.get("curated") or e.get("api_strategy") or (e.get("strategy") or {}).get("ai")) and bool(e.get("nkey"))


OFFICIAL = re.compile(r"^https://(?:www\.)?(?:upbit\.com|binance\.com|announcements\.bybit\.com|digitalx\.miraeasset\.com|coinone\.co\.kr|feed\.bithumb\.com|bitget\.com|okx\.com)/")


def check_curated(events: list, fetch_detail, limit: int = 6) -> None:
    """직접 정리한 이벤트도 하루 한 번 원문을 다시 읽어, 종료일이 바뀌었거나 신청이 마감됐는지 확인한다."""
    now, today = now_kst(), now_kst().date()
    old = (now - dt.timedelta(hours=20)).isoformat(timespec="seconds")
    for e in events:
        if limit <= 0:
            break
        if not e.get("curated") or not OFFICIAL.match(e.get("url") or "") or (e.get("end") and e["end"] < today_str()) or (e.get("checked") or "") > old:
            continue
        limit -= 1
        try:
            text = fetch_detail(e["url"], e["ex"])
            if len((text or "").strip()) < 80:
                raise RuntimeError("본문이 비어 있음")
        except Exception as x:  # noqa: BLE001
            print(f"  직접 정리본 대조 실패 {e['url']}: {x}", file=sys.stderr)
            if "본문이 비어 있음" in str(x):  # 화면을 프로그램으로 읽을 수 없는 곳(디지털엑스): 하루 한 번만 시도하고 '대조 안 됨'으로 둠
                e["checked"], e["check"] = now.isoformat(timespec="seconds"), ""
            continue
        debug_dump(e, text)
        e["checked"], msg = now.isoformat(timespec="seconds"), []
        t = AZ.extract_times(AZ.clean_body(text, ""))
        end = t[1].date() if t else None
        if not end:
            x = extract_period(AZ.clean_body(text, ""), posted=e.get("start") or e.get("posted"))[1]
            end = dt.date.fromisoformat(x) if x else None
        if end and e.get("end") and abs((end - dt.date.fromisoformat(e["end"])).days) > 1:
            msg.append(f"종료일이 원문({end})과 다름")
        rd = AZ.reg_deadline(text)
        if rd and rd < today and (e.get("strategy") or {}).get("verdict") != "신청 마감":
            e["strategy"] = {**(e.get("strategy") or {}), "verdict": "신청 마감", "must": False, "summary": f"참여 신청이 {rd:%m-%d}에 마감됨 — 이미 신청한 사람만 남은 과제 진행"}
        if AZ.KOREA_OUT.search(re.sub(r"\s+", " ", text)) and (e.get("strategy") or {}).get("verdict") != "비추천":
            msg.append("원문이 한국 이용자를 제외함")
        e["check"] = " / ".join(msg) or "ok"


def apply_notes(events: list) -> None:
    """원문을 읽고 쓴 정리본을 반영. 원문이 바뀌면(nkey 불일치) 다시 정리 대기열에 넣고, 그동안은 규칙 초안보다 정확한 이전 정리본을 계속 보여 준다."""
    notes = load_json(DATA / "notes.json", {})
    for e in events:
        st = e.get("strategy") or {}
        for k in ("vtext",):
            e.pop(k, None)
        st.pop("verified", None)
        if not needs_note(e):
            continue
        n = notes.get(e["id"])
        if e.get("kr") and not n:
            continue  # 한국에서 참여할 수 없는 이벤트는 새로 정리하지 않음
        more = bool(n) and n.get("key") != e["nkey"] and not e.get("kr")  # 원문에 내용이 더 붙었거나 바뀜: 이전 정리본을 보여 주면서 다시 정리 대기
        changed = more and n.get("key") not in (e.get("nkey_prev") or [])
        if not n or (changed and n["verdict"] != "비추천" and AZ.KOREA_OUT.search(e.get("ntext") or "")):  # 바뀐 원문이 한국을 제외하면 초안(비추천)을 씀
            st["note"] = "wait"
            e.setdefault("wait_from", now_kst().isoformat(timespec="seconds"))
            continue
        if more:
            e.setdefault("wait_from", now_kst().isoformat(timespec="seconds"))
        else:
            e.pop("ntext", None)
            e.pop("wait_from", None)
        e["title_ko"], e["reward"], e["eligibility"], e["how"] = n["title"], n["reward"], n["who"], n["how"]
        if n.get("period") and not e.get("end"):  # 규칙이 못 읽은 기간을 원문을 읽고 채움
            a, b = n["period"].split(" ~ ")
            e.update(start=a[:10], end=b[:10], period_kst=n["period"] + (" (KST)" if ":" in b else " (공지에 시각 표기 없음)"), period_basis="공지 원문 (읽고 확인)")
            e.pop("ongoing", None)
        if st.get("verdict") in ("종료", "신청 마감"):
            continue  # 끝난 이벤트는 종료 표시를 유지
        must = bool(n.get("must")) and not changed  # 바뀐 원문을 다시 읽기 전에는 강력추천으로 두지 않음
        e["strategy"] = {"verdict": "강력추천" if must else n["verdict"], "must": must, "summary": n["summary"], "steps": [x.strip() for x in re.split(r"\s*→\s*|\s*\|\s*", n["how"]) if x.strip()],
                         "capital": n["capital"], "reasons": n["why"],
                         "risks": n["risks"] + (["해외 거래소 — 한국 이용자 참여 가능 여부는 이벤트 화면에서 확인"] if e.get("ex") in AZ.FOREIGN and n["verdict"] != "비추천" else []), "auto": False, "rule": False, "note": "more" if more else "ok",
                         "v": st.get("v"), "at": n.get("at", "")}


def close_registration(events: list) -> None:
    """신청 마감일이 지나면 이벤트가 진행 중이어도 '신청 마감'으로 바꾼다 (매 실행 확인)."""
    for e in events:
        st = e.get("strategy") or {}
        if e.get("reg_end") and e["reg_end"] < today_str() and st.get("verdict") not in ("종료", "신청 마감", "비추천") and not (e.get("end") and e["end"] <= e["reg_end"]):
            e["strategy"] = {**st, "verdict": "신청 마감", "must": False, "summary": f"참여 신청이 {e['reg_end'][5:]}에 마감됨 — 이미 신청한 사람만 남은 과제 진행"}


def ended(e: dict) -> bool:
    """지금 끝난 이벤트인지. 종료 시각이 적혀 있으면 시각까지 보고, 거래소가 종료로 표시했으면(closed) 끝난 것으로 본다."""
    return bool(e.get("closed")) or over_soon(e, 0)


def over_soon(e: dict, hours: int = 3) -> bool:
    """이미 끝났거나 몇 시간 안에 끝나는 이벤트 (정리해도 쓸 시간이 없음)."""
    m = re.search(r"~ (20\d\d-\d\d-\d\d \d\d:\d\d)", e.get("period_kst") or "")
    if not m:
        return bool(e.get("end") and e["end"] < today_str())
    return dt.datetime.strptime(m[1], "%Y-%m-%d %H:%M").replace(tzinfo=KST) < now_kst() + dt.timedelta(hours=hours)


strip_links = AZ.strip_links


def write_fetch_queue(events: list) -> None:
    """예약 작업이 처리할 목록: 원문을 읽고 정리할 공지(notes)와 한글 제목이 없는 공지(titles). 웹 접속은 필요 없다."""
    today = today_str()
    tko = load_json(DATA / "titles_ko.json", {})
    live = [e for e in events if not e.get("curated") and not e.get("kr") and not (e.get("end") and e["end"] < today)]
    wait = [e for e in live if (e.get("strategy") or {}).get("note") in ("wait", "more") and e.get("ntext") and not over_soon(e)]
    order = {"강력추천": 0, "추천": 1}
    wait.sort(key=lambda e: (e["strategy"]["note"] == "more", order.get(e["strategy"].get("verdict"), 2), e.get("addedAt") or ""))
    ids = {e["id"] for e in wait}
    need_title = [e for e in live if e["id"] not in ids and not re.search(r"[가-힣]", e.get("title_ko") or e.get("title", "")) and e.get("url") not in tko]
    save_json(QUEUE_FILE, {"at": now_kst().isoformat(timespec="seconds"),
                           "notes": [{"id": e["id"], "key": e["nkey"], "title": e["title"], "ex": e["ex"], "cat": e.get("cat"),
                                      "period": e.get("period_kst") or e.get("period") or "", "text": strip_links(e["ntext"])} for e in wait[:40]],
                           "titles": [{"url": e["url"], "title": e["title"]} for e in need_title[:40]]})


def gate_need(events: list, limit: int = 12) -> list:
    """게이트는 공지 목록 API가 200자 요약만 주므로, 본문(기간·조건)은 공지 정리 작업이 따로 읽어 fetched_bodies.json에 넣는다.
    아직 본문이 없는 진행 중 공지 번호 — 기간조차 모르는 것 먼저, 그다음 새 공지부터."""
    bodies, today, out = load_json(BODIES_FILE, {}), today_str(), []
    for e in events:
        m = re.search(r"/announcements/article/(\d+)$", e.get("url") or "")
        if not m or e.get("src") != "공식 API (Gate 공지)" or e.get("curated") or e.get("kr") or e.get("excluded") or e["url"] in bodies or (e.get("end") and e["end"] < today) or over_soon(e):
            continue
        out.append((bool(e.get("end") or e.get("ongoing")), -int(m[1])))
    return [-n for _, n in sorted(out)][:limit]


def stale(e: dict) -> bool:
    """종료일을 모르는 이벤트를 언제까지 둘지. 게이트 공지는 기간이 공개되지 않는 경우가 있어 더 짧게 둔다."""
    if e.get("end"):
        return False
    ago = lambda d: (now_kst() - dt.timedelta(days=d)).strftime("%Y-%m-%d")
    if e.get("ongoing") and (e.get("seen") or "") >= ago(10):
        return False  # '별도 공지 시까지'이고 거래소 목록에 아직 있음
    if e.get("src") == "공식 API (Gate 공지)" and not e.get("ongoing"):
        h = re.search(r"\b(\d{2,3})[- ]hour", e.get("title", ""), re.I)
        return e.get("posted", "9999") < ago(int(h[1]) // 24 + 2 if h else GATE_NO_PERIOD_DAYS)
    return e.get("posted", "9999") < ago(NEW_WINDOW_DAYS)
