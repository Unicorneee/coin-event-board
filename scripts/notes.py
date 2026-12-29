"""공지 정리(notes) — Claude가 공지 원문을 읽고 쓴 한국어 요약·전략을 '검사한 뒤에만' 저장한다.

규칙(정규식)만으로는 영문 공지의 조건을 자주 잘못 읽어서, 규칙 결과는 '초안'으로만 쓰고
원문을 직접 읽은 정리본(notes.json)이 있으면 그것을 화면에 보여 준다. 원문은 수집기가 fetch_queue.json 에 담아 둔
발췌를 쓴다. 게이트만 공개 목록에 200자 요약뿐이라, 공지 본문의 사실만 옮긴 요점(body)을 먼저 저장한다.

  python3 scripts/notes.py finish 파일.json [--ask N] [--web N]  검사·저장·커밋·올리기를 한 번에 (호출 횟수를 줄여 토큰을 아낌)
  python3 scripts/notes.py gate [all]      본문을 아직 못 읽은 게이트 공지 번호를 출력 (비추천은 빼고, all이면 전부)
  python3 scripts/notes.py body 파일.json  읽어 온 게이트 공지 본문 요점을 검사해 docs/data/fetched_bodies.json에 저장하고 대기열에 넣음
  python3 scripts/notes.py next [개수]     정리할 공지와 원문 발췌를 출력
  python3 scripts/notes.py save 파일.json  검사 후 docs/data/notes.json 에 저장 (문제 있는 항목은 이유를 출력하고 저장하지 않음)

파일.json 형식: {"<id>": {"title": 한글 제목, "reward": 보상, "who": 대상, "how": 할 일, "summary": 한 줄 결론,
  "capital": 비용 대 보상, "why": [근거], "risks": [위험], "verdict": "추천|선택|소액만|비추천", "must": false,
  "period": "2026-12-16 09:00 ~ 2026-12-31 23:59"}}   ← period는 기간이 '원문에 없음'으로 나왔지만 발췌에 적혀 있을 때만 (한국 시간)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as AZ  # noqa: E402
from analyze import KOREA_OUT  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "docs" / "data"
KST = dt.timezone(dt.timedelta(hours=9))
VERDICTS = ("추천", "선택", "소액만", "비추천")
LIMIT = {"title": 60, "reward": 90, "who": 90, "how": 170, "summary": 110, "capital": 170}
UNIT = {"천": 1e3, "만": 1e4, "억": 1e8, "k": 1e3, "m": 1e6, "b": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9}
# 강력추천을 막는 조건 (원문에 하나라도 있으면 '강력추천' 불가)
VETO = re.compile(r"net deposit|순입금|lock-?up|locked product|fixed[- ]term|early redemption|락업|new users? only|only (?:available |open )?(?:to|for) new users|신규 (?:회원|가입자|고객)|"
                  r"first[- ]come|선착순|lucky draw|raffle|추첨|mystery box|leaderboard|ranking|순위|\bVIP ?\d|invited users|share (?:a|the|of)|split equally|proportion", re.I)


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


_N = r"(\d[\d,]*(?:\.\d+)?)"
MONTH = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _val(x: str) -> float:
    return float(x.replace(",", "").rstrip(".") or 0)


def numbers(text: str) -> set:
    """원문 속 숫자를 값으로 모음: '$1M'=1000000, '349.8 Million'=349800000, '1,000'=1000, 'Dec 5'→12와 5, '2.5만'=25000."""
    text = text or ""
    out = {float(MONTH[m[:3].lower()]) for m in re.findall(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\b", text)}
    for m in re.finditer(_N + r"\s?(천만|천|만|억|[kKmMbB](?![A-Za-z])|thousand|million|billion)?", text, re.I):
        v = _val(m[1])
        out.add(round(v, 6))
        if m[2]:
            out.add(round(v * (1e7 if m[2] == "천만" else UNIT[m[2].lower()]), 6))
    return out


def unknown_numbers(note_text: str, source: str) -> list:
    """정리본에만 있고 원문에는 없는 숫자 (지어낸 숫자·옮겨 적기 실수를 잡는다). 10 이하의 정수는 단계·횟수 표현이라 제외."""
    have, bad = numbers(source), []
    pat = _N + r"\s?(천만|억|만|천)?(?:\s(\d[\d,]*(?:\.\d+)?)\s?(만|천)(?![가-힣]*\s?원?에))?"  # '7만 5천', '3억 4,980만'
    for m in re.finditer(pat, note_text or ""):
        unit = lambda u: 1e7 if u == "천만" else UNIT.get(u, 1)
        parts = [_val(m[1]) * unit(m[2])] + ([_val(m[3]) * unit(m[4])] if m[3] else [])
        cand = {round(sum(parts), 6)} if m[2] and m[3] else set()
        ok = any(c in have for c in cand) or all((v == int(v) and v <= 10) or round(v, 6) in have for v in parts)
        if not ok and note_text[m.end():m.end() + 2].strip().startswith("%") and round(parts[-1] / 100, 6) in have:
            ok = True  # '× 0.3' → 30%
        if not ok:
            bad.append(m.group(0).strip())
    return bad


PERIOD = re.compile(r"(20\d\d)-(\d\d)-(\d\d)(?: (\d\d):(\d\d))? ~ (20\d\d)-(\d\d)-(\d\d)(?: (\d\d):(\d\d))?$")


def check_period(v: str, src: str) -> str:
    """정리본의 기간이 형식에 맞고, 날짜가 원문에 있는지(한국 시간 환산으로 하루 밀리는 것까지) 확인."""
    m = PERIOD.match(v or "")
    if not m:
        return "period 형식: '2026-12-16 09:00 ~ 2026-12-31 23:59' (시각을 모르면 날짜만)"
    try:
        a, b = dt.date(*map(int, m.group(1, 2, 3))), dt.date(*map(int, m.group(6, 7, 8)))
    except ValueError:
        return "period에 없는 날짜가 있음"
    if not dt.timedelta(0) <= b - a <= dt.timedelta(days=800):
        return "period의 시작·종료 순서 확인"
    have = numbers(src)
    for d in (a, b):
        if not any(float(x.day) in have and float(x.month) in have for x in (d, d - dt.timedelta(days=1))):
            return f"period: 원문에 없는 날짜 {d}"
    return ""


# 시각은 한국 시간으로만 쓴다 (기간은 이미 환산돼 있어, 원문의 UTC 시각을 함께 적으면 어긋난 것처럼 보임)
CLOCK = re.compile(r"UTC\s?\+|\d{1,2}:\d{2}[^.]{0,14}UTC|UTC[^.]{0,14}\d{1,2}:\d{2}|UTC 기준|시간 차이")
# '대상'에 원문에 없는 자격을 붙이는 실수: (정리본 표현, 원문에 있어야 하는 표현, 이름)
WHO_ONLY = [(re.compile(r"신규|처음|첫 ?(?:이용|거래|가입)"), re.compile(r"\bnew|\bfirst|신규|처음|첫|최초|新|首", re.I), "신규·첫 이용"),
            (re.compile(r"VIP", re.I), re.compile(r"VIP", re.I), "VIP")]


def check(item: dict, n: dict) -> list:
    """정리본 1건 검사 → 문제 목록 (비어 있으면 통과)."""
    src = " ".join(str(item.get(k) or "") for k in ("title", "period", "facts", "text"))
    p = []
    for k in ("title", "reward", "who", "how", "summary", "capital"):
        v = n.get(k)
        if not isinstance(v, str) or not v.strip():
            p.append(f"{k} 비어 있음")
        elif len(v) > LIMIT[k]:
            p.append(f"{k} {len(v)}자 — {LIMIT[k]}자 이내로")
    if n.get("verdict") not in VERDICTS:
        p.append(f"verdict는 {'/'.join(VERDICTS)} 중 하나")
    for k in ("why", "risks"):
        v = n.get(k)
        if not isinstance(v, list) or not all(isinstance(x, str) and 0 < len(x) <= 110 for x in v) or len(v) > 4 or (k == "why" and not v):
            p.append(f"{k}는 110자 이내 문장 {'1~4' if k == 'why' else '0~4'}개 목록")
    if p:
        return p
    if not re.search(r"[가-힣]", n["title"] + n["summary"]):
        p.append("한국어로 써야 함")
    for k in ("title", "reward", "who", "how", "summary"):
        bad = unknown_numbers(n[k], src)
        if bad:
            p.append(f"{k}: 원문에 없는 숫자 {', '.join(bad[:5])}")
    bad = [x for w in n["why"] for x in unknown_numbers(w, src + " " + n["capital"])]
    if bad:
        p.append(f"why: 원문에 없는 숫자 {', '.join(bad[:5])}")
    if unknown_numbers(n["capital"], src) and not re.search(r"가정|약|≈", n["capital"]):
        p.append("capital: 직접 계산한 숫자에는 '약'·'≈'·'가정' 표시 필요")
    if item.get("ex") == "upbit" and re.search(r"0\.1\d*%\s*가정", n["capital"]):
        p.append("capital: 업비트 원화마켓 수수료는 0.05%로 계산")
    if any(CLOCK.search(x) for x in [n[k] for k in ("title", "reward", "who", "how", "summary", "capital")] + n["why"] + n["risks"]):
        p.append("시각은 한국 시간으로만 — 기간(KST)은 이미 한국 시간으로 바꾼 값이라 원문의 UTC 시각과 다른 것이 정상이니 UTC 시각·시간 차이는 적지 않는다")
    for say, need, name in WHO_ONLY:
        if say.search(n["who"]) and not need.search(src):
            p.append(f"who: 원문에 '{name}' 조건이 없음")
    if n.get("period"):
        bad = check_period(n["period"], src)
        if bad:
            p.append(bad)
    if KOREA_OUT.search(src) and (n["verdict"] != "비추천" or "한국" not in n["who"] + n["summary"]):
        p.append("원문이 한국 이용자를 제외함 → verdict 비추천, who에 '한국 이용자 제외' 명시")
    if n.get("must") and (n["verdict"] != "추천" or VETO.search(src)):
        p.append("must(강력추천)는 원문에 선착순·추첨·순위·신규 전용·순입금·락업·나눠 받기 조건이 하나도 없고 verdict가 추천일 때만 가능 → false로")
    return p


def queue() -> list:
    return load("fetch_queue.json", {}).get("notes", [])


ROOM = 28_000  # next가 한 번에 보여 줄 글자 수 — 출력이 잘리면 다시 읽느라 토큰이 더 든다


def waiting() -> tuple[list, list]:
    """(정리할 공지, 제목이 필요한 공지). 이 대기열이 만들어진 뒤 이미 정리한 것은 뺀다(다음 수집 전까지 대기열에 남아 있으므로)."""
    q, old, ko = load("fetch_queue.json", {}), load("notes.json", {}), load("titles_ko.json", {})
    at = str(q.get("at", "")).replace("T", " ")[:16]
    done = lambda i: (old.get(i["id"]) or {}).get("key") == i["key"] and old[i["id"]].get("at", "") >= at
    return [i for i in q.get("notes", []) if not done(i)], [t for t in q.get("titles", []) if t["url"] not in ko]


# 국내 거래소 원화마켓 수수료(비용 계산용). 해외 요율(0.1%)을 업비트에 넣어 비용이 두 배로 적힌 일이 있어 정해 둔다 (2026-08 언론 보도로 확인)
FEE = {"upbit": "업비트 원화마켓 0.05%", "bithumb": "빗썸 원화마켓 0.04%(수수료 쿠폰 등록 시)"}


def show(limit: int) -> str:
    """정리할 공지 목록. 건수(limit)와 글자 수(ROOM) 가운데 먼저 닿는 쪽에서 끊고, 남은 건수를 알려 준다."""
    (q, todo), old, out = waiting(), load("notes.json", {}), []
    for i in q[:limit]:
        t = f"\n=== {i['id']}\n제목: {i['title']}\n유형: {i.get('cat', '')} · 기간(이미 한국 시간으로 바꾼 값): {i.get('period') or '원문에 없음'}"
        if i.get("facts"):
            t += "\n공식 API 값: " + i["facts"]
        if i.get("ex") in FEE:
            t += f"\n수수료 계산 기준: {FEE[i['ex']]}"
        t += "\n원문 발췌: " + i["text"]
        if i["id"] in old:
            t += ("\n이전 정리본(원문이 바뀌었거나 내용이 더해짐 — 위 발췌와 다른 부분은 발췌대로 고치고, 이전에 확인된 내용은 유지): "
                  + json.dumps({k: old[i["id"]].get(k) for k in ("title", "reward", "who", "how", "summary", "capital", "verdict")}, ensure_ascii=False))
        if out and sum(map(len, out)) + len(t) > ROOM:
            break
        out.append(t)
    head = f"정리할 공지 {len(out)}건 (전체 대기 {len(q)}건) — 아래 발췌만 읽고, 발췌에 없는 내용은 '원문 확인'이라고 쓴다."
    if len(out) < len(q):
        head += f"\n남은 {len(q) - len(out)}건은 이번 것을 올린 뒤 next를 한 번 더 부르면 나온다."
    if todo[:40]:
        out.append(f"\n[한글 제목이 필요한 공지 {len(todo[:40])}건]\n" + "\n".join(f"{t['url']} | {t['title']}" for t in todo[:40]))
    return "\n".join([head, *out])


GATE_URL = "https://www.gate.com/announcements/article/%s"
BODY_PARTS = ("Period:", "Who:", "What to do:", "Rewards:", "Notes:")


def gate_need() -> list:
    """[(번호, 이벤트)] — 수집기가 뽑아 둔 목록에서 이미 저장한 것을 뺀다."""
    ev, have = {e.get("url"): e for e in load("events.json", [])}, load("fetched_bodies.json", {})
    return [(n, ev[GATE_URL % n]) for n in load("gate_need.json", []) if GATE_URL % n in ev and GATE_URL % n not in have]


def check_body(e: dict, text: str) -> list:
    """게이트 공지 본문 요점 1건 검사 → 문제 목록. 다른 공지와 섞이거나 기간을 잘못 옮긴 것을 잡는다."""
    if not isinstance(text, str) or not 200 <= len(text) <= 1900:
        return ["200~1,900자"]
    p = [f"'{h}' 줄 없음" for h in BODY_PARTS if not any(x.startswith(h) for x in text.split("\n"))]
    if not text.startswith("Period:"):
        p.append("첫 줄은 Period:")
    if re.search(r"https?://|www\.", text):
        p.append("주소는 넣지 않는다")
    t = AZ.extract_times(text.split("\n")[0])
    if re.match(r"Period: .{6,40} to not stated", text):  # 공지에 종료일이 아예 없는 경우 (앱에는 '상시'로 표시)
        t = None
    elif not t:
        p.append("기간 줄 형식: 'Period: December 24, 2026, 08:00 UTC to January 7, 2027, 08:00 UTC' (공지가 UTC+8이면 두 곳 모두 UTC+8)")
    elif e.get("posted"):
        d = dt.date.fromisoformat(e["posted"][:10])
        if not (d - dt.timedelta(days=45) <= t[0].date() <= d + dt.timedelta(days=60) and t[0] < t[1] <= t[0] + dt.timedelta(days=400)):
            p.append(f"기간이 공지일({d})과 맞지 않음 — 연도·날짜 확인")
    big = {v for v in numbers(e.get("title", "")) if v >= 50 and v not in range(2020, 2040)}
    if big and not big & numbers(text):
        p.append("제목의 금액이 하나도 없음 — 다른 공지와 섞였는지 확인: " + ", ".join(f"{v:,.0f}" for v in sorted(big)))
    return p


def save_bodies(new: dict) -> tuple[list, dict]:
    """검사를 통과한 본문 요점을 저장하고, 같은 실행에서 바로 정리할 수 있게 대기열 맨 앞에 넣는다."""
    need = {str(n): e for n, e in gate_need()}
    bodies, q, ok, bad = load("fetched_bodies.json", {}), load("fetch_queue.json", {}), [], {}
    q.setdefault("notes", [])
    for n, text in new.items():
        e = need.get(str(n))
        p = check_body(e, text) if e else ["목록에 없는 번호"]
        if p:
            bad[str(n)] = p
            continue
        text = text.strip()
        bodies[GATE_URL % n] = text
        q["notes"] = [{"id": e["id"], "key": AZ.note_key(e["title"], text), "title": e["title"], "ex": "gate", "cat": e.get("cat"),
                       "period": AZ.kst_period(AZ.clean_body(text, e["title"])), "text": AZ.strip_links(AZ.note_text(e["title"], text))}] + [i for i in q["notes"] if i["id"] != e["id"]]
        ok.append(str(n))
    if ok:
        for name, obj in (("fetched_bodies.json", bodies), ("fetch_queue.json", q)):
            (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return ok, bad


def save(new: dict, items: list | None = None, now: str = "") -> tuple[dict, dict]:
    """검사를 통과한 것만 notes.json에 저장. (저장한 것, 문제 있는 것) 반환."""
    items = {i["id"]: i for i in (items if items is not None else queue())}
    notes, ok, bad = load("notes.json", {}), {}, {}
    now = now or dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    for i, n in new.items():
        if i not in items:
            bad[i] = ["대기열에 없는 id"]
            continue
        p = check(items[i], n)
        if p:
            bad[i] = p
            continue
        ok[i] = {"key": items[i]["key"], **{k: (n[k].strip() if isinstance(n[k], str) else n[k]) for k in ("title", "verdict", "summary", "reward", "who", "how", "capital", "why", "risks")},
                 **({"must": True} if n.get("must") else {}), **({"period": n["period"]} if n.get("period") else {}), "at": now}
    if ok:
        notes.update(ok)
        (DATA / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return ok, bad


def git(*a) -> tuple[int, str]:
    r = subprocess.run(["git", *a], cwd=DATA.parents[1], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def finish(d: dict, ask: int = 0, web: int = 0) -> int:
    """정리본(과 제목 번역)을 저장하고 바로 올린다. 통과한 것만 올리고, 문제가 있는 항목은 이유를 출력한다(고친 것만 담아 다시 부르면 됨)."""
    ok, bad = save(d["notes"] if "notes" in d else d)
    want, ko = {t["url"] for t in load("fetch_queue.json", {}).get("titles", [])}, load("titles_ko.json", {})
    new_t = {u: t.strip() for u, t in (d.get("titles") or {}).items() if u in want and isinstance(t, str) and re.search("[가-힣]", t) and len(t) <= 60} if "notes" in d else {}
    if new_t:
        ko.update(new_t)
        (DATA / "titles_ko.json").write_text(json.dumps(ko, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    before = git("show", "HEAD:docs/data/fetched_bodies.json")
    g = len(load("fetched_bodies.json", {})) - (len(json.loads(before[1])) if not before[0] else 0)
    print(f"저장 {len(ok)}건 · 제목 {len(new_t)}건" + (f" · 게이트 본문 {g}건" if g else "") + f" · 문제 {len(bad)}건")
    for i, p in bad.items():
        print(f"- {i}: " + " / ".join(p))
    if ok or new_t or g or ask or web:
        git("checkout", "--", "docs/data/fetch_queue.json")  # 수집기가 매번 새로 만드는 파일이라 올리지 않는다
        git("add", *[f"docs/data/{n}" for n in ("notes.json", "titles_ko.json", "fetched_bodies.json") if (DATA / n).exists()])
        c, out = git("commit", "--allow-empty", "-qm", f"data(claude): 정리 {len(ok)}건·제목 {len(new_t)}건" + (f"·게이트 본문 {g}건" if g else "") + f" (웹 {web}회·승인 {ask}회)")
        for _ in range(2):
            c = c or git("pull", "-q", "--rebase", "origin", "main")[0]
            c, out = (c, out) if c else git("push", "-q", "origin", "HEAD:main")
            if not c:
                break
            c = 0
        head, there = git("rev-parse", "HEAD")[1], git("ls-remote", "origin", "main")[1][:40]
        print(f"올림: {head[:7]}" if head == there else f"올리지 못함: {out[-300:]}")
        if head != there:
            return 2
    return 1 if bad else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "next"
    if cmd == "next":
        print(show(int(sys.argv[2]) if len(sys.argv) > 2 else 15))
    elif cmd == "finish":
        num = lambda k: int(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else 0
        sys.exit(finish(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), num("--ask"), num("--web")))
    elif cmd == "gate":
        full, need = "all" in sys.argv, gate_need()
        rest = [x for x in need if not full and (x[1].get("strategy") or {}).get("verdict") == "비추천"]
        need = [x for x in need if x not in rest]
        print(f"본문을 읽을 게이트 공지 {len(need)}건" + (f" (요약만으로 비추천인 {len(rest)}건은 뺌)" if rest else ""))
        for n, e in need:
            print(f"{n} | {e['title']} | 공지일 {e.get('posted', '')} | 기간 {e.get('period_kst') or '모름'}")
    elif cmd == "body":
        ok, bad = save_bodies(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
        print(f"본문 저장 {len(ok)}건 · 문제 {len(bad)}건")
        for i in queue()[:len(ok)]:
            print(f"- {i['title'][:60]} → 한국 시간 {i['period']}")
        for i, p in bad.items():
            print(f"- {i}: " + " / ".join(p))
        sys.exit(1 if bad else 0)
    elif cmd == "save":
        ok, bad = save(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
        print(f"저장 {len(ok)}건 · 문제 {len(bad)}건")
        for i, p in bad.items():
            print(f"- {i}: " + " / ".join(p))
        sys.exit(1 if bad else 0)
