"""Per-surface Stable completeness by scenario condition (the letter's Table 1 condition columns).

Every Stable case (core and generated suites, current releases) falls into exactly one group, assigned in
this order:
  cancelled   the run is cancelled (core S17, S18; generated endings cancel_in_tool, cancel_after)
  err/limit   the run ends in a provider error or hits the turn limit (core S19, S20; generated
              endings model_error, limit)
  rejected    some requested call is rejected before it runs (unknown tool, wrong type, missing argument)
  accepted    none of the above: every requested call is accepted and the run ends normally
Writes condition_table.json and paper/ailet/gen/tab_cond.tex (columns: accepted, rejected, cancelled,
err/limit; each cell is % complete with the number of cases in the artifact JSON).

Usage: python analysis/ailet/condition_table.py [ROOT]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tracegap.adapters.reference import _validate  # noqa: E402
from tracegap.generator import generate  # noqa: E402
from tracegap.scenarios import SCENARIOS  # noqa: E402
from tracegap.tiers import tiers_for  # noqa: E402
from tracegap.tools import TOOLS  # noqa: E402

GROUPS = ("accepted", "rejected", "cancelled", "err_limit")


def rejected(s):
    for r in s.runs:
        for rr in [r] + ([r.nested] if r.nested else []):
            for t in rr.turns:
                for c in t.calls:
                    if c.name == "delegate":
                        continue
                    if c.name not in s.tools or c.name not in TOOLS:
                        return True
                    try:
                        _validate(TOOLS[c.name], c.args)
                    except TypeError:
                        return True
    return False


def group(s):
    if s.id.startswith("S"):
        ending = {"S17": "cancel", "S18": "cancel", "S19": "model_error", "S20": "limit"}.get(s.id, "final")
    else:
        ending = s.description.split("ending ")[-1].split("'")[1]
    if ending.startswith("cancel"):
        return "cancelled"
    if ending in ("model_error", "limit"):
        return "err_limit"
    return "rejected" if rejected(s) else "accepted"


scn = {s.id: s for s in SCENARIOS + generate(200, 1)}
cells = defaultdict(lambda: [0, 0])
for p in ("results/results.json", "results/generated/results.json"):
    d = json.loads((ROOT / p).read_text())
    tiers = tiers_for(d)
    for r in d["results"]:
        if tiers[r["scenario"]] != "stable":
            continue
        g = group(scn[r["scenario"]])
        cells[(r["adapter"], g)][0] += r["complete"]
        cells[(r["adapter"], g)][1] += 1
surfaces = sorted({a for a, _ in cells})
out = {a: {g: dict(complete=cells[(a, g)][0], cases=cells[(a, g)][1],
                   pct=round(100 * cells[(a, g)][0] / cells[(a, g)][1], 1) if cells[(a, g)][1] else None)
           for g in GROUPS} for a in surfaces}
out["_cases_per_group"] = {g: cells[(surfaces[0], g)][1] for g in GROUPS}
out["_pooled_pct"] = {g: round(100 * sum(cells[(a, g)][0] for a in surfaces) / sum(cells[(a, g)][1] for a in surfaces), 1)
                      for g in GROUPS}
Path("condition_table.json").write_text(json.dumps(out, indent=1))
print(json.dumps({k: v for k, v in out.items() if k.startswith("_")}))
for a in surfaces:
    print(f"{a:28s}", " ".join(f"{out[a][g]['pct']:6.1f}" for g in GROUPS))
