"""시험용: 여러 파일로 나뉜 수집기를 C 하나로 다룬다. `C.이름 = 값`은 그 이름을 쓰는 모든 파일에 함께 적용된다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect, base, words, period, page, ex_global, ex_gate, ex_korea, ex_news, wrapup, alerts
MODS = (collect, base, words, period, page, ex_global, ex_gate, ex_korea, ex_news, wrapup, alerts)


class _All:
    def __getattr__(self, k):
        for m in MODS:
            if k in vars(m):
                return getattr(m, k)
        raise AttributeError(k)

    def __setattr__(self, k, v):
        hit = [m for m in MODS if k in vars(m)]
        assert hit, f"수집기에 없는 이름: {k}"
        for m in hit:
            setattr(m, k, v)


C = _All()
