"""거래소별 한국 거주자 이용 조건. 약관·공식 공시에서 확인한 것만 적는다 — 바뀌면 이 표만 고친다.

여기에 걸린 이벤트는 kr(이유)이 붙어 앱 기본 목록에서 숨고, Claude 정리·본문 읽기·알림·점검에서 빠진다.
수집은 계속한다(토큰을 쓰지 않음). 되돌리려면 그 거래소 줄을 지운다. 근거 주소와 확인 날짜는 docs/data/ex_status.json."""
from __future__ import annotations

import re

KR = {  # 거래소: (제목에서 찾을 말 — None이면 전부, 이유)
    "gate": (None, "한국은 게이트 이용 제한 지역 — 서비스 전부 또는 일부가 제한될 수 있음"),
    "okx": (re.compile(r"futures|perpetual|derivativ|\bswaps?\b|\boptions?\b|\bP2P\b|\bC2C\b|선물|무기한|파생", re.I), "OKX는 한국에서 선물 등 파생상품과 개인 간 거래(P2P)를 제한함"),
}
OTHER = re.compile(r"\bspot\b|현물|\bearn\b|staking|예치|스테이킹", re.I)  # 막힌 상품 말고 다른 방법으로도 참여할 수 있는 제목


def closed(ex: str) -> bool:
    """거래소 전체가 한국을 제한하는지."""
    return ex in KR and KR[ex][0] is None


def mark(events: list) -> None:
    for e in events:
        words, why = KR.get(e.get("ex"), (None, ""))
        t = f"{e.get('title', '')} {e.get('title_ko') or ''}"
        if why and (words is None or (words.search(t) and not OTHER.search(t))):
            e["kr"] = why
        else:
            e.pop("kr", None)
