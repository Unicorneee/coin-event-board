# 코인 거래소 이벤트 보드 (PWA)

국내·해외 거래소 이벤트를 30분마다 자동 수집해 보여주는 개인용 웹앱.

## 동작 순서
1. **수집 (30분마다, AI 사용 없음)** — 집 iMac이 `scripts/collect.py`를 실행한다. iMac이 75분 넘게 멈추면 GitHub Actions가 대신 실행한다.
2. **자동 초안** — 공지 본문에서 기간(한국 시간)·보상·최소 과제·대상을 규칙(`scripts/analyze.py`)으로 읽어 바로 보여 준다.
3. **원문 정리 (하루 2번, 07:46·19:46)** — Claude 예약 작업이 저장소에 담긴 원문 발췌만 읽고 요약·전략을 쓴다. 인터넷 페이지는 열지 않으므로 승인 창이 뜨지 않는다.
4. **검사 후 저장** — `scripts/notes.py`가 숫자가 원문에 있는지, 한국 제외 공지인지, 강력추천 조건에 맞는지 확인하고 통과한 것만 `notes.json`에 저장한다. 원문이 바뀌면 이전 정리본을 보여 주면서 다시 정리한다(강력추천은 그동안 해제).
5. **자동 점검** — `scripts/audit.py`가 매 수집 끝에 건수 급감·기간 불일치·중복·정리 지연 등을 확인해 앱의 '수집 상태'에 표시한다.

| 경로 | 역할 |
|---|---|
| `docs/index.html` | 웹앱 화면 (GitHub Pages) |
| `docs/data/events.json` | 이벤트 목록 |
| `docs/data/notes.json` | 원문을 읽고 쓴 정리본 (검사 통과분) |
| `docs/data/fetch_queue.json` | 정리할 공지와 원문 발췌 (수집기가 매번 새로 만듦) |
| `docs/data/fetched_bodies.json` | 수집기가 직접 못 읽는 공지 본문 |
| `docs/data/status.json` | 거래소별 수집 결과와 자동 점검 결과 |
| `docs/data/gate_extra.json` | 게이트 공지별 중문 요약·공식 채널 글·속보 (수집기가 이어 붙임) |
| `docs/data/ex_status.json` | 거래소 영업 중단·이름 변경 같은 안내 (직접 확인해 적음) |
| `docs/data/skip.json` | 읽어 보고 제외한 공지와 이유 |
| `tests/` | `python tests/test_collect.py` (네트워크 없이 검증 + 실제 공지 정답지) |

## 수집 경로
| 거래소 | 방식 |
|---|---|
| 바이빗 | 공식 공지 API + Launchpool·Token Splash·Puzzle Hunt API |
| 비트겟 | 공식 공지 API + 진행 중 프로모션 목록 |
| 게이트 | 공식 공지 API + 런치풀 API + 공식 텔레그램 채널 2곳 + PANews 속보 (아래 '게이트 공지를 읽는 방법') |
| OKX | 공식 공지 API |
| 바이낸스·업비트 | 웹사이트가 쓰는 공지 데이터 |
| 빗썸·코인원 | 공지 목록 페이지 |
| 디지털엑스(옛 코빗)·고팍스 | 웹사이트가 쓰는 공지 데이터 |
| 업비트·빗썸·코인원·디지털엑스·고팍스 | Google 뉴스 RSS (보조, 3시간마다) |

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

## 게이트 공지를 읽는 방법
공지 본문 페이지는 프로그램 접속이 막혀 있고(403), 사람이 여는 도구로 열면 매번 승인 창이 뜬다. 그래서 아래 네 곳만 읽는다. 모두 로그인·키·승인이 필요 없고 AI 사용량도 들지 않는다.

| 순서 | 자료 | 얻는 것 |
|---|---|---|
| 1 | 공식 API `ann/list_article` (영문·중문) | 제목, 200자 요약, 게시 시각 |
| 2 | 공식 채널 `t.me/s/GateOfficialNews` | 영문 안내 글, 기간 |
| 3 | 공식 중문 채널 `t.me/s/GateZhNews` | 큰 행사의 기간 |
| 4 | PANews 속보 검색 (게이트 공식 발표 인용, 1~3에 기간이 없을 때만) | 캔디드롭·상장 행사의 기간 |

- 공지와 글은 공지 주소 → 캔디드롭 회차·코인 이름 → 제목 낱말 순으로 맞추고, 확실하지 않으면 잇지 않는다.
- 네 곳 모두에 기간이 없으면 '기간 미확인'으로 표시하고, 공지일부터 23일이 지나면 목록에서 내린다(과거 게이트 이벤트 57건의 90%가 23일 안에 끝남).
- 캔디드롭 목록 API는 문서에 '로그인 불필요'로 적혀 있지만 실제로는 회원 키를 요구한다(2026-12-24 확인).
