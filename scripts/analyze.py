"""공지 글 → 기간·사실·판정. 아래 네 파일을 한 이름(AZ)으로 묶는 창구라 고칠 것이 없다.
  times.py   날짜·시각 읽기
  facts.py   보상·조건 읽기
  judge.py   판정·전략, VERSION
  notekey.py 원문 발췌와 변경 비교
"""
from facts import clean_body, KOREA_OUT, min_volume, reg_deadline, reward_of, signals  # noqa: F401
from judge import build_strategy, FOREIGN, pool_strategy, VERSION  # noqa: F401
from notekey import note_key, note_text, same_source, strip_links  # noqa: F401
from times import end_time, extract_times, kst_period, round_times  # noqa: F401
