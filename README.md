# 코인 거래소 이벤트 보드 (PWA)

국내·해외 거래소 이벤트를 30분마다 자동 수집해 보여주는 개인용 웹앱.

## 동작 순서
1. **수집 (30분마다, AI 사용 없음)** — 집 iMac이 `scripts/collect.py`를 실행한다. iMac이 75분 넘게 멈추면 GitHub Actions가 대신 실행한다.
2. **자동 초안** — 공지 본문에서 기간(한국 시간)·보상·최소 과제·대상을 규칙(`scripts/analyze.py`)으로 읽어 바로 보여 준다.
3. **원문 정리 (하루 2번, 07:46·19:46)** — Claude 예약 작업이 저장소에 담긴 원문 발췌만 읽고 요약·전략을 쓴다. 인터넷 페이지는 열지 않으므로 승인 창이 뜨지 않는다.
4. **검사 후 저장** — `scripts/notes.py`가 숫자가 원문에 있는지, 한국 제외 공지인지, 강력추천 조건에 맞는지 확인하고 통과한 것만 `notes.json`에 저장한다. 원문이 바뀌면 초안으로 돌아가 다시 정리한다.
5. **자동 점검** — `scripts/audit.py`가 매 수집 끝에 건수 급감·기간 불일치·중복·정리 지연 등을 확인해 앱의 '수집 상태'에 표시한다.

| 경로 | 역할 |
|---|---|
| `docs/index.html` | 웹앱 화면 (GitHub Pages) |
| `docs/data/events.json` | 이벤트 목록 |
| `docs/data/notes.json` | 원문을 읽고 쓴 정리본 (검사 통과분) |
| `docs/data/fetch_queue.json` | 정리할 공지와 원문 발췌 (수집기가 매번 새로 만듦) |
| `docs/data/fetched_bodies.json` | 수집기가 직접 못 읽는 공지 본문 |
| `docs/data/status.json` | 거래소별 수집 결과와 자동 점검 결과 |
| `tests/` | `python tests/test_collect.py` (네트워크 없이 검증 + 실제 공지 정답지) |

## 수집 경로
| 거래소 | 방식 |
|---|---|
| 바이빗 | 공식 공지 API + Launchpool·Token Splash·Puzzle Hunt API |
| 비트겟 | 공식 공지 API + 진행 중 프로모션 목록 |
| 게이트 | 공식 공지 API(제목·200자 요약)와 런치풀 API. 공지 본문 페이지는 프로그램 접속이 차단됨(403) |
| OKX | 공식 공지 API |
| 바이낸스·업비트 | 웹사이트가 쓰는 공지 데이터 |
| 빗썸·코인원 | 공지 목록 페이지 |
| 업비트·빗썸·코인원·코빗·고팍스 | Google 뉴스 RSS (보조, 3시간마다) |

## 설치 (한 번만)
1. GitHub에서 **Public** 저장소 생성 (예: `coin-event-board`) 후 이 폴더 내용을 올린다.
2. **Settings → Pages** → Source: `Deploy from a branch` → Branch: `main`, 폴더 `/docs` → Save.
3. **Settings → Actions → General → Workflow permissions** → `Read and write permissions` → Save.
4. (알림) **Settings → Secrets and variables → Actions → New repository secret**
   - `TELEGRAM_BOT_TOKEN`: 봇 토큰
   - `TELEGRAM_CHAT_ID`: 받을 채팅 ID
   - (선택) `ANTHROPIC_API_KEY`: 넣으면 새 이벤트마다 공지 본문을 Claude API로 요약·전략 작성 (API 요금 별도)
5. **Actions → 이벤트 수집 → Run workflow** 로 첫 실행.
6. 휴대폰 브라우저로 `https://<아이디>.github.io/<저장소명>/` 열기 → 공유 → **홈 화면에 추가**.

## 알림 규칙 (텔레그램)
- '강력추천'만 보낸다: 누구나 할 수 있고, 돈이 거의 안 들거나 달러 코인 자유 예치이며, 1인당 확정 보상이 있는 이벤트.
- 원문 정리를 통과한 뒤 보낸다. 정리 전에 마감이 하루 안으로 다가오면 '원문 확인 전' 표시를 달아 보낸다.
- 매일 09시 이후 첫 실행에서 '내일 마감'인 강력추천을 1회 알린다.

## 참고
- 참여 중/완료/관심 없음 표시는 각 기기 브라우저에만 저장됨 (저장소에 올라가지 않음).
- GitHub는 공개 저장소에서 60일간 활동이 없으면 예약 실행을 멈춘다. 이 앱은 데이터 커밋이 계속 생기므로 보통 해당되지 않지만, 멈추면 Actions 탭에서 `Enable workflow`.
