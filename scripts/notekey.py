"""정리할 원문 발췌를 만들고, 원문이 정말 바뀌었는지(띄어쓰기·잘린 위치 차이는 무시) 비교한다."""
from __future__ import annotations

import hashlib
import re

from facts import clean_body


# ─────────────── 정리용 원문 발췌와 지문 ───────────────
def _note_parts(title: str, text: str, n: int = 3000) -> tuple[str, str]:
    """(상투적인 약관을 뺀 본문 전체, 뒤쪽에 있는 대상 제한 문장)"""
    t = re.sub(r"\s+", " ", clean_body(text, title)).strip()
    t = re.sub(r"(?:Disclaimer: )?This is a general announcement.{0,260}?Terms and conditions apply\.|Fellow Binancians,|Disclaimer: This is not available for users in the EEA\.", " ", t)
    i = t.find("Listing Billboard")  # 바이빗 상단 메뉴
    if 0 <= i < 1500:
        t = t[i + len("Listing Billboard"):]
    m = re.search(r"Terms (?:&|and) Conditions:? These terms|For More Information:|Risk Warning and Disclaimer", t)
    if m and m.start() > 500:
        t, tail = t[:m.start()], t[m.start():]
    else:
        tail = t[n:]
    t = re.sub(r"\s+", " ", t).strip()
    tail = (t[n:] + " " + tail) if len(t) > n else tail
    keep = [x.strip()[:260] for x in re.split(r"(?<=[.!?])\s+", tail) if re.search(r"South Korea|Korea \(South|한국 거주|only (?:for |open to )?new users|new users who|selected users|not eligible|신규 (?:회원|고객)", x)][:3]
    return t, (" …(뒤쪽 조건) " + " / ".join(keep) if keep else "")


def note_text(title: str, text: str, n: int = 3000) -> str:
    """정리용 원문 발췌: 상투적인 약관은 빼고, 뒤쪽에 있는 대상 제한 문장은 끝에 덧붙인다."""
    t, keep = _note_parts(title, text, n)
    return t[:n] + keep


def _bare(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def _md5(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()[:10]


def note_key(title: str, text: str) -> str:
    """원문 지문. 글자·숫자만 보므로 띄어쓰기나 문장부호가 달라져도 같다."""
    t = note_text(title, text) if text else ""
    return _md5(_bare(t)) if len(t) >= 60 else ""


def same_source(title: str, text: str, key: str, n: int = 3000, span: int = 90) -> bool:
    """이전 지문과 사실상 같은 원문인지. 긴 공지는 3,000자에서 자르는데, 띄어쓰기만 바뀌어도 자르는 곳이 몇 글자 밀려
    지문이 달라진다(2026-12-24 비트겟 6건·OKX 1건). 자르는 곳을 조금씩 옮겨 보아 하나라도 맞으면 같은 원문이다."""
    if not key or not text:
        return False
    t, keep = _note_parts(title, text, n)
    full, cut, end = _bare(t), len(_bare(t[:n])), _bare(keep)
    if len(t) <= n:  # 잘리지 않은 짧은 공지는 그대로 비교 — 끝에 한 문장이 더해진 것도 바뀐 것으로 본다
        span = 0
    return any(_md5(full[:cut + s] + end) == key for s in range(-span, span + 1) if 0 < cut + s <= len(full))


def strip_links(t: str) -> str:
    """발췌에서 페이지 주소를 뺀다 — 정리 작업이 주소를 열면 승인 창이 뜨므로, 아예 열 주소가 없게 한다."""
    return re.sub(r"\s*(?:https?://|www\.|(?:gate|bybit|bitget|okx|binance)\.com/|t\.me/)[^\s)\]]*", "", t)
