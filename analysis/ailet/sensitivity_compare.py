"""Compare scoring-boundary sensitivity runs against the baseline core-suite run.

Each run directory holds results.json from scripts/run_all.sh with one setting changed:
  TRACEGAP_SETTLE_MS (wait after the runs end), TRACEGAP_OTEL_PROCESSOR=batch, TRACEGAP_FLUSH=1.
Reports completeness by tier and the cases whose verdict changed, by surface.

Usage: python analysis/ailet/sensitivity_compare.py BASE_DIR NAME=DIR [NAME=DIR ...]
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tracegap.tiers import tiers_for  # noqa: E402


def load(d):
    data = json.loads((Path(d) / "results.json").read_text())
    tiers = tiers_for(data)
    return {(r["adapter"], r["scenario"], r["mode"]): (r["complete"], tiers[r["scenario"]]) for r in data["results"]}


base = load(sys.argv[1])
out = {}


def summary(res):
    s = {}
    for t in ("stable", "stress"):
        v = [c for c, tier in res.values() if tier == t]
        s[t] = round(100 * sum(v) / len(v), 1)
    return s


out["baseline"] = summary(base)
for arg in sys.argv[2:]:
    name, d = arg.split("=", 1)
    res = load(d)
    changed = [k for k in base if k in res and base[k][0] != res[k][0]]
    out[name] = dict(summary(res), changed=len(changed),
                     changed_stable=sum(1 for k in changed if base[k][1] == "stable"),
                     to_incomplete=sum(1 for k in changed if base[k][0] and not res[k][0]),
                     to_complete=sum(1 for k in changed if not base[k][0] and res[k][0]),
                     by_surface=dict(Counter(k[0] for k in changed)),
                     scenarios=dict(Counter(k[1] for k in changed).most_common(8)))
json.dump(out, open("sensitivity.json", "w"), indent=1)
print(json.dumps(out, indent=1))
