"""수집 결과 자동 점검 — 매 수집 끝에 실행해 '겉으로 성공했지만 내용이 틀린' 경우를 잡는다.

결과는 status.json의 audit 항목으로 저장되고, 앱의 '수집 상태'에 그대로 표시된다.
"""
from __future__ import annotations

import datetime as dt
import re

import korea
from wrapup import ended


def _hours_ago(now: str, h: int) -> str:
    return (dt.datetime.fromisoformat(now) - dt.timedelta(hours=h)).isoformat(timespec="seconds")


def run(events: list, status: dict, queue: dict, now: str) -> dict:
    today = now[:10]
    live = [e for e in events if not (e.get("end") and e["end"] < today) and not ended(e)]
    hidden = sum(bool(e.get("kr")) for e in live)  # 한국에서 참여할 수 없어 숨긴 이벤트는 점검하지 않는다
    live = [e for e in live if not e.get("kr")]
    auto = [e for e in live if not e.get("curated")]
    issues: list[str] = []
    notes: list[str] = []  # 틀린 건 아니지만 사람이 한 번 볼 만한 것

    # 1) 수집 경로 실패
    bad = [k for k, v in (status.get("sources") or {}).items() if not v.get("ok")]
    src = status.get("sources") or {}
    brief = [k for k in bad if (k == "news" and src[k].get("fails", 1) < 6) or korea.closed(k)]  # 구글 뉴스 일시 제한(429)과 한국을 제한하는 거래소는 참고로만
    if brief:
        notes.append("일시 실패(다음 회차 재시도): " + ", ".join(brief))
    bad = [k for k in bad if k not in brief]
    if bad:
        issues.append("수집 실패: " + ", ".join(bad))
    # 1-1) 성공했다고 나오지만 건수가 평소보다 크게 줄어든 경우 (사이트 구조 변경 의심)
    for k, v in src.items():
        h = sorted(v.get("hist") or [])
        mid = h[len(h) // 2] if len(h) >= 6 else 0
        if v.get("ok") and not korea.closed(k) and mid >= 4 and v.get("seen", 0) < mid * 0.4:
            issues.append(f"수집 건수 급감: {k} (평소 {mid}건 → {v.get('seen')}건)")

    # 1-2) 게이트 공식 채널을 하루 넘게 못 읽은 경우 (기간·조건 보충이 멈춤)
    ch = (status.get("gate") or {}).get("channel_at")
    if ch and ch < _hours_ago(now, 24) and not korea.closed("gate"):
        issues.append(f"게이트 공식 채널을 하루 넘게 못 읽음 (마지막 {ch[5:16]})")

    # 1-3) 원화 시세를 사흘 넘게 못 읽은 경우 (강력추천의 최소 금액을 옛 시세로 셈함)
    rt = (status.get("rates") or {}).get("at")
    if rt and rt < _hours_ago(now, 72):
        issues.append(f"원화 시세를 사흘 넘게 못 읽음 (마지막 {rt[5:16]})")

    # 2) 기간: 종료일과 기간 문자열 불일치, 시작 > 종료, 비정상적으로 먼 종료일
    for e in live:
        pk = e.get("period_kst") or ""
        if e.get("end") and pk and "시각 표기 없음" not in pk:
            m = re.findall(r"(20\d\d)-(\d\d)-(\d\d)", pk)
            if m and "-".join(m[-1]) != e["end"]:
                issues.append(f"종료일 불일치: {e['id']} ({e['end']} vs {pk[:40]})")
        if e.get("start") and e.get("end") and e["start"] > e["end"]:
            issues.append(f"시작>종료: {e['id']}")
        if e.get("end") and e["end"] > str(int(today[:4]) + 1) + today[4:]:
            notes.append(f"종료일 1년 넘음(공지 확인됨이면 정상): {(e.get('title_ko') or e['title'])[:30]} {e['end']}")

    # 3) 같은 거래소·같은 URL 중복
    seen = {}
    for e in live:
        k = (e["ex"], e.get("url"))
        if k in seen:
            issues.append(f"중복: {e['id']} = {seen[k]}")
        seen[k] = e["id"]

    # 4) 전략: 제목과 안 맞는 유형 문구(과거 오판 유형)
    for e in auto:
        st = e.get("strategy") or {}
        s, t = st.get("summary", ""), e.get("title", "")
        if "캐시백" in s and not re.search(r"cashback|캐시백", t, re.I):
            issues.append(f"전략 오판(캐시백): {e['id']}")
        if s.startswith("보너스 이율") and not re.search(r"earn|apr|apy|예치|스테이킹|staking|savings", t, re.I):
            issues.append(f"전략 오판(예치): {e['id']}")
        body = " ".join([s] + [str(x) for d in e.get("detail") or [] for x in d.get("items", [])] + [str(e.get(k) or "") for k in ("eligibility", "how", "summary")])
        if st.get("must") and re.search(r"net deposit|순입금|lock-?up|fixed term|early redemption|락업|VIP \d|new users? only", body, re.I):
            issues.append(f"강력추천 재확인 필요(입금·락업·대상 조건): {(e.get('title_ko') or t)[:40]}")
        if not st.get("verdict"):
            issues.append(f"판정 없음: {e['id']}")

    # 4-1) 이벤트가 아닌 공지, 같은 소식의 기사 중복
    for e in auto:
        if re.search(r"share consolidation|reverse split|delist|discontinu|maintenance|상장 폐지|점검 안내|소송|과세|판결", e.get("title", ""), re.I):
            issues.append(f"이벤트 아님 의심: {e['title'][:50]}")
    news = {}
    for e in auto:
        if str(e.get("src", "")).startswith("언론"):
            for q in re.findall(r"['‘“\"]([^'’”\"]{3,20})['’”\"]", e.get("title", "")):
                news.setdefault((e["ex"], re.sub(r"\s", "", q)), []).append(e["id"])
    issues += [f"언론 기사 중복 {len(v)}건: {k[1]}" for k, v in news.items() if len(v) > 1]

    # 5) 원문 정리: 하루가 넘도록 정리되지 않은 공지 (예약 작업이 멈췄는지 확인)
    wait = [e for e in auto if (e.get("strategy") or {}).get("note") == "wait"]
    queued = {i.get("id") for i in (queue or {}).get("notes", [])}
    late = [e for e in auto if (e.get("strategy") or {}).get("note") in ("wait", "more") and e["id"] in queued and (e.get("wait_from") or e.get("addedAt") or now) < _hours_ago(now, 30)]
    if late:
        issues.append(f"원문 정리가 하루 넘게 밀림 {len(late)}건: {(late[0].get('title_ko') or late[0]['title'])[:30]} 등")

    # 5-0) 예약 작업이 승인 창을 띄웠거나, 허락된 게이트 공지 말고 다른 웹페이지를 열었는지 (둘 다 0회여야 정상)
    rd = status.get("reader") or {}
    if rd.get("ask") or rd.get("web"):
        issues.append(f"공지 정리 중 승인 요청·거부 {rd.get('ask', 0)}회·정해진 곳 밖의 웹 열람 {rd.get('web', 0)}회 ({rd['at'][5:16].replace('T', ' ')})")
    # 5-0-1) 기간을 하루 넘게 모르는 진행 중 이벤트. 게이트는 공개 목록에 요약만 있어 원래 비는 경우가 있으므로 뺀다(요청하면 읽음)
    dark = [e for e in auto if e.get("ex") != "gate" and not (e.get("end") or e.get("ongoing")) and (e.get("addedAt") or now) < _hours_ago(now, 30)]
    if dark:
        issues.append(f"기간을 하루 넘게 모르는 이벤트 {len(dark)}건: {(dark[0].get('title_ko') or dark[0]['title'])[:30]}{' 등' if len(dark) > 1 else ''}")

    # 5-1) 직접 정리한 이벤트가 원문과 달라졌는지
    issues += [f"직접 정리본 확인 필요 — {e['check']}: {(e.get('title_ko') or e['title'])[:30]}" for e in live if e.get("curated") and e.get("check") not in (None, "", "ok")]

    # 6) 한국 이용자 제외 공지가 참여 권유로 표시되는지
    for e in auto:
        st = e.get("strategy") or {}
        if re.search(r"한국.{0,12}(?:제외|불가)", str(e.get("eligibility") or "")) and st.get("verdict") not in ("비추천", "종료"):
            issues.append(f"한국 제외인데 판정이 {st.get('verdict')}: {(e.get('title_ko') or e['title'])[:30]}")

    no_period = [e for e in auto if not (e.get("end") or e.get("ongoing"))]
    return {
        "ok": not issues,
        "live": len(live),
        "hidden": hidden,
        "auto": len(auto),
        "period_ok": len(auto) - len(no_period),
        "no_period": [(e.get("title_ko") or e["title"])[:40] for e in no_period][:10],
        "notes_ok": sum((e.get("strategy") or {}).get("note") in ("ok", "more") for e in auto),
        "notes_more": sum((e.get("strategy") or {}).get("note") == "more" for e in auto),
        "notes_wait": len(wait),
        "api_only": sum(bool((e.get("strategy") or {}).get("api")) for e in auto),
        "queue_titles": len((queue or {}).get("titles", [])),
        "issues": issues[:30],
        "notes": notes[:10],
    }
