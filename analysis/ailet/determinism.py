"""How many stored full runs agree on every Stable verdict?

Compares every stored run of the core suite (results/runs/run*.json) and of the generated suite
(results/generated/runs/run*.json): a case is unstable if its (complete, faithful) verdict differs between
any two runs. Writes determinism.json with the number of runs and the unstable cases by tier.
Usage: python analysis/ailet/determinism.py [ROOT]
"""
import json
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tracegap.tiers import tiers_for  # noqa: E402

out = {}
for name, d in (("core", ROOT / "results/runs"), ("generated", ROOT / "results/generated/runs")):
    runs = [json.loads(p.read_text()) for p in sorted(d.glob("run*.json"))]
    tiers = tiers_for(runs[-1])
    v = [{(r["adapter"], r["scenario"], r["mode"]): (r["complete"], r["faithful"]) for r in x["results"]} for x in runs]
    keys = set(v[0]).intersection(*v[1:])
    unstable = [k for k in keys if len({x[k] for x in v}) > 1]
    out[f"{name}_runs"] = len(runs)
    out[name] = {"cases": len(keys),
                 "unstable_stable_tier": sum(tiers[k[1]] == "stable" for k in unstable),
                 "unstable_stress_tier": sum(tiers[k[1]] != "stable" for k in unstable)}
Path("determinism.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out))
