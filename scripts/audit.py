"""수집 결과 자동 점검 — 매 수집 끝에 실행해 '겉으로 성공했지만 내용이 틀린' 경우를 잡는다.

결과는 status.json의 audit 항목으로 저장되고, 앱의 '수집 상태'에 그대로 표시된다.
"""
from __future__ import annotations

import re


def run(events: list, status: dict, queue: dict, failed: dict, today: str) -> dict:
    live = [e for e in events if not (e.get("end") and e["end"] < today)]
    auto = [e for e in live if not e.get("curated")]
    issues: list[str] = []
    notes: list[str] = []  # 틀린 건 아니지만 사람이 한 번 볼 만한 것

    # 1) 수집 경로 실패
    bad = [k for k, v in (status.get("sources") or {}).items() if not v.get("ok")]
    if bad:
        issues.append("수집 실패: " + ", ".join(bad))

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
        if not st.get("verdict"):
            issues.append(f"판정 없음: {e['id']}")

    # 5) 대기열: 2회 이상 실패한 공지
    for url, v in (failed or {}).items():
        n = v.get("n", 0) if isinstance(v, dict) else int(v or 0)
        if n >= 2:
            issues.append(f"본문 읽기 {n}회 실패: {url[-40:]}")

    no_period = [e for e in auto if not (e.get("end") or e.get("ongoing"))]
    return {
        "ok": not issues,
        "live": len(live),
        "auto": len(auto),
        "period_ok": len(auto) - len(no_period),
        "no_period": [(e.get("title_ko") or e["title"])[:40] for e in no_period][:10],
        "queue_bodies": len((queue or {}).get("bodies", [])),
        "queue_titles": len((queue or {}).get("titles", [])),
        "issues": issues[:30],
        "notes": notes[:10],
    }
