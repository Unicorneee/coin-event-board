"""게이트 공식 채널(중문 공지·DEX)이 이벤트 기간을 주는지 확인하는 1회용 점검 (응답은 debug 폴더에만 저장)."""
import json
import re
import time
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (coin-event-board personal use)"}


def run(debug_dir):
    out = {}
    for ch, pages in (("GateZhNews", 14), ("GateDEX_en_channel", 3), ("GateDEX_cn_channel", 3)):
        before, got = "", []
        for _ in range(pages):
            try:
                r = requests.get(f"https://t.me/s/{ch}" + (f"?before={before}" if before else ""), headers=UA, timeout=30)
                got.append([r.status_code, r.url, r.text])
                ids = [int(x) for x in re.findall(rf'data-post="{ch}/(\d+)"', r.text, re.I)]
                if not ids or (before and min(ids) >= int(before)):
                    break
                before = str(min(ids))
            except Exception as e:  # noqa: BLE001
                got.append([0, ch, f"{type(e).__name__}: {str(e)[:200]}"])
                break
            time.sleep(1)
        out[ch] = got
    Path(debug_dir, "gate-channels2.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
