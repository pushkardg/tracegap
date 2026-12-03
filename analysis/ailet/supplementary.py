"""Supplementary quantities reported in the AI Letters version.

1. Lost-verdict identity: on status-capturing surfaces, a case loses a verdict (evaluators.py) exactly
   when it is incomplete, because the "which tools failed, how often" question re-expresses the contract.
2. A naive success judge NOT defined relative to the contract: it trusts the recorded trace alone
   (no emission log) and answers "every call succeeded" iff every record is ok (an empty trace counts
   as success). Reported: share of cases where some requested call failed, was cancelled or never ran,
   yet the judge reports success.
3. Framework-level macro averages (each framework weighted once) under each contract variant.
4. Per-contract Stable ranking table (Markdown, for the artifact).
5. No-err denominators: calls whose true outcome is not ok (failed, cancelled, unfinished or never run).
6. Per-surface effect of rejected calls on Stable completeness; co-occurrence of parallel and raising calls.

Usage: python analysis/ailet/supplementary.py [ROOT]   (writes supplementary.json, contract_rankings.md)
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from table_io import read_table  # noqa: E402

out = {}
df = read_table(ROOT / "hf-dataset/data/current.parquet")
df = df[df.calibrated.astype(bool) & ~df.harness_error.fillna("").astype(bool)]
# a surface captures status unless any of its records lacks one (same rule as evaluators.py)
no_status = {f"{r.framework}/{r.surface}" for r in df.itertuples()
             if any(e.get("status") in (None, "unknown") for e in json.loads(r.recorded_json))}
status_surfaces = {f"{r.framework}/{r.surface}" for r in df.itertuples()} - no_status


# 1 identity check
ev = json.loads((ROOT / "results/ailet/evaluators.json").read_text())
S = df[df.apply(lambda r: f"{r.framework}/{r.surface}" in status_surfaces, axis=1)]
out["lost_equals_incomplete"] = {t: dict(lost_any=round(ev["by_tier"][t]["any"]["lost"] * 100, 1),
                                         incomplete=round(100 * (1 - S[S.tier == t].complete.mean()), 1))
                                 for t in ("stable", "stress")}

# 2 naive success judge
rows = []
for r in S.itertuples():
    em = json.loads(r.emissions_json)
    led = {l["tag"]: l["status"] for l in json.loads(r.ledger_json)}
    gt_ok = all(led.get(e["tag"]) == "ok" for e in em)
    rec = json.loads(r.recorded_json)
    naive = all(e.get("status") == "ok" for e in rec)
    never_ran = any(e["tag"] not in led for e in em)
    rows.append(dict(tier=r.tier, gt_ok=gt_ok, naive=naive, complete=bool(r.complete), never_ran=never_ran))
N = pd.DataFrame(rows)
out["naive_success_judge"] = {}
for t in ("stable", "stress"):
    T = N[N.tier == t]
    fail = T[~T.gt_ok]
    out["naive_success_judge"][t] = dict(
        cases_with_a_failed_or_unrun_call=int(len(fail)),
        false_success_pct_of_those=round(100 * float(fail.naive.mean()), 1),
        false_success_pct_of_all=round(100 * float((~T.gt_ok & T.naive).mean()), 1),
        false_success_on_complete_traces=int(((~T.gt_ok) & T.naive & T.complete).sum()),
        # same judge, only cases in which every requested call ran (no rejected or never-run calls)
        all_ran_cases_with_a_failed_call=int((~T.gt_ok & ~T.never_ran).sum()),
        false_success_pct_all_ran=round(100 * float(T[~T.gt_ok & ~T.never_ran].naive.mean()), 1))

# 3 + 4 framework macro averages and ranking table
cs = json.loads((ROOT / "results/ailet/contract_sensitivity.json").read_text())
macro = {}
for v in ("full", "no_C3", "no_C2", "no_C2_C3"):
    by_fw = defaultdict(list)
    for s, pct in cs[v]["stable_by_surface"].items():
        by_fw[s.split("/")[0]].append(pct)
    macro[v] = round(float(np.mean([np.mean(x) for x in by_fw.values()])), 1)
out["framework_macro_stable"] = macro
surfs = list(cs["full"]["stable_by_surface"])
lines = ["| Surface | Full | no C3 | no C2 | no C2, C3 |", "|---|---|---|---|---|"]
rank = {v: {s: i + 1 for i, s in enumerate(cs[v]["stable_by_surface"])} for v in ("full", "no_C3", "no_C2", "no_C2_C3")}
for s in surfs:
    lines.append(f"| `{s}` | " + " | ".join(f"{cs[v]['stable_by_surface'][s]} (#{rank[v][s]})"
                                           for v in ("full", "no_C3", "no_C2", "no_C2_C3")) + " |")
Path("contract_rankings.md").write_text("Stable completeness (%) and rank under each contract variant "
                                        "(ties share the order of listing).\n\n" + "\n".join(lines) + "\n")

# 5 No-err denominators (all tiers, current releases)
den, num = defaultdict(int), defaultdict(int)
res = {}
for p in ("results/results.json", "results/generated/results.json"):
    for r in json.loads((ROOT / p).read_text())["results"]:
        num[r["adapter"]] += r["misreported_ok"]
for r in df.itertuples():
    s = f"{r.framework}/{r.surface}"
    led = {l["tag"]: l["status"] for l in json.loads(r.ledger_json)}
    den[s] += sum(1 for e in json.loads(r.emissions_json) if led.get(e["tag"]) != "ok")
out["no_err"] = {s: dict(calls_recorded_without_error=num[s], non_ok_calls=den[s]) for s in sorted(den)}

# 6 per-surface rejected-call effect (generated, Stable) and interaction
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("an", ROOT / "analysis/analyze.py")
an = importlib.util.module_from_spec(spec)
spec.loader.exec_module(an)
from tracegap.generator import generate  # noqa: E402
from tracegap.tiers import tiers_for  # noqa: E402
gen = json.loads((ROOT / "results/generated/results.json").read_text())
tiers = tiers_for(gen)
feats = {s.id: an.features(s) for s in generate(200, 1)}
eff = {}
for s in sorted({r["adapter"] for r in gen["results"]}):
    R = [r for r in gen["results"] if r["adapter"] == s and tiers[r["scenario"]] == "stable"]
    w = [r["complete"] for r in R if feats[r["scenario"]]["rejected"]]
    wo = [r["complete"] for r in R if not feats[r["scenario"]]["rejected"]]
    eff[s] = round(100 * (np.mean(w) - np.mean(wo)), 1) if w and wo else None
out["rejected_effect_pp_by_surface"] = eff
# scenario bootstrap 95% interval for each surface's effect
brng = np.random.default_rng(7)
sids = sorted({r["scenario"] for r in gen["results"] if tiers[r["scenario"]] == "stable"})
comp = defaultdict(dict)
for r in gen["results"]:
    if tiers[r["scenario"]] == "stable":
        comp[r["adapter"]].setdefault(r["scenario"], []).append(r["complete"])
eff_ci = {}
for s in eff:
    vals_b = []
    for _ in range(2000):
        pick = brng.choice(sids, len(sids))
        w = [c for x in pick if feats[x]["rejected"] for c in comp[s].get(x, [])]
        wo = [c for x in pick if not feats[x]["rejected"] for c in comp[s].get(x, [])]
        if w and wo:
            vals_b.append(100 * (np.mean(w) - np.mean(wo)))
    eff_ci[s] = [round(float(np.percentile(vals_b, 2.5)), 1), round(float(np.percentile(vals_b, 97.5)), 1)]
out["rejected_effect_pp_ci95"] = eff_ci
out["rejected_scenarios_stable"] = int(sum(feats[x]["rejected"] for x in sids))
out["stable_generated_scenarios"] = len(sids)
vals = [v for v in eff.values() if v is not None]
out["rejected_effect_pp_range"] = [min(vals), max(vals)]

# Interaction: every generated scenario with a raising tool also has parallel calls, so the raising-tool
# coefficient already is the parallel x raising (Stress-defining) interaction; a separate term is not identifiable.
co = defaultdict(int)
for f in feats.values():
    co[f"parallel={f['parallel']},raising={f['raising_tool']}"] += 1
out["parallel_raising_cooccurrence"] = dict(co)
json.dump(out, open("supplementary.json", "w"), indent=1)
print(json.dumps({k: v for k, v in out.items() if k != "no_err"}, indent=1))
print(json.dumps(out["no_err"]))
