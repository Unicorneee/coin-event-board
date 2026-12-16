# 코인 거래소 이벤트 보드 (PWA)

국내·해외 거래소 이벤트를 30분마다 자동 수집해 보여주는 개인용 웹앱. **수집에 AI 토큰을 쓰지 않음.**

## 구성
| 경로 | 역할 |
|---|---|
| `.github/workflows/collect.yml` | 30분마다 수집기 실행 → 결과를 `docs/data/`에 커밋 |
| `scripts/collect.py` | 거래소별 수집·이벤트 필터·기간 추출·전략 템플릿·텔레그램 알림 |
| `docs/` | 웹앱 화면 (GitHub Pages로 공개) |
| `docs/data/events.json` | 이벤트 목록 (초기 18건은 수동 정리본) |
| `docs/data/status.json` | 거래소별 수집 성공·실패 기록 (앱의 '수집 상태' 버튼) |
| `tests/test_collect.py` | 네트워크 없이 로직 검증: `python tests/test_collect.py` |

## 수집 경로
| 거래소 | 방식 | 안정성 |
|---|---|---|
| 바이빗 | 공식 공지 API (`/v5/announcements/index`, latest_activities) | 높음 |
| 비트겟 | 공식 공지 API (`/api/v2/public/annoucements`, latest_news) | 높음 |
| 바이낸스 | 웹사이트 내부 피드 (비공식) | 중간 — 구조 변경 시 실패 가능 |
| 게이트·빗썸·코인원 | 공지 목록 페이지 읽기 | 중간 |
| 업비트 | 웹 내부 API | 낮음 — 해외 서버 차단 가능성 |
| OKX | 공지 페이지 읽기 (실험적) | 낮음 |
| 업비트·빗썸·코인원·코빗·고팍스 | Google 뉴스 RSS (최근 7일 보도) | 보조 경로 |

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

## 알림 규칙
- 새 이벤트 발견 시 즉시 (첫 실행은 기존 목록을 알리지 않음)
- 매일 09시(KST) 이후 첫 실행에서 '내일 마감' 목록 1회

## 참고
- 참여 중/완료/관심 없음 표시는 각 기기 브라우저에만 저장됨 (저장소에 올라가지 않음).
- GitHub는 공개 저장소에서 60일간 활동이 없으면 예약 실행을 멈춘다. 이 앱은 데이터 커밋이 계속 생기므로 보통 해당되지 않지만, 멈추면 Actions 탭에서 `Enable workflow`.
