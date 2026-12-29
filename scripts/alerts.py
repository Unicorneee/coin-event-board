"""텔레그램 알림(강력추천만)과 거래소 로고 받기."""
from __future__ import annotations

import datetime as dt
import os
import re
import sys

import requests

from base import http_get, load_json, now_kst, QUEUE_FILE, ROOT, save_json, STATE_FILE, STATUS_FILE
from wrapup import ended


LOGO_DOMAINS = {"upbit": "upbit.com", "bithumb": "bithumb.com", "coinone": "coinone.co.kr", "korbit": "digitalx.miraeasset.com",
                "gopax": "gopax.co.kr", "binance": "binance.com", "bybit": "bybit.com", "okx": "okx.com",
                "bitget": "bitget.com", "gate": "gate.com"}


def ensure_logos() -> dict:
    """거래소 아이콘이 없으면 한 번만 받아 docs/logos/ 에 저장."""
    folder = ROOT / "docs" / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    for ex, dom in LOGO_DOMAINS.items():
        f = folder / f"{ex}.png"
        if f.exists() and f.stat().st_size > 200:
            result[ex] = "있음"
            continue
        for u in (f"https://www.google.com/s2/favicons?domain={dom}&sz=128", f"https://icons.duckduckgo.com/ip3/{dom}.ico"):
            try:
                r = http_get(u)
                if len(r.content) > 200:
                    f.write_bytes(r.content)
                    result[ex] = "받음"
                    break
            except Exception:  # noqa: BLE001
                continue
        result.setdefault(ex, "실패")
    return result


# ─────────────────────────────── 텔레그램 알림 ───────────────────────────────
EX_KO = {"upbit": "업비트", "bithumb": "빗썸", "coinone": "코인원", "korbit": "디지털엑스", "gopax": "고팍스", "binance": "바이낸스",
         "bybit": "바이빗", "okx": "OKX", "bitget": "비트겟", "gate": "게이트"}


def tg_send(text: str, post=requests.post) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    for chunk in [text[i:i + 3800] for i in range(0, len(text), 3800)]:
        try:
            r = post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                     json={"chat_id": chat, "text": chunk, "disable_web_page_preview": True})
        except requests.RequestException as e:  # 주소에 봇 토큰이 들어 있으므로 오류 내용은 찍지 않고 종류만 남김
            print(f"텔레그램 전송 실패: {type(e).__name__}", file=sys.stderr)
            return False
        if getattr(r, "status_code", 200) >= 400:
            print(f"텔레그램 전송 실패: {getattr(r, 'text', '')[:200]}", file=sys.stderr)
            return False
    return True


def alert_ready(e: dict) -> bool:
    """원문 정리 대기 중이면 알림을 미룬다. 단 26시간(하루 한 번 정리하는 시각이 한 번은 지나는 시간)이 지났거나 마감이 하루 안이면 '원문 확인 전' 표시를 달아 보낸다."""
    if (e.get("strategy") or {}).get("note") != "wait":
        return True
    old = (e.get("addedAt") or "") < (now_kst() - dt.timedelta(hours=26)).isoformat(timespec="seconds")
    return old or bool(e.get("end") and e["end"] <= (now_kst() + dt.timedelta(days=1)).strftime("%Y-%m-%d"))


TIDY_AT = (20, 46)     # 공지 정리 예약 시각 (Claude 예약 작업의 시각을 바꾸면 함께 바꾼다)
TIDY_WAIT = 44         # 이만큼(분) 기다려도 정리 기록이 없으면 빠진 것으로 본다


def tidy_missed(events: list, queue: dict, reader: dict, now: dt.datetime) -> tuple[str, str]:
    """공지 정리가 빠졌으면 (예정일, 알림 글), 아니면 ("", ""). 그 시각에 정리할 공지가 없었으면 기록이 없는 것이 정상이다."""
    due = now.replace(hour=TIDY_AT[0], minute=TIDY_AT[1], second=0, microsecond=0)
    if now < due + dt.timedelta(minutes=TIDY_WAIT):
        due -= dt.timedelta(days=1)
    mark, ids = due.isoformat(timespec="seconds"), {i["id"] for i in queue.get("notes", [])}
    left = [e for e in events if e["id"] in ids and (e.get("wait_from") or e.get("addedAt") or mark) < mark]
    if not left or (reader.get("at") or "") >= mark:
        return "", ""
    left.sort(key=lambda e: e.get("end") or "9999")
    rows = [f"- [{EX_KO.get(e['ex'], e['ex'])}] {(e.get('title_ko') or e['title'])[:60]}" + (f" · ~{e['end'][5:]}" if e.get("end") else "") for e in left[:5]]
    more = f"\n외 {len(left) - 5}건" if len(left) > 5 else ""
    return due.strftime("%Y-%m-%d"), (f"⚠ 공지 정리 누락 — {due:%m/%d %H:%M} 실행 기록이 없음\n정리 못 한 공지 {len(left)}건 (마감 빠른 순)\n" + "\n".join(rows) + more
                                      + "\n\n사용량 한도에 걸렸을 때 주로 생깁니다. 그대로 두면 다음 20:46 실행이 이어서 처리합니다. 급하면 Claude 예약 작업 '이벤트 보드 새 공지 정리'를 직접 실행하세요.")


def notify(events, fresh, post=requests.post, site_url=None):
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return []  # 알림 설정이 없는 실행기는 알림 기록을 건드리지 않음 (다른 실행기가 보낼 수 있게)
    state = load_json(STATE_FILE, None)
    first_run = state is None
    state = state or {"new": [], "d1": [], "d1_day": ""}
    site_url = site_url or os.environ.get("SITE_URL", "")
    sent_new = set(state["new"])
    msgs = []
    send = lambda m: tg_send(m + (f"\n\n📋 {site_url}" if site_url else ""), post=post)  # 보내기에 성공했을 때만 '알림' 기록을 남긴다 (실패하면 다음 회차에 다시)
    if first_run:  # 처음 실행: 기존 목록으로 알림 폭탄이 가지 않도록 '이미 알림'으로 표시만
        sent_new.update(e["id"] for e in events)
    else:
        today = now_kst().strftime("%Y-%m-%d")
        new = [e for e in events if e["id"] not in sent_new and not (e.get("end") and e["end"] < today)
               and (e.get("strategy") or {}).get("must") and not e.get("kr") and not ended(e) and alert_ready(e)]  # 알림은 '강력추천' 중 원문 재확인을 통과한 것만
        sent_new.update(e["id"] for e in events if e.get("end") and e["end"] < today)
        if new:
            lines = [f"⭐ 강력추천 이벤트 {len(new)}건"]
            for e in new[:15]:
                pk = re.search(r"~ (\d{4}-(\d\d-\d\d \d\d:\d\d))", e.get("period_kst") or "")
                end = f" · ~{pk.group(2)} KST" if pk else (f" · ~{e['end'][5:]}" if e.get("end") else "")
                st = e.get("strategy") or {}
                vd = "".join(f"\n{k}: {v}" for k, v in (("보상", e.get("reward")), ("받을 금액", st.get("worth")), ("대상", e.get("eligibility")), ("할 일", e.get("how")), ("판단", st.get("summary"))) if v)
                if st.get("note") == "wait":
                    vd += "\n⚠ 원문 확인 전 — 대상·최소 금액·묶이는 기간을 확인하세요"
                lines.append(f"\n[{EX_KO.get(e['ex'], e['ex'])}] {e.get('title_ko') or e['title']}{end}{vd}\n{e['url']}")
            if len(new) > 15:
                lines.append(f"\n외 {len(new) - 15}건")
            msgs.append("\n".join(lines))
            if send(msgs[-1]):
                sent_new.update(e["id"] for e in new)
    # 마감 하루 전 알림: KST 09시 이후 그날 첫 실행에서 1회
    now = now_kst()
    tomorrow = (now + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    if now.hour >= 9 and state.get("d1_day") != now.strftime("%Y-%m-%d"):
        sent = True
        due = [e for e in events if e.get("end") == tomorrow and e["id"] not in state["d1"] and (e.get("strategy") or {}).get("must") and not e.get("kr") and not ended(e)]
        if due:
            lines = [f"⏰ 강력추천 이벤트 내일({tomorrow[5:]}) 마감 {len(due)}건"]
            for e in due:
                lines.append(f"\n[{EX_KO.get(e['ex'], e['ex'])}] {e.get('title_ko') or e['title']}\n{e['url']}")
            msgs.append("\n".join(lines))
            sent = send(msgs[-1])
            if sent:
                state["d1"] = (state["d1"] + [e["id"] for e in due])[-500:]
        if sent:
            state["d1_day"] = now.strftime("%Y-%m-%d")
    if not first_run:  # 공지 정리(Claude 예약 작업)가 빠졌으면 그날 한 번 알림
        day, text = tidy_missed(events, load_json(QUEUE_FILE, {}), (load_json(STATUS_FILE, {}) or {}).get("reader") or {}, now)
        if day and state.get("tidy") != day:
            msgs.append(text)
            if send(text):
                state["tidy"] = day
    here = {e["id"] for e in events}
    state["new"] = sorted(sent_new, key=lambda i: (i in here, i))[-2000:]  # 넘치면 목록에서 이미 사라진 것부터 버림
    save_json(STATE_FILE, state)
    return msgs
