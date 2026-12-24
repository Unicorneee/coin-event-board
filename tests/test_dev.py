"""작업 도구(dev.py)와 파일 구조 점검 — 네트워크 없이."""
import contextlib, io, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dev


def out(f, *a):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        f(*a)
    return b.getvalue()


assert dev.missing_names() == [], dev.missing_names()
assert "문제" in out(dev.check) and len(out(dev.check)) < 3000
for e in dev.load("events.json", [])[::25]:
    assert e["id"] in out(dev.event, e["id"]) and "규칙 판정" in out(dev.why, e["id"]), e["id"]
assert "def src_okx" in out(dev.show, ["src_okx"]) and "collect.py" in out(dev.show, ["src_okx"])
big = {p.name: n for p in dev.S.glob("*.py") if (n := p.read_text(encoding="utf-8").count("\n")) > 500}
assert not big, f"나눠야 할 만큼 커진 파일: {big}"
doc = (dev.ROOT / "CLAUDE.md").read_text(encoding="utf-8")
lost = [p.name for p in dev.S.glob("*.py") if p.name not in doc]
assert not lost, f"CLAUDE.md 파일 지도에 없는 파일: {lost}"
print("작업 도구 통과")
