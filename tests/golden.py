"""실제 공지 정답지 검사: 규칙을 고칠 때 의도하지 않은 판정 변화가 생기면 실패한다.
변화가 의도한 것이면 내용을 확인한 뒤  python tests/golden.py --update  로 갱신."""
import json, sys
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R / "scripts"))
from harness import C
import analyze as Z
F = R / "tests" / "golden.json"


def judge(g, body):
    e = {"title": g["title"], "ex": g["ex"], "url": g["url"], "cat": C.classify(g["title"])}
    C.fill_period(e, body)
    real_end, e["end"] = e.get("end"), "2099-01-01"  # 날짜가 지나도 판정이 '종료'로 바뀌지 않게
    sg, st = Z.signals(body, g["title"]), Z.build_strategy(e, body)
    return {"cat": e["cat"], "end": real_end, "verdict": st["verdict"], "must": bool(st.get("must")), "min": list(sg.get("min_volume") or []),
            "new": bool(sg.get("new_only")), "dormant": bool(sg.get("dormant_only"))}


def main():
    gold = json.loads(F.read_text(encoding="utf-8")) if F.exists() else []
    if "--update" in sys.argv:
        bodies = json.loads((R / "docs/data/fetched_bodies.json").read_text(encoding="utf-8"))
        have = {g["url"]: g for g in gold}
        for e in json.loads((R / "docs/data/events.json").read_text(encoding="utf-8")):
            if e["url"] in bodies and not e.get("curated"):
                have.setdefault(e["url"], {"url": e["url"], "ex": e["ex"], "title": e["title"], "body": bodies[e["url"]]})
        for g in have.values():
            g["want"] = judge(g, g["body"])
        F.write_text(json.dumps(list(have.values()), ensure_ascii=False, indent=1), encoding="utf-8")
        print("정답지 갱신", len(have)); return
    bad = [(g["title"][:60], {k: (g["want"].get(k), v) for k, v in judge(g, g["body"]).items() if g["want"].get(k) != v}) for g in gold]
    bad = [b for b in bad if b[1]]
    for t, d in bad:
        print("판정 변화:", t, d)
    assert gold and not bad, f"정답지와 다른 판정 {len(bad)}건"
    print(f"실제 공지 정답지 {len(gold)}건 통과")


main()
