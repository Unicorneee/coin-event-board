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
    src = status.get("sources") or {}
    brief = [k for k in bad if k == "news" and src[k].get("fails", 1) < 6]  # 구글 뉴스 일시 제한(429)은 보조 경로라 참고로만
    if brief:
        notes.append("일시 실패(다음 회차 재시도): " + ", ".join(brief))
    bad = [k for k in bad if k not in brief]
    if bad:
        issues.append("수집 실패: " + ", ".join(bad))
    # 1-1) 성공했다고 나오지만 건수가 평소보다 크게 줄어든 경우 (사이트 구조 변경 의심)
    for k, v in src.items():
        h = sorted(v.get("hist") or [])
        mid = h[len(h) // 2] if len(h) >= 6 else 0
        if v.get("ok") and mid >= 4 and v.get("seen", 0) < mid * 0.4:
            issues.append(f"수집 건수 급감: {k} (평소 {mid}건 → {v.get('seen')}건)")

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
        if re.search(r"share consolidation|reverse split|delist|maintenance|상장 폐지|점검 안내", e.get("title", ""), re.I):
            issues.append(f"이벤트 아님 의심: {e['title'][:50]}")
    news = {}
    for e in auto:
        if str(e.get("src", "")).startswith("언론"):
            for q in re.findall(r"['‘“\"]([^'’”\"]{3,20})['’”\"]", e.get("title", "")):
                news.setdefault((e["ex"], re.sub(r"\s", "", q)), []).append(e["id"])
    issues += [f"언론 기사 중복 {len(v)}건: {k[1]}" for k, v in news.items() if len(v) > 1]

    # 5) 대기열: 2회 이상 실패한 공지
    for url, v in (failed or {}).items():
        n = v.get("n", 0) if isinstance(v, dict) else int(v or 0)
        waiting = isinstance(v, dict) and "안 나옴" in str(v.get("why", ""))  # 막 올라와 검색에 아직 없는 공지는 정상 대기
        if n >= (4 if waiting else 2):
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
        "verify_wait": sum((e.get("strategy") or {}).get("verified") == "wait" for e in auto),
        "issues": issues[:30],
        "notes": notes[:10],
    }
