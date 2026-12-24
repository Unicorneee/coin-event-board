# 이 저장소에서 작업하는 Claude에게

- **웹 페이지를 여는 도구(WebFetch·WebSearch·브라우저)를 쓰지 않는다.** gate.com은 열 때마다 기윤에게 승인 창이 뜬다. 게이트 정보는 수집기(iMac)가 공식 API·공식 텔레그램 채널 2곳·PANews 속보에서 모은다(README '게이트 공지를 읽는 방법').
- 공지 정리는 `python3 scripts/notes.py next` → `save`로만 한다. `notes.json`을 손으로 고치지 않는다.
- 코드를 고치면 `python3 tests/test_collect.py`를 통과시킨 뒤 올린다. 다음 iMac 회차의 `docs/data/status.json`에서 결과를 확인하기 전에는 '고쳤다'가 아니라 '확인 전'이라고 말한다.
- 읽기 규칙을 바꾸면 `scripts/analyze.py`의 `VERSION`을 올린다(기존 이벤트를 다시 읽게 하는 값).
- 화면(`docs/index.html`)의 이모지·버튼은 최소로, 쉬운 우리말로 쓴다.
