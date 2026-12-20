"""生成合成样本 data.json，用于本地预览 docs/index.html（非真实行情）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.payload import build_payload
from tests.synth import scenario_bars

cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
payload = build_payload(scenario_bars(), cfg, "2026-12-20T07:00:00+08:00")
out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tests" / "sample_preview.json"
out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote %s | trades=%d closed=%d holding=%s" % (
    out, len(payload["trades"]), payload["stats"]["closed_trades"], payload["position"]["holding"]))
print("today signal:", payload["today"]["signal"])
print("watch.right:", payload["watch"]["right_buy"]["possible"], payload["watch"]["right_buy"]["trigger_price"])
print("watch.left:", payload["watch"]["left_buy"]["possible"], payload["watch"]["left_buy"]["trigger_price"])
print("watch.exit:", payload["watch"]["exit"])
