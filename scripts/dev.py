"""필요한 부분만 보는 작업 도구 — 파일을 통째로 열지 않아 토큰을 아낀다.

  python3 scripts/dev.py check               지금 상태와 문제만
  python3 scripts/dev.py event 낱말 [--full]  이벤트의 저장값·판정·원문 (id나 제목·주소 일부)
  python3 scripts/dev.py why 낱말             그 판정이 나온 규칙 줄만
  python3 scripts/dev.py map [파일]           파일 지도 / 그 파일의 함수 목록
  python3 scripts/dev.py show 이름 [이름…]     함수·값의 코드와 쓰는 곳
  python3 scripts/dev.py stamp               화면(docs/index.html)을 고친 뒤 버전 갱신 — 켜 둔 앱이 새 화면을 스스로 받게
  python3 scripts/dev.py test                시험 전부, 실패한 곳만
"""
from __future__ import annotations

import ast
import builtins
import datetime as dt
import dis
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S, D = ROOT / "scripts", ROOT / "docs" / "data"
KST = dt.timezone(dt.timedelta(hours=9))


sys.path.insert(0, str(S))
import korea  # noqa: E402


def load(name, default):
    return json.loads((D / name).read_text(encoding="utf-8")) if (D / name).exists() else default


def cut(s, n=200):
    t = " ".join(str(s or "").split())
    return t[:n] + ("…" if len(t) > n else "")


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, env={**os.environ, "TZ": "Asia/Seoul"}).stdout.strip()


def check() -> int:
    """수집·확인·정리 상태를 몇 줄로 보여 주고, 문제가 있으면 그것만 나열한다."""
    s, q = load("status.json", {}), load("fetch_queue.json", {})
    a, g, src = s.get("audit") or {}, s.get("gate") or {}, s.get("sources") or {}
    mins = (dt.datetime.now(KST) - dt.datetime.fromisoformat(s["lastRun"])).total_seconds() / 60
    bad = [f"마지막 수집이 {mins:.0f}분 전 — iMac이 꺼져 있거나 실행이 실패함"] if mins > 75 else []
    bad += [f"{k} 목록 실패 {v.get('fails', 1)}회째: {cut(v.get('error'), 120)}" for k, v in src.items() if not v.get("ok") and not korea.closed(k)]
    bad += [cut(x, 220) for x in a.get("issues") or []] + [f"게이트 보조 자료: {cut(x, 120)}" for x in g.get("errors") or []]
    print(f"수집 {s['lastRun'][5:16].replace('T', ' ')} ({mins:.0f}분 전, {s.get('runner')}) · 목록 {sum(bool(v.get('ok')) for v in src.values())}/{len(src)} 정상 · 이벤트 {s.get('total')}건(진행 중 {a.get('live')} · 한국 제한으로 숨김 {a.get('hidden', 0)}) · 새로 {s.get('added')}건")
    print(f"확인 기간 {a.get('period_ok')}/{a.get('auto')} · Claude 정리 {a.get('notes_ok')} · 공식 값만 {a.get('api_only')} · 정리 대기 {len(q.get('notes', []))} · 제목 대기 {len(q.get('titles', []))} · 게이트 본문 필요 {g.get('need', 0)}")
    for i in q.get("notes", [])[:6]:
        print(f"  대기 {i['id']} {cut(i['title'], 90)}")
    print("마지막 정리 " + (git("log", "-1", "--grep=^data(claude)", "--date=format-local:%m-%d %H:%M", "--format=%cd %h %s") or "기록 없음"))
    for n in a.get("notes") or []:
        print("  참고 " + cut(n, 160))
    if git("status", "--short"):
        print(f"안 올린 변경 {len(git('status', '--short').splitlines())}개")
    print(f"문제 {len(bad)}건\n" + "\n".join("  ⚠ " + b for b in bad) if bad else "문제 없음")
    return 1 if bad else 0


def find(word: str) -> list:
    ev, w = load("events.json", []), word.lower()
    return [e for e in ev if e["id"].lower() == w] or [e for e in ev if w in " ".join([e["id"], e["title"], e.get("title_ko") or "", e["url"]]).lower()]


def source_of(e: dict) -> str:
    """저장소에 남아 있는 원문(본문 요점 → 발췌 → 게이트 목록 요약). 정리가 끝난 공지는 발췌를 지우므로 '공지 상세' 항목을 쓴다."""
    return load("fetched_bodies.json", {}).get(e["url"]) or e.get("ntext") or e.get("brief") or "\n".join(
        f"{d.get('h', '')}: " + " / ".join(d.get("items", [])) for d in e.get("detail") or [])


def event(word: str, full: bool = False) -> int:
    """이벤트 1~4건은 자세히, 그보다 많으면 목록만."""
    hit = find(word)
    if not hit:
        print("목록에 없음", *[f"— skip.json: {cut(k, 90)} → {v}" for k, v in load("skip.json", {}).items() if word.lower() in k.lower()][:3], sep="\n")
        return 1
    if len(hit) > 4:
        print(f"{len(hit)}건 — 하나를 골라 id로 다시 부르세요")
        for e in hit[:25]:
            print(f"{e['id']} {(e.get('strategy') or {}).get('verdict')} ~{e.get('end') or '?'} {cut(e.get('title_ko') or e['title'], 60)}")
        return 0
    wait = {i["id"] for i in load("fetch_queue.json", {}).get("notes", [])}
    for e in hit:
        st, src = e.get("strategy") or {}, source_of(e)
        print(f"## {e['id']} · {e['ex']} · {e.get('cat')} · {e.get('src')}\n{e['title']}" + (f"\n{e['title_ko']}" if e.get("title_ko") else "") + f"\n{e['url']}")
        print(f"기간 {e.get('period_kst') or e.get('period') or '모름'} [{e.get('period_basis') or '근거 없음'}] · 공지일 {e.get('posted')} · 수집 {e.get('addedAt', '')[:16]}")
        if e.get("kr"):
            print("한국 제한 — " + e["kr"])
        print(f"판정 {st.get('verdict')}{' ★강력추천' if st.get('must') else ''} · 정리 상태 {'수동' if e.get('curated') else st.get('note') or '규칙'}{' · 대기열에 있음' if e['id'] in wait else ''} — {st.get('summary')}")
        print(f"할 일 {' → '.join(st.get('steps') or [])}\n비용 {st.get('capital')}\n근거 {' / '.join(st.get('reasons') or [])}\n위험 {' / '.join(st.get('risks') or [])}\n보상 {cut(e.get('reward'))} [{e.get('pay') or '-'} · 오늘 할 것 점수 {e.get('pick') or '-'}] · 대상 {cut(e.get('eligibility'))}")
        print(f"원문({len(src)}자) " + (src if full else cut(src, 700)) + "\n")
    return 0


def why(word: str) -> int:
    """judge.build_strategy를 실제로 돌려 지나간 줄만 보여 준다(맞지 않은 조건은 생략)."""
    import judge
    hit = find(word)
    if not hit:
        print("목록에 없음")
        return 1
    e, ran, codes = hit[0], set(), {judge.build_strategy.__code__, judge.pool_strategy.__code__}

    def line(fr, kind, arg):
        if kind == "line":
            ran.add(fr.f_lineno)
        return line

    sys.settrace(lambda fr, kind, arg: line if fr.f_code in codes else None)
    try:
        r = judge.build_strategy({**e, "strategy": None}, source_of(e))
    finally:
        sys.settrace(None)
    src = (S / "judge.py").read_text(encoding="utf-8")
    L, out = src.split("\n"), set()

    def walk(body):
        for n in body:
            sub = [b for b in (getattr(n, "body", None), getattr(n, "orelse", None)) if isinstance(b, list) and b]
            if sub and not isinstance(n, ast.FunctionDef):
                if n.body[0].lineno in ran:
                    out.update(range(n.lineno, n.body[0].lineno))
                for b in sub:
                    walk(b)
            elif n.lineno in ran:
                out.update(range(n.lineno, n.end_lineno + 1))

    for f in ast.parse(src).body:
        if isinstance(f, ast.FunctionDef) and f.name in ("build_strategy", "pool_strategy"):
            walk(f.body)
    for i in sorted(out):
        print(f"{i} {L[i - 1][:260]}")
    st = e.get("strategy") or {}
    print(f"\n규칙 판정 {r['verdict']} — {r['summary']}\n앱에 보이는 판정 {st.get('verdict')} ({'수동' if e.get('curated') else st.get('note') or '규칙'}) — {st.get('summary')}\n원문은 저장소의 발췌로 돌린 값이라 iMac 결과와 조금 다를 수 있음")
    return 0


def _defs():
    for p in sorted(S.glob("*.py")):
        src = p.read_text(encoding="utf-8")
        for n in ast.parse(src).body:
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                yield n.name, p, n, src
            elif isinstance(n, ast.Assign):
                for k in {y.id for x in n.targets for y in ast.walk(x) if isinstance(y, ast.Name)}:
                    yield k, p, n, src


def show(names: list) -> int:
    every = list(_defs())
    for w in names:
        hit = [x for x in every if x[0] == w] or [x for x in every if w.lower() in x[0].lower()][:3]
        if not hit:
            print(f"{w}: 없음")
        for k, p, n, src in hit:
            code = src.split("\n")[n.lineno - 1:n.end_lineno]
            print(f"## {p.name}:{n.lineno} {k} ({len(code)}줄)\n" + "\n".join(code[:130]) + (f"\n… 나머지는 sed -n '{n.lineno + 130},{n.end_lineno}p' scripts/{p.name}" if len(code) > 130 else ""))
            use = [f"{q.name}:{i}" for q in sorted(S.glob("*.py")) for i, l in enumerate(q.read_text(encoding="utf-8").split("\n"), 1)
                   if re.search(rf"\b{re.escape(k)}\b", l) and not l.startswith(("from ", "import ")) and not (q == p and n.lineno <= i <= n.end_lineno)]
            print("쓰는 곳: " + (", ".join(use[:10]) or "없음") + "\n")
    return 0


def fmap(only: str = "") -> int:
    for p in sorted(S.glob("*.py")):
        if only and p.stem != only.replace(".py", ""):
            continue
        src = p.read_text(encoding="utf-8")
        t = ast.parse(src)
        print(f"{p.name:16} {src.count(chr(10)):4}줄  {(ast.get_docstring(t) or '').split(chr(10))[0]}")
        for n in t.body if only else []:
            if isinstance(n, ast.FunctionDef):
                print(f"  {n.name} {n.end_lineno - n.lineno + 1}줄  {(ast.get_docstring(n) or '').split(chr(10))[0][:110]}")
    return 0


def missing_names() -> list:
    """import를 빠뜨린 이름. 파일이 나뉘어 있어 실행해 봐야 드러나는 실수라 시험에서 미리 잡는다."""
    sys.path.insert(0, str(S))
    bad = []
    for p in sorted(S.glob("*.py")):
        have, todo = set(vars(importlib.import_module(p.stem))) | set(dir(builtins)), [compile(p.read_text(encoding="utf-8"), p.name, "exec")]
        while todo:
            c = todo.pop()
            todo += [x for x in c.co_consts if hasattr(x, "co_consts")]
            bad += [f"{p.name}:{c.co_firstlineno} {c.co_name} — {i.argval}" for i in dis.get_instructions(c) if i.opname == "LOAD_GLOBAL" and i.argval not in have]
    return sorted(set(bad))


def stamp(write: bool = True) -> str:
    """화면 파일의 버전(BUILD). 내용에서 계산하므로 고치면 바뀌고, 켜 둔 앱이 이 값을 보고 새 화면을 받는다. 어긋나 있으면 맞는 값을 돌려준다."""
    p = ROOT / "docs" / "index.html"
    t = p.read_text(encoding="utf-8")
    now, want = re.search(r'BUILD="([^"]*)"', t)[1], hashlib.md5(re.sub(r'BUILD="[^"]*"', "", t).encode()).hexdigest()[:8]
    if now != want and write:
        p.write_text(t.replace(f'BUILD="{now}"', f'BUILD="{want}"'), encoding="utf-8")
    return "" if now == want else want


def test() -> int:
    bad = missing_names()
    if stamp(write=False):
        bad.append("화면 버전")
        print("docs/index.html을 고쳤으면 python3 scripts/dev.py stamp")
    if bad:
        print("import가 빠진 이름\n" + "\n".join("  " + b for b in bad))
    for p in sorted((ROOT / "tests").glob("test_*.py")):
        t0 = time.time()
        r = subprocess.run([sys.executable, str(p)], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            bad.append(p.name)
        print(f"{'실패' if r.returncode else '통과'} {p.name} ({time.time() - t0:.0f}초)" + ("\n" + "\n".join((r.stdout + r.stderr).strip().split("\n")[-14:]) if r.returncode else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    cmd = a[0] if a else ""
    if cmd in ("event", "why", "show") and len(a) < 2:
        cmd = ""
    sys.exit(check() if cmd == "check" else event(" ".join(a[1:]), "--full" in sys.argv) if cmd == "event" else why(" ".join(a[1:])) if cmd == "why"
             else show(a[1:]) if cmd == "show" else fmap(*a[1:2]) if cmd == "map" else test() if cmd == "test" else print("화면 버전", stamp() or "그대로") if cmd == "stamp" else print(__doc__))
