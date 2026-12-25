"""'오늘 할 것' 고르기: 보상 방식(pay)과 순서 점수(pick)를 매긴다. 원문 확인이 끝난 이벤트만 대상으로 하며 토큰을 쓰지 않는다."""
from __future__ import annotations

import datetime as dt
import re

from base import now_kst

FAR = 45      # 이보다 오래 남았거나 상시인 혜택은 '오늘 할 것'에 넣지 않음
SHOW = 30     # 이 점수 아래는 넣지 않음
PAY = [("나눠 받기", r"나눠|균등|비례|비율대로|배분|참여자가 늘면"), ("확정", r"누구나|전원|100% 당첨"),
       ("추첨", r"추첨|랜덤|럭키|뽑기|당첨"), ("순위", r"순위|상위 ?\d|리더보드|랭킹|\d위"), ("선착순", r"선착순|선착 ?\d|소진")]
POINT = {"확정": 30, "나눠 받기": 20, "선착순": 10, "추첨": 5, "순위": -20}
FREE = re.compile(r"무료|돈이 들지 않|비용(?:이|은) 거의 (?:없|0)|거의 0원")
ONLY = re.compile(r"휴면|신규 (?:회원|가입|이용)|처음 (?:가입|이용|거래)|첫 (?:이용|거래|가입)|(?:거래|이력)[^,.]{0,14}(?:없는|없고)|복귀")


def pay_of(e: dict) -> str:
    """보상을 받는 방식. 과제가 여럿이면 정리본의 결론(가장 작은 과제) 기준."""
    s = e.get("strategy") or {}
    head = " ".join([e.get("title_ko") or e.get("title", ""), e.get("reward") or ""])
    if re.search(r"수수료 (?:0%|무료)", head):
        return "확정"
    t = f"{head} {s.get('summary') or ''}"
    return next((name for name, pat in PAY if re.search(pat, t)), "확정")


def score(e: dict, today: dt.date) -> int:
    s = e.get("strategy") or {}
    left = (dt.date.fromisoformat(min(e["end"], e.get("reg_end") or e["end"])) - today).days
    t = " ".join([e.get("title_ko") or e.get("title", ""), s.get("summary") or "", s.get("capital") or ""])
    return ((100 if s.get("must") else 40 if s.get("verdict") == "추천" else 0) + POINT[pay_of(e)] + (15 if FREE.search(t) else 0)
            - (40 if ONLY.search(f"{e.get('title_ko') or ''} {e.get('eligibility') or ''}") else 0)
            + (15 if left <= 3 else 8 if left <= 7 else 0) + (10 if e["ex"] in ("upbit", "bithumb", "coinone", "korbit", "gopax") else 0))


def mark(events: list) -> None:
    today = now_kst().date()
    for e in events:
        s = e.get("strategy") or {}
        e.pop("pay", None), e.pop("pick", None)
        if e.get("kr") or s.get("verdict") not in ("강력추천", "추천", "소액만") or not (e.get("curated") or s.get("api") or s.get("note") in ("ok", "more")):
            continue
        e["pay"] = pay_of(e)
        if not e.get("end") or (e.get("start") or "") > today.isoformat() or not today.isoformat() <= e["end"] <= (today + dt.timedelta(days=FAR)).isoformat():
            continue
        p = score(e, today)
        if p >= SHOW:
            e["pick"] = p
