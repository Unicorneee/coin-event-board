# 이 저장소에서 작업하는 Claude에게

- **WebFetch·WebSearch로 웹 페이지를 열지 않는다.** gate.com을 WebFetch로 열면 매번 기윤에게 승인 창이 뜬다. 게이트 정보는 수집기(iMac)가 공식 API·공식 텔레그램 채널 2곳·PANews 속보에서 모은다(README '게이트 공지를 읽는 방법').
- 예외 하나: 게이트 공지 본문은 **로그인하지 않은 클라우드 브라우저(mcp__remote-browser__*)로 읽어도 된다**(기윤이 2026-12-24에 승인). `docs/gate.html` 목록에 있는 공지만, 읽기만 한다(로그인·신청·거래·Switch Site 금지). 거부·차단·사람 확인이 나오면 멈추고 사실대로 적는다. 순서는 `GATE_READ.md`.
- 토큰을 아낀다(기윤 요청): 도구 호출을 합치고, 매일 도는 작업을 새로 만들지 않는다. 자세한 규칙은 README '토큰을 아끼는 규칙'.
- 공지 정리는 `python3 scripts/notes.py next` → `finish`로만 한다. `notes.json`을 손으로 고치지 않는다.
- 코드를 고치면 `python3 tests/test_collect.py`를 통과시킨 뒤 올린다. 다음 iMac 회차의 `docs/data/status.json`에서 결과를 확인하기 전에는 '고쳤다'가 아니라 '확인 전'이라고 말한다.
- 읽기 규칙을 바꾸면 `scripts/analyze.py`의 `VERSION`을 올린다(기존 이벤트를 다시 읽게 하는 값).
- 화면(`docs/index.html`)의 이모지·버튼은 최소로, 쉬운 우리말로 쓴다.
