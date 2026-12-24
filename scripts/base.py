"""공통 도구: 시각, 파일 경로, 한도 값, 접속(http_get), 저장(load_json·save_json)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import urllib.parse
from pathlib import Path

import requests

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
EVENTS_FILE = DATA / "events.json"
STATUS_FILE = DATA / "status.json"
SKIP_FILE = DATA / "skip.json"  # 제외한 공지(종료·지역 전용·수동본 중복) — 매번 다시 읽지 않도록
BODIES_FILE = DATA / "fetched_bodies.json"  # 수집기가 직접 못 읽는 공지 본문 {url: text}
STATE_FILE = DATA / "notify_state.json"

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}
TIMEOUT = 20
MAX_DETAIL_FETCH = 40      # 한 번 실행에 본문을 읽는 새 이벤트 수 상한
MAX_AI_ENRICH = 8          # 한 번 실행에 Claude API로 보강하는 이벤트 수 상한
KEEP_ENDED_DAYS = 14       # 종료 후 이 일수가 지나면 목록에서 삭제
NEW_WINDOW_DAYS = 45       # 공지일이 이보다 오래된 미등록 공지는 바로 추가하지 않고, 아래 기간 안이면 본문을 한 번 읽어 아직 진행 중일 때만 추가
OLD_WINDOW_DAYS = 200
MAX_OLD_CHECK = 8           # 한 번 실행에 확인하는 오래된 공지 수
GATE_NO_PERIOD_DAYS = 23   # 기간을 모르는 게이트 공지를 두는 날수 (기간이 확인된 57건 중 90%가 공지 후 23일 안에 끝남)


def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def today_str() -> str:
    return now_kst().strftime("%Y-%m-%d")


def ms_to_date(ms) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, KST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def ms_to_kst(ms) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, KST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def http_get(url: str, headers=None, **kw) -> requests.Response:
    r = requests.get(url, headers={**UA, **(headers or {})}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    if "charset" not in r.headers.get("Content-Type", "").lower():
        r.encoding = "utf-8"  # 글자 표기 방식을 안 알려 주는 사이트(디지털엑스)에서 한글이 깨지지 않게
    return r


def debug_dump(ev: dict, text: str) -> None:
    """iMac에서만: 본문 원문을 로컬 폴더에 저장해 추출 규칙 점검용으로 씀 (저장소에는 올라가지 않음)."""
    d = os.environ.get("DEBUG_DIR")
    if d and text:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / f"{ev['id']}.txt").write_text(f"{ev['title']}\n{ev['url']}\n\n{text[:20000]}", encoding="utf-8")


# ─────────────────────────────── 거래소별 수집 ───────────────────────────────
def item(ex, title, url, posted="", start="", end="", src="공식 공지", period=""):
    return dict(ex=ex, title=(title or "").strip(), url=url, posted=posted or today_str(),
                start=start, end=end, src=src, period=period)


def walk(obj):
    """중첩 JSON에서 dict를 전부 순회 (응답 구조가 조금 바뀌어도 견디도록)."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def _num(v):
    try:
        f = float(v)
        return f"{f:,.0f}" if f >= 100 else f"{f:g}"
    except (TypeError, ValueError):
        return str(v)


# ─────────────────────────────── 병합·저장 ───────────────────────────────
def ev_id(ex: str, url: str) -> str:
    return f"{ex}-" + hashlib.sha1(url.encode()).hexdigest()[:10]


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


QUEUE_FILE = DATA / "fetch_queue.json"  # Claude 예약 작업이 처리할 목록 (수집기가 매번 다시 만듦)


GATE_NEED_FILE = DATA / "gate_need.json"  # 본문을 아직 못 읽은 게이트 공지 번호 (docs/gate.html이 이 목록으로 링크를 만든다)

def url_key(u: str) -> str:
    """쿼리·언어 경로를 무시한 공지 식별키 (같은 공지의 다른 주소를 하나로)."""
    p = urllib.parse.urlparse(u or "")
    path = p.path.rstrip("/")
    key = path.rsplit("/", 1)[-1].lower() if path else (u or "")
    q = urllib.parse.parse_qs(p.query)
    for k in ("id", "pid", "noticeId", "ev"):
        if q.get(k):
            key += f"?{k}={q[k][0]}"
    return p.netloc.split(".")[-2] + ":" + key if p.netloc.count(".") >= 1 else key
