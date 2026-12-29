# 이 저장소에서 작업하는 Claude에게

## 토큰을 아끼는 순서 (사용자 요청)
1. 파일을 통째로 열지 않는다. 아래 명령으로 필요한 부분만 본다(`python3 scripts/dev.py …`).
   - `check` 지금 상태와 문제만 — "오류 확인해 줘"는 이것부터
   - `event 낱말` 이벤트의 저장값·판정·원문 — `docs/data/events.json`(50만 자)을 직접 열지 않는다
   - `why 낱말` 그 판정이 나온 규칙 줄만 · `show 함수이름` 함수 코드와 쓰는 곳 · `map 파일` 함수 목록
2. 고치기·시험·올리기를 Bash 한 번에 합친다. 도구를 부를 때마다 앞의 대화를 전부 다시 읽는다.
3. 매일 도는 작업을 새로 만들지 않는다.

## 파일 지도 (`scripts/`)
| 고칠 것 | 볼 파일 |
|---|---|
| 거래소 목록이 안 읽힘 | `ex_global.py`(바이빗·비트겟·바이낸스·OKX) · `ex_gate.py`+`gate_channel.py`+`gate_news.py` · `ex_korea.py` · `ex_news.py` |
| 본문을 글로 바꾸기, 대상·할 일·보상 칸 | `page.py` |
| 기간 | `period.py`(이벤트에 채우기) · `times.py`(날짜·시간대 해석) |
| 이벤트인지, 유형, 같은 이벤트인지 | `words.py` |
| 보상 금액·거래량·조건 읽기 → 판정·비용 문구 | `facts.py` → `judge.py` (`analyze.py`는 둘을 묶는 창구) |
| 정리본 검사·저장 → 반영·대기열 | `notes.py` → `wrapup.py`, `notekey.py` |
| 한국에서 참여할 수 있는지(거래소별 표) · '오늘 할 것'과 강력추천(알림) 고르기 · 1인당 받을 금액의 원화 환산과 최소 금액 | `korea.py` · `pick.py` · `worth.py` |
| 한 회차의 순서 | `collect.py`의 `collect()`와 단계 함수(`_gather`·`_add_new`·`_refill`·`_apply_files` …) |
| 자동 점검 · 알림과 로고 · 공통 도구 · 작업 도구 | `audit.py` · `alerts.py` · `base.py` · `dev.py` |
| 화면 | `docs/index.html` |

## 지킬 것
- **WebFetch·WebSearch·브라우저로 웹 페이지를 열지 않는다.** 열 때마다 사용자에게 승인 창이 뜰 수 있다. 필요한 원문은 iMac 수집기가 저장소에 담아 둔다.
- **게이트는 다루지 않는다.** 게이트가 한국을 이용 제한 지역으로 두고 있어 정리·판정·본문 읽기를 하지 않고 앱 기본 목록에서도 숨긴다(2026-12-25, `korea.py`). 제한이 풀리면 `korea.py`에서 게이트 줄을 지우고 `GATE_READ.md`를 따른다.
- 한국 이용 조건은 약관·공식 공시로 확인한 것만 `korea.py`와 `docs/data/ex_status.json`에 적는다(근거 주소·확인 날짜 포함).
- 이 저장소는 누구나 볼 수 있다. 사용자의 이름·계정·자산 같은 개인정보를 파일이나 커밋 문구에 적지 않는다.
- 공지 정리는 `python3 scripts/notes.py next` → `finish`로만 한다. `notes.json`을 손으로 고치지 않는다.
- 코드를 고치면 `python3 scripts/dev.py test`를 통과시킨 뒤 올린다(빠진 import, 과거 공지 판정 변화, 500줄을 넘은 파일도 잡는다). 새 시험은 `tests/test_<주제>.py`로 따로 만든다. 다음 iMac 회차 뒤 `dev.py check`로 확인하기 전에는 '고쳤다'가 아니라 '확인 전'이라고 말한다.
- 읽기 규칙을 바꾸면 `scripts/judge.py`의 `VERSION`을 올린다(기존 이벤트를 다시 읽게 하는 값).
- `docs/index.html`을 고치면 `python3 scripts/dev.py stamp`를 돌린다(안 하면 시험이 실패한다).
- 화면의 이모지·버튼은 최소로, 쉬운 우리말로 쓴다.
