"""해외 거래소 목록: 바이빗·비트겟·바이낸스·OKX. 함수 하나가 거래소 목록 하나다."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

import analyze as AZ
from base import _num, http_get, item, ms_to_date, ms_to_kst, walk
from page import anchors


def src_bybit():  # 공식 API → 실패 시 공지 사이트
    try:
        r = http_get("https://api.bybit.com/v5/announcements/index",
                     params={"locale": "en-US", "type": "latest_activities", "limit": 50}).json()
    except Exception:  # noqa: BLE001 — 미국 서버 차단 시
        return anchors("https://announcements.bybit.com/en/?category=latest_activities&page=1",
                       r"/article/", "bybit", "https://announcements.bybit.com")
    out = []
    for a in (r.get("result") or {}).get("list") or []:
        s = a.get("startDateTimestamp") or a.get("startDataTimestamp")
        e = a.get("endDateTimestamp") or a.get("endDataTimestamp")
        per = f"{ms_to_kst(s)} ~ {ms_to_kst(e)} (KST)" if s and e else ""
        out.append(item("bybit", a.get("title"), a.get("url"), ms_to_date(a.get("publishTime") or a.get("dateTimestamp")),
                        ms_to_date(s), ms_to_date(e), period=per))
    return out


def spotx_url(page: str, coin: str, start: str) -> str:
    """바이빗은 코인이 달라도 안내 페이지 주소가 같다 → 코인·시작일을 붙여 이벤트마다 다른 주소로 (페이지는 그대로 열림)."""
    return f"{page}?ev={urllib.parse.quote(coin)}-{start.replace('-', '')}"


SPOTX_PLAN = {  # 바이빗 공식 안내(토큰 스플래시 페이지·퍼즐 헌트 FAQ)의 배분 방식 기준
    "Token Splash": {"verdict": "선택", "summary": "거래량 비례로 나눠 주는 이벤트 — 대상 코인을 원래 거래한다면 등록만, 보상 때문에 거래를 늘리지는 않기",
                     "steps": ["이벤트 페이지에서 등록 (등록해야 집계)", "대상 코인 현물 거래 (최소 거래량은 이벤트 페이지에서 확인)", "처음 참여하는 신규 회원은 입금 과제 보상도 확인"],
                     "capital": "보상 = 내 거래량 ÷ 전체 거래량 × 총 보상 — 소액 거래면 보상도 소액이라 수수료가 더 클 수 있음",
                     "risks": ["수수료가 보상보다 클 수 있음", "대상 코인 가격 변동", "해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인"],
                     "reasons": ["공식 안내: 개인 보상 = 유효 거래량 비율 × 총 보상"]},
    "Puzzle Hunt": {"verdict": "선택", "summary": "출석·입금·현물 거래·친구 초대 과제로 퍼즐 조각을 모으는 방식 — 돈이 안 드는 과제만 하고 거래 과제는 수수료와 비교",
                    "steps": ["이벤트 페이지에서 등록", "출석처럼 비용 없는 과제부터 조각 모으기", "입금·현물 거래 과제는 필요한 금액과 수수료를 확인한 뒤 판단"],
                    "capital": "과제별로 다름 — 거래 과제는 거래액 × 현물 수수료, 조각은 무작위 지급이라 완성이 보장되지 않음",
                    "risks": ["조각이 무작위라 퍼즐을 못 맞출 수 있음", "거래 과제 수수료", "해외 거래소 — 한국 거주자 참여 가능 여부·입출금 리스크 확인"],
                    "reasons": ["공식 FAQ: 과제(거래·입금 등)로 조각을 얻고, 조각은 무작위로 지급"]},
}


def _bybit_spotx(kind: str, path: str, title_fmt: str, page: str, cat: str):
    """바이빗 공식 spot-x API (인증 불필요): 진행 중(status=1)·예정(status=0) 프로젝트."""
    out, dumps = [], []
    for status in (1, 0):
        r = http_get(f"https://api.bybit.com/v5/spot-x/{path}/project/list", params={"status": status, "limit": 10}).json()
        dumps.append(r)
        for a in (r.get("result") or {}).get("list") or []:
            coin = a.get("rewardCoin") or a.get("activityCoin") or ""
            tkeys = [k for k in a if k.lower().endswith("time")]
            st = next((a[k] for k in tkeys if "start" in k.lower() or "begin" in k.lower()), None)
            en = next((a[k] for k in tkeys if "end" in k.lower()), None)
            s_, e_ = ms_to_date(st) if st else "", ms_to_date(en) if en else ""
            it = item("bybit", title_fmt.format(coin=coin) + (" (예정)" if status == 0 else ""), spotx_url(page, coin, s_),
                      s_, s_, e_, src=f"공식 API (Bybit {kind})")
            if st and en:
                it["period_kst"] = f"{ms_to_kst(st)} ~ {ms_to_kst(en)} (KST)"
                it["period_basis"] = "공식 API (시각 포함)"
            lines = []
            for p_ in a.get("pools") or []:
                c = p_.get("stakeCoin", "")
                lines.append(f"{c} 예치 풀" + (f" — 연 {p_['apr']}%" if p_.get("apr") else "") +
                             (f" · 현재 예치 {p_['totalStakedAmount']} {c}" if p_.get("totalStakedAmount") else ""))
            tr, people = a.get("totalReward"), a.get("totalParticipantCount") or a.get("participantCount")
            it.update(cat=cat, api_event=True, api_detail=True, reward=f"총 {_num(tr)} {coin}" if tr else "",
                      summary=f"바이빗 {kind} — {coin}" + (f" 총 {_num(tr)}개 배분" if tr else "") + (f". 현재 참여자 {_num(people)}명" if people else ""),
                      detail=[{"h": "풀 (공식 API 실시간)", "items": lines}] if lines else [])
            pools = [{"coin": p_.get("stakeCoin", ""), "apr": float(re.sub(r"[^\d.]", "", str(p_.get("apr") or "")) or 0), "need": 0} for p_ in a.get("pools") or []]
            if pools:
                it["title"] = f"Launchpool: {coin} 받기 — {'·'.join(p_['coin'] for p_ in pools)} 예치" + (" (예정)" if status == 0 else "")
                it["api_strategy"] = AZ.pool_strategy(coin, pools)
            elif kind in SPOTX_PLAN:
                it["api_strategy"] = SPOTX_PLAN[kind]
                it["how"] = SPOTX_PLAN[kind]["steps"][1]
            out.append(it)
    d = os.environ.get("DEBUG_DIR")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / f"bybit-{path.replace('/', '-')}.json").write_text(json.dumps(dumps, ensure_ascii=False)[:30000], encoding="utf-8")
    return out


def src_bybit_launchpool():
    return _bybit_spotx("Launchpool", "launchpool", "Launchpool: {coin} 예치하고 {coin} 받기",
                        "https://www.bybit.com/en/trade/spot/launchpool", "런치풀")


def src_bybit_splash():
    return _bybit_spotx("Token Splash", "token-splash", "Token Splash: {coin} 거래하고 {coin} 나눠 받기",
                        "https://www.bybit.com/en/trade/spot/token-splash", "거래량 이벤트")


def src_bybit_puzzle():
    return _bybit_spotx("Puzzle Hunt", "puzzle", "Puzzle Hunt: {coin} 조각 모아 보상 받기",
                        "https://www.bybit.com/en/trade/spot/puzzle-hunt", "거래량 이벤트")

def src_bitget():  # 공식 API (경로 철자 annoucements 가 공식 표기). 이벤트 전용 분류는 2025-05 폐지 → 최신·상장 공지를 페이지로 넘겨 키워드로 거름
    out, seen = [], set()
    for t in ("latest_news", "coin_listings"):
        cursor = None
        for _ in range(5):  # 페이지당 10건 × 5
            params = {"language": "en_US", "annType": t, **({"cursor": cursor} if cursor else {})}
            data = http_get("https://api.bitget.com/api/v2/public/annoucements", params=params).json()
            data = [a for a in walk(data) if a.get("annUrl")]  # data가 목록이든 {list:[…]}든 모두 처리
            if not data and cursor is None:
                raise RuntimeError("비트겟 공지 API가 비어 있음")
            for a in data:
                if a.get("annUrl") and a["annUrl"] not in seen:
                    seen.add(a["annUrl"])
                    out.append(item("bitget", a.get("annTitle"), a.get("annUrl"), ms_to_date(a.get("createdTime") or a.get("cTime"))))
            if len(data) < 10 or not data[-1].get("annId"):
                break
            cursor = data[-1]["annId"]
            time.sleep(0.3)
    return out


def src_bitget_promo():  # 공지센터 '진행 중 대회·프로모션' 섹션 (API에서 이벤트 분류가 폐지되어 웹 섹션으로 보완)
    items = anchors("https://www.bitget.com/en/support/sections/4413154768537", r"/support/articles/\d+", "bitget", "https://www.bitget.com")
    for i in items:
        i["api_event"] = True  # 섹션 자체가 '진행 중 프로모션'이라 키워드 검사 생략
        i["posted_approx"] = True  # 목록에 게시일이 없음 → 본문의 게시일로 바로잡음
    return items


BINANCE_HDR = {"clienttype": "web", "lang": "en", "Referer": "https://www.binance.com/en/support/announcement"}
BINANCE_NEW = re.compile(r"launchpool|launchpad|megadrop|hodler|airdrop|token sale", re.I)


def _binance_list(catalog: int) -> list:
    params, last = {"type": 1, "catalogId": catalog, "pageNo": 1, "pageSize": 20}, None
    for u in ("https://www.binance.com/bapi/apex/v1/public/apex/cms/article/list/query",
              "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"):
        try:
            r = http_get(u, headers=BINANCE_HDR, params=params).json()
            return [item("binance", a["title"], f"https://www.binance.com/en/support/announcement/detail/{a['code']}", ms_to_date(a.get("releaseDate") or a.get("publishDate")))
                    for a in walk(r) if a.get("title") and isinstance(a.get("code"), str) and len(a["code"]) >= 16]
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def src_binance():  # 바이낸스 웹사이트 내부 피드(비공식) — 구조 변경 시 실패할 수 있음
    return _binance_list(93)


def src_binance_new():
    """런치풀·런치패드·에어드롭은 '이벤트'(93)가 아니라 '신규 상장'(48)·'에어드롭'(128) 분류에 올라온다. 그 제목만 고른다."""
    rows = _binance_list(48)
    try:
        rows += _binance_list(128)
    except Exception as e:  # noqa: BLE001 — 한쪽이 없어도 다른 쪽은 쓴다
        print(f"[binance_new] 에어드롭 분류 읽기 실패: {type(e).__name__}", file=sys.stderr)
    return [i for i in rows if BINANCE_NEW.search(i["title"])]


def src_okx():  # 공식 공지 API: 공지 종류 목록을 먼저 받아 이벤트성 종류만 조회
    hdr = {"Accept-Language": "en-US"}
    errs = []
    types = []
    try:
        r = http_get("https://www.okx.com/api/v5/support/announcement-types", headers=hdr).json()
        if str(r.get("code")) not in ("0", ""):
            errs.append(f"types code={r.get('code')} {r.get('msg', '')}")
        for a in walk(r):
            t = a.get("annType")
            if isinstance(t, str) and re.search(r"event|activ|promo|campaign|earn|jumpstart", t, re.I):
                types.append(t)
    except Exception as e:  # noqa: BLE001
        errs.append(f"types {type(e).__name__}: {str(e)[:80]}")
    out = []
    for t in (types or ["announcements-latest-events"])[:4]:
        try:
            r = http_get("https://www.okx.com/api/v5/support/announcements", headers=hdr, params={"annType": t}).json()
            if str(r.get("code")) not in ("0", ""):
                errs.append(f"{t} code={r.get('code')} {r.get('msg', '')}")
            for a in walk(r):
                if a.get("title") and a.get("url"):
                    out.append(item("okx", a["title"], a["url"], ms_to_date(a.get("pTime"))))
        except Exception as e:  # noqa: BLE001
            errs.append(f"{t} {type(e).__name__}: {str(e)[:80]}")
    if out:
        return out
    raise RuntimeError("OKX 공지 API 실패 — " + " | ".join(errs)[:300])
