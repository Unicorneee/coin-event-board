"""공지 글에서 사실을 뽑는다: 보상, 최소 거래량·매수액, 신규·복귀·친구·VIP 조건, 한국 제외, 신청 마감."""
from __future__ import annotations

import datetime as dt
import html
import re


# ─────────────── 조건 추출 ───────────────
def _num(s: str) -> float:
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return 0.0


def _fmt(x: float) -> str:
    r = f"{x:,.0f}" if x >= 100 else (f"{x:,.2f}" if x >= 1 else f"{x:.4f}")
    return re.sub(r"(\.\d*?)0+$", r"\1", r).rstrip(".") if "." in r else r


def clean_body(text: str, title: str = "") -> str:
    """본문 앞 메뉴·뒤 관련 공지 목록·심의필 문구를 잘라 오판(보상·순위·기간)을 막는다."""
    t = html.unescape(html.unescape(text or "")).replace("\xa0", " ")  # '&nbsp;'가 글자로 남아 날짜를 못 읽던 문제
    if title and len(title) >= 12:  # 본문 시작 = 제목 바로 뒤에 게시일이 붙은 곳 (메뉴·탭의 제목 반복은 건너뜀)
        key = re.escape(re.sub(r"\s+", " ", title)[:30])
        flat = re.sub(r"\s+", " ", t)
        starts = [m.start() for m in re.finditer(key, flat) if re.match(r".{0,60}?20\d\d[-./]\d{1,2}[-./]\d{1,2}", flat[m.end():m.end() + 90])]
        if starts:
            t = flat[starts[0]:]
    for cut in ("목록 공유하기", "목록으로", "Related Articles", "Related articles", "Related announcements", "Latest Activities",
                "Was this helpful", "Was this article helpful", "Share this article", "About Bitget", "이전글", "다음글"):
        i = t.find(cut)
        if i > 200:
            t = t[:i]  # 앞에서 자른 뒤에도 다음 컷을 계속 적용 → 결과적으로 가장 이른 지점
    t = re.sub(r"(20\d\d-\d\d-\d\d \d\d:\d\d) \d+ \d+ Share\b", r"\1", t)  # 비트겟 댓글·조회수
    return re.sub(r"(준법감시인 )?심사필[^)\n]{0,40}\([^)]*\)", "", t)


STABLE = r"USDT|USDC|FDUSD|USD1|USDe|USDS|USDG|USDGO|RLUSD|GUSD|\bU\b"


def _segments(t: str) -> list:
    """문장·과제 단위로 나눔. 과제마다 대상(친구·복귀·신규)과 조건이 달라서 한꺼번에 읽으면 남의 조건을 내 조건으로 오해한다."""
    t = re.sub(r"\b(min|max|approx|vs|e\.g|i\.e|No)\.\s", r"\1 ", t)
    return [x.strip() for x in re.split(r"(?<=[.;!?])\s+|\s(?=(?:Event|Task|Reward|Activity|Campaign|Promotion|Reward pool)\s?\d\b)", t) if x.strip()]


RANK = re.compile(r"leaderboard|\brank(?:s|ed|ing|ings)?\b|\btop \d+|순위|랭킹", re.I)
FRIEND = re.compile(r"\b(?:referr\w+|referees?|friends?|invit\w+)\b|추천인|친구", re.I)
BACK = re.compile(r"returning (?:users?|traders?)(?: only)?|복귀 (?:고객|회원)", re.I)
NEWBIE = re.compile(r"\bnew (?:\w+ ){0,2}(?:users?|traders?)\b|first[- ]time|never (?:traded|used)|신규", re.I)
DORMANT_TITLE = r"welcome back|comeback|returning|return for|restart|다시 오신|휴면"


def _volumes(t: str) -> list:
    n, u = r"\$?([\d,]+(?:\.\d+)?)", r"\s?(USDT|USDC|USDx|USD)\b"
    found = []
    m = re.search(n + r", (?:[\d,]+,? )?(?:and|or) [\d,]+\s?(USDT|USDC|USD) in (?:\w+ ){0,3}volume", t, re.I)  # "300, 2,000, and 5,000 USDT in … volume"
    if m and _num(m.group(1)) >= 10:
        found.append((_num(m.group(1)), m.group(2).upper()))
    for pat in (r"(?:minimum|min\.?|at least)\s(?:cumulative |total |eligible |net |daily |single )*(?:trading |trade |spot |futures |purchase )*(?:volume|amount)?(?: of| requirement)?[:\s]*" + n + "(?:" + u + ")?",
                r"(?:trades?|trading volume of|volume of|volume|each|every)\s(?:at least\s)?" + n + u,
                n + u + r" (?:in |of )?(?:\w+ ){0,3}?volume\b",
                r"(?:trade|every|each) " + n + r"() (?:in |of )?(?:\w+ ){0,2}?volume\b"):
        for m in re.finditer(pat, t, re.I):
            v, unit = _num(m.group(1)), (m.group(2) or "USDT")
            before, after = t[max(0, m.start() - 45):m.start()].lower(), t[m.end():m.end() + 30].lower()
            if v < 10 or (not m.group(2) and "$" not in m.group(0) and not re.search(r"volume", m.group(0), re.I)):
                continue
            if re.search(r"(?:deposit|hold(?:ing)?s?|subscri\w+|stake|premium|balance|invest\w*|순입금|purchase|(?:card|point|ticket)s? per)\W*(?:\w+\W+){0,3}$", before) or \
                    re.match(r"\W*(?:in |of )?(?:holdings?|net deposit|deposit|worth of rewards|position|voucher|prize|pool|bonus|stable)", after):
                continue
            found.append((v, unit.upper().replace("USDX", "USDx")))
    return found


def min_volume(t: str, title: str = ""):
    """내가 할 '가장 작은 거래 과제'의 금액. 친구·복귀 이용자·순위 경쟁에만 걸린 조건, 입금·보유 금액, 보상 금액은 제외."""
    # "first trade 50 USDT, cumulative 2,000 USDT" → 둘 다 채워야 하므로 누적 금액이 실제 조건
    t = re.sub(r"first (?:\w+ ){0,3}?(?:trade|swap) (?:of |at least )*\$?[\d,]+(?:\.\d+)?\s?(?:USDT|USDC|USD)?,? (?:and )?(?:a )?cumulative (?:volume |total )?(?:of )?(?:at least )?\$?([\d,]+)\s?(?:USDT|USDC|USD)?",
               r"cumulative volume of \1 USDT", t, flags=re.I)
    own, newbie = [], []
    for seg in _segments(t):
        if FRIEND.search(seg) or RANK.search(seg) or (BACK.search(seg) and not re.search(DORMANT_TITLE, title, re.I)):
            continue
        only_new = NEWBIE.search(seg) and not re.search(r"new and existing|existing and new|all users|open to new", seg, re.I)
        (newbie if only_new else own).extend(_volumes(seg))
    return min(own) if own else (min(newbie) if newbie else None)


def min_volume_krw(t: str):
    won = [_num(a) * {"천": 1e3, "만": 1e4, "억": 1e8}.get(b, 1) for seg in _segments(t) if not RANK.search(seg)
           for a, b in re.findall(r"([\d,]+(?:\.\d+)?)\s?(천|만|억)?\s?원 이상 (?:거래|매수)", seg)]
    return (min(won), "KRW") if won else None


def buy_min(t: str) -> float:
    """카드·환전·P2P로 '코인 사기'가 과제인 경우의 최소 금액(달러)."""
    v = [_num(x) for p in (r"(?:buy|purchase)(?: at least)? \$?([\d,]+)(?:\s?USDT?)? (?:worth )?of crypto",
                           r"(?:crypto purchase|fiat deposit|fiat conversion|buy crypto|p2p (?:buy|purchase|deposit))s? of (?:at least )?\$?([\d,]+)")
         for seg in _segments(t) if not RANK.search(seg) for x in re.findall(p, seg, re.I)]
    v = [x for x in v if x >= 5]
    return min(v) if v else 0


# 한국 이용자를 명시적으로 제외한 공지 (북한 '…People's Republic of Korea'는 제외)
_KR = r"(?:South Korea|Korea \(South\)|Korea, Republic of|(?<!People’s )(?<!People's )(?<!Peoples )Republic of Korea)"
KOREA_OUT = re.compile(r"(?:ineligible|not eligible|exclud\w+|restricted|prohibited|not available|unavailable|cannot (?:join|participate)|not open|unable to)[^.]{0,900}?" + _KR
                       + r"|" + _KR + r"[^.]{0,200}?(?:ineligible|not eligible|excluded|restricted|cannot (?:join|participate)|not available)"
                       r"|한국 (?:거주자|이용자|사용자)[^.]{0,30}(?:제외|불가|참여할 수 없)", re.I)


# ─────────────── 보상 문구 (한국어로 통일) ───────────────
_NOT_COIN = r"(?!(?:UTC|KST|VIP|API|APR|APY|AM|PM|ETF|CFD|AI|KYC|FAQ|TV|NEW|TO|ON|IN|OF|OR|AND|PRO|II|III)\b)"
_AMT = (r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:K|M|Million)\b)?(?: (?:worth of|in) " + _NOT_COIN + r"(?-i:[A-Z][A-Za-z0-9]{1,9})\b)?"
        r"|\d[\d,]*(?:\.\d+)?\s?(?:K |M |Million |만 ?|억 ?)?(?:USDx\b|" + _NOT_COIN + r"(?-i:[A-Z][A-Z0-9]{0,9})\b|만원|억원|원|포인트))")


def _amt(x: str) -> str:
    x = re.sub(r"\s+", " ", x.strip())
    m = re.match(r"\$\s?([\d,.]+)(\s?(?:K|M|Million))?(?: (?:worth of|in) (\w+))?$", x)
    if m:
        k = {"k": 1e3, "m": 1e6, "million": 1e6}.get((m[2] or "").strip().lower(), 1)
        return f"${_num(m[1]) * k:,.10g}".replace(".0", "") + (f" 상당 {m[3]}" if m[3] else "")
    m = re.match(r"([\d,.]+)\s?(K|M|Million) (\w+)$", x)
    if m:
        return f"{_num(m[1]) * {'k': 1e3, 'm': 1e6, 'million': 1e6}[m[2].lower()]:,.0f} {m[3]}"
    m = re.match(r"([\d,.]+)\s?([A-Za-z]\w*)$", x)
    return f"{m[1]} {m[2]}" if m and m[2] != "P" else x


def reward_of(title: str, text: str = "") -> str:
    """제목 → 본문 순으로 보상을 읽어 '총 …', '1인 최대 …', '최대 연 …%' 형태로 통일. 못 읽으면 빈 문자열."""
    tt = re.sub(r"\s+", " ", re.sub(r"\S*\.\.\.$|…$", "", title or "")).strip()
    body = re.sub(r"\s+", " ", text or "")[:6000]
    out = []
    m = re.search(r"(\d+(?:\.\d+)?)\s?% (?:APR|APY)|(?:APRs?|APYs?|yield|이율)[^\d%]{0,24}(\d+(?:\.\d+)?)\s?%|연\s?(\d+(?:\.\d+)?)\s?%", tt, re.I)
    if m:
        out.append(f"최대 연 {float(next(g for g in m.groups() if g)):g}%")
    m = re.search(r"(extra |추가 )?(\d+(?:\.\d+)?)\s?%\s?(?:\w+ )?(?:cashback|캐시백)", tt, re.I)
    if m:
        out.append(f"{'추가 ' if m[1] else ''}{float(m[2]):g}% 캐시백")
    m = re.search(r"(\d+)\s?% (?:less in fees|off (?:on )?(?:trading )?fees|fee (?:discount|reduction))", tt, re.I)
    if m:
        out.append(f"수수료 {m[1]}% 할인")
    ko = bool(re.search(r"[가-힣]", tt))
    share = re.search(r"(?:share(?: of| in| a| the| up to)*|pool of|worth|win from a|총)\s(" + _AMT + r")", tt, 0 if ko else re.I)
    each = re.search(r"(?:up to|max\.?|maximum of|최대)\s(?:an extra )?(" + _AMT + r")", tt, re.I)
    if share and each and share.start(1) == each.start(1) and re.match(r"\s(?:per|each)\b", tt[each.end():], re.I):
        share = None
    pool = share or re.search(r"(" + _AMT + r")\s(?:prize pool|reward pool|rewards?\b|to share|up for grabs|airdrop|in (?:\w+ )?(?:rewards|prizes)|경품)", tt, re.I) or \
        re.search(r"get (?!up to)(" + _AMT + r") (?:airdrop|to share)", tt, re.I)
    if pool and not share and each and pool.start(1) == each.start(1):
        pool = None  # 'Unlock Up to 100 USDT in Rewards' = 총액이 아니라 최대 보상
    if pool:
        more = re.match(r"\s?(?:&|\+|및|and)\s?(" + _AMT + r")", tt[pool.end(1):])
        out.append("총 " + _amt(pool[1]) + (" + " + _amt(more[1]) if more else ""))
    if each and not (pool and pool.start(1) == each.start(1)):
        per = re.match(r"\s(?:per|each)\b", tt[each.end():], re.I)
        out.append(("1인 " if per else "") + "최대 " + _amt(each[1]))
    if not out:
        m = re.search(r"(?:up to|as high as)\s(\d+(?:\.\d+)?)\s?% (?:APR|APY)", body, re.I)
        if m:
            out.append(f"최대 연 {float(m[1]):g}%")
        m = re.search(r"\bshare (?:of |a |the |a total of )?(" + _AMT + r")", body, re.I) or re.search(r"(?:shared|total|combined) (" + _AMT + r") pool", body, re.I)
        pools = re.findall(r"(?:total |prize |reward |rewards |campaign |airdrop )+pool(?: of|:| up to| is)?\s(" + _AMT + r")", body, re.I) + re.findall(r"(" + _AMT + r")\s(?:prize|reward) pool", body, re.I)
        if m or (len(set(pools)) == 1 and (len(pools) < 3 or re.search(r"from (?:a|the) " + re.escape(pools[0]), body))):  # 과제별 풀이 여러 개면 총액으로 쓰지 않음
            out.append("총 " + _amt(m[1] if m else pools[0]))
        for m in re.finditer(r"(?:up to|max(?:imum)?(?: of)?(?: up to)?|capped at|1인당? 최대)\s?(" + _AMT + r")(?: [a-z-]+){0,5}? ?(?:per (?:user|person|participant|trader)|까지)", body, re.I):
            if not re.search(r"APR|subscri|deposit|stak|fixed[- ]term|hold", body[max(0, m.start() - 70):m.start()], re.I) and not re.match(r" (?:is|are) counted", body[m.end():]):
                out.append("1인 최대 " + _amt(m[1]))
                break
    if not out:
        m = re.search(r"\bup to (" + _AMT + r") in ", body, re.I)
        if m:
            out.append("최대 " + _amt(m[1]))
    if not out:  # 제목의 단순 금액: '10 USDT for Your First Comment', 'Earn $100 Daily'
        m = re.search(r"(?:earn|win|get|claim|unlock)\s(" + _AMT + r")( daily)?|(" + _AMT + r") (?:for|on) your first", tt, re.I)
        if m:
            out.append(("하루 " if m[2] else "") + _amt(m[1] or m[3]))
    return " · ".join(dict.fromkeys(out))


def signals(text: str, title: str = "") -> dict:
    t = re.sub(r"\s+", " ", re.sub(r"(\*\*|~~|__)", "", f"{title} {clean_body(text, title)}"))[:25000]
    t = re.sub(r"(?<=[.;:])[^.;:]{0,120}\b(?:does not (?:say|state|define|mention|explain)|not stated|no new-user)\b[^.;]{0,120}[.;]", " ", t)
    low = t.lower()
    s = {}
    s["korea_out"] = bool(KOREA_OUT.search(re.sub(r"\s+", " ", f"{title} {text}")))
    s["new_only"] = bool(re.search(
        r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) new users|new users? only|only new users|new users who (?:have )?(?:registered|signed up|sign up)|never (?:traded|deposited|subscribed|staked)|"
        r"first[- ]time (?:users|traders)|have not (?:traded|deposited|subscribed)|신규 (?:가입자|회원|고객|유저|사용자)(?:만| 대상| 전용)|"
        r"생애 최초|거래 이력이 없는", low))
    if s["new_only"] and re.search(r"\(all users\)|all users can|open to all|모든 (?:회원|고객|사용자)|전체 (?:회원|고객)", low):
        s["new_only"], s["new_bonus"] = False, True  # 신규 전용 풀이 일부만 있는 경우
    if s["new_only"]:  # '이벤트 1만 신규 전용'처럼 일부 과제에만 걸린 경우는 신규 추가 혜택으로
        m0 = re.search(r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) (?:new |first-time )?users|never traded|new users? only|신규 (?:가입자|회원|고객|유저|사용자)", low)
        if m0 and re.search(r"(?:event|task|pool|reward) ?[1-9]|이벤트 ?[1-9]", low[max(0, m0.start() - 50):m0.start()]) and re.search(r"(?:event|task|이벤트) ?[2-9]", low):
            s["new_only"], s["new_bonus"] = False, True
    if s["new_only"] and not re.search(r"new user|newcomer|welcome|first|신규|웰컴|환영", (title or "").lower()):
        # 공지 요약에 '참여 대상' 줄이 따로 있고 거기에 신규 조건이 없으면, 본문의 신규 전용은 일부 상품에만 해당
        m = re.search(r"\b(?:who|eligibility):\s?(.{20,400}?)(?:\s[A-Z][a-z]+(?: \d)?(?: \w+)?:|$)", t)
        m = m or re.search(r"\b(?:Who|Eligibility):\s?(.{20,400}?)(?:\s[A-Z][a-z]+(?: \d)?(?: \w+)?:|$)", t)
        if m and not re.search(r"new|first|never|not (?:previously )?(?:traded|used)|registered", m.group(1).lower()):
            s["new_only"], s["new_bonus"] = False, True
    if s["new_only"] and re.search(r"only new users?[^.]{0,140}(?:claim|join|get|eligible for) (?:event|task|reward) ?[1-9]", low):
        s["new_only"], s["new_bonus"] = False, True
    if s["new_only"]:
        m = re.search(r"(?:only|open|exclusive(?:ly)?)(?: only)? (?:to|for) new users|new users? only|신규 (?:가입자|회원|고객)?\s?(?:만|대상|전용)|생애 최초|이용 이력이 없는", low)
        if m and re.search(r"추가|bonus|extra|additional|보너스", low[max(0, m.start() - 80): m.end() + 80]) \
                and not re.search(r"신규|new user|welcome|웰컴|환영", (title or "").lower()):
            s["new_only"], s["new_bonus"] = False, True
    s["lock"] = bool(re.search(r"locked (?:product|staking|savings|earn)|lock(?:-up)? period|lock-?up: ?\d|fixed[- ]term|early redemption|락업|중도 해지 불가", low))
    s["first_come"] = bool(re.search(r"first[- ]come|선착순", low))
    s["lottery"] = bool(re.search(r"lucky draw|raffle|random(?:ly)? (?:selected|draw)|추첨|랜덤박스|mystery box", low))
    # 본문 각주의 '리더보드·순위' 언급 오판 방지: 2회 이상 나올 때만 순위형으로 봄
    s["leaderboard"] = len(re.findall(r"leaderboard|top \d[\d,]* (?:users|traders|participants)|ranked by|ranking|순위|랭킹|top \d+ 트레이딩", low)) >= 2
    s["dormant_only"] = bool(re.search(r"(?:최근|지난) \d+\s?(?:년|개월)간? 거래 ?이력(?:이)? 없는|휴면 (?:고객|회원)|다시 오신|comeback users?|returning users?|welcome back|last \w+ trade was more than \d+ days|haven't traded (?:in|for)|(?:no|made no) [\w ]{0,20}(?:trades?|trading) (?:for|in)(?: the past)? \d+ (?:consecutive )?days", low))
    s["pro_rata"] = bool(re.search(r"(?:trade|trading|stake|deposit) to share|pro[- ]rata|proportional(?:ly)?|based on (?:your )?(?:share of |proportion of )?(?:the )?(?:total )?(?:eligible )?(?:trading )?volume|비례 (?:배분|지급)", low))
    s["cashback"] = bool(re.search(r"cashback|캐시백", (title or "").lower()))
    s["auto_entry"] = bool(re.search(r"신청(?:이|을)? 없어도|자동으로 참여|자동 참여|no registration (?:is )?required|automatically (?:enrolled|entered|participate)", low))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s?(천|만|억)?\s?원 이상 순입금", t)
    if m:
        s["min_deposit"] = _num(m.group(1)) * {"천": 1e3, "만": 1e4, "억": 1e8}.get(m.group(2) or "", 1)
        m2 = re.search(r"(?:순입금액|인정 금액)의 ([\d.]+)\s?%", t)
        if m2:
            s["deposit_pct"] = float(m2.group(1))
    s["quiz"] = bool(re.search(r"\bquiz\b|word of the day|learn (?:&|and) earn|퀴즈", low))
    s["kyc"] = bool(re.search(r"identity verification|kyc|verified users|고객확인|본인인증", low))
    s["zero_fee"] = bool(re.search(r"(?<!non-)(?:zero|0)[- ](?:trading |spot )?fees?\b|fee[- ]free|수수료 (?:무료|0)", (title or "").lower())
                         or re.search(r"enjoy (?:zero|0) (?:\w+ ){0,3}fees?", low))
    vol = min_volume_krw(t) or min_volume(t, title)
    if vol:
        s["min_volume"] = vol
    if buy_min(t):
        s["buy"] = buy_min(t)
    # '이벤트 3은 복귀 이용자만'처럼 일부 과제에만 걸린 조건은 전체 조건으로 보지 않음
    if s["dormant_only"] and not re.search(DORMANT_TITLE, (title or "").lower()):
        m = re.search(r"comeback users?|returning users?|welcome back|last \w+ trade was more than|휴면|거래 ?이력(?:이)? 없는", low)
        if m and re.search(r"(?:event|task|pool|reward|이벤트) ?[1-9]", low[max(0, m.start() - 45):m.start()]) and re.search(r"(?:event|task|reward|이벤트) ?[2-9]", low):
            s["dormant_only"], s["dormant_bonus"] = False, True
    # 거래소 신규가 아니라 '그 상품을 처음 쓰는 사람' (기존 회원도 대상이 될 수 있음)
    s["first_product"] = bool(re.search(r"never (?:traded|used|staked|subscribed)|have not (?:previously )?(?:traded|used)|first[- ]time (?:users|traders|lead)", low))
    # 큰손 전용: 예치·전환 최소 금액이 큰 경우
    big = [_num(x) for x in re.findall(r"minimum (?:conversion|subscription|investment|deposit) (?:size|amount)[:\s]*\$?([\d,]+)\s?(?:USDT|USDC|USD)", t, re.I)]
    big += [_num(x) for x in re.findall(r"net deposits?\)?[^.]{0,40}?USDT ([\d,]+)", t, re.I)]
    big += [_num(x) for x in re.findall(r"net deposit.{0,300}?≥ ?([\d,]+) USDT", t, re.I)]
    big += [_num(x) for x in re.findall(r"net deposit (?:of )?(?:at least |a minimum of |over )\$?([\d,]+)\s?(?:USDT|USDC|USD)", t, re.I)]
    if big and min(big) >= 10_000:
        s["whale"] = min(big)
    s["selected"] = bool(re.search(r"only selected (?:eligible )?users|open only to specific user groups|invited users only|초대받은 (?:고객|회원)만", low))
    m = re.search(r"min(?:imum)?\.? (?:daily )?(?:qualifying )?hold(?:ing)? (?:value|amount)[:\s]*(?:USD|USDT)?\s?([\d,]+)", t, re.I)
    if m:
        s["min_hold"] = _num(m.group(1))
    m = re.search(r"(?:maximum|max\.?) (?:reward|rewards|airdrop)(?: per user| per participant)?( per (?:UTC )?day)?[:\s]*([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})", t, re.I)
    if m:
        s["cap_reward"] = (_num(m.group(2)), m.group(3) + (" /일" if m.group(1) else ""))
        m = None
    m = m or \
        re.search(r"(?:up to|capped at|maximum of)\s([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8}) per (?:user|participant|person)", t) or \
        re.search(r"1인(?:당)? 최대\s?([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8}|원)", t)
    if m and "cap_reward" not in s:
        s["cap_reward"] = (_num(m.group(1)), m.group(2))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s?%\s?(?:APR|APY|연)", t) or re.search(r"연(?:이율)?\s?([\d.]+)\s?%", t) or \
        re.search(r"(?:APRs?|APYs?):? (?:up to |as high as |of )?([\d.]+)\s?%", t)
    if m and not re.search(r"example|assum|illustrat|suppose|예시|가정", t[max(0, m.start() - 220):m.start()], re.I):  # 계산 예시에 쓴 이율은 실제 이율이 아님
        s["apr"] = _num(m.group(1))
    m = re.search(r"Tier \d+\s?[-–]\s?([\d,]+)\s?([A-Z]{2,8})", t) or \
        re.search(r"(?:up to|maximum|cap(?:ped)? (?:at|of))\s([\d,]+)\s?([A-Z]{2,8})\s(?:subscription|deposit|staking|per user)", t, re.I) or \
        re.search(r"1인 최대\s?([\d,]+)\s?([A-Z]{2,8}) (?:예치|스테이킹)", t)
    if m:
        s["apr_cap"] = (_num(m.group(1)), m.group(2))
    m = re.search(r"(?:total |prize )?(?:reward )?pool of ([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})|share (?:a total of |up to )?([\d,]+(?:\.\d+)?)\s?([A-Z]{2,8})", t, re.I)
    if m:
        s["pool"] = (_num(m.group(1) or m.group(3)), (m.group(2) or m.group(4)))
    return s


# ─────────────── 전략·판정 ───────────────
def reg_deadline(text: str):
    """참여 신청 마감일 (이벤트 종료일과 다를 때가 많음). 없으면 None."""
    m = re.search(r"(?:신청|등록|응모|registration)\s?(?:기간|마감|deadline|period)?\s?[:：]?[^~\n]{0,40}~\s?(20\d\d)-(\d\d)-(\d\d)", re.sub(r"\s+", " ", clean_body(text)), re.I)
    try:
        return dt.date(*map(int, m.groups())) if m else None
    except ValueError:
        return None
