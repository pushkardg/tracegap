"""How much do the headline numbers and the ranking depend on contract choices?

Recomputes Stable/Stress completeness, the recall-only share and the Stable ranking when:
  full              the published contract (C1-C5)
  no_C3             invisible attempts (rejected calls not shown) are not counted as failures
  no_C2             wrong statuses (false success, status mismatch) are not counted
  no_C2_C3          neither
  capable_only      the full contract on surfaces that capture status, arguments and outputs
                    (drops smolagents/memory and autogen/otel)
Pooled figures carry 95% intervals from a scenario-clustered bootstrap (2,000 resamples over the
222 scenarios; all cases of a scenario, across surfaces and modes, move together).

Usage: python analysis/ailet/contract_sensitivity.py [ROOT]   (writes contract_sensitivity.json)
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tracegap.tasks import defects_from  # noqa: E402
from tracegap.tiers import tiers_for  # noqa: E402

rows = []
for name, path in (("core", "results/results.json"), ("gen", "results/generated/results.json")):
    d = json.loads((ROOT / path).read_text())
    tiers = tiers_for(d)
    for r in d["results"]:
        rows.append(dict(surface=r["adapter"], scenario=f"{name}/{r['scenario']}", tier=tiers[r["scenario"]],
                         complete=bool(r["complete"]), defects=set(defects_from(r["failures"], []))))

C2 = {"false_success", "status_mismatch"}
C3 = {"invisible_attempt"}
LIMITED = {"smolagents/memory", "autogen/otel"}
variants = {"full": set(), "no_C3": C3, "no_C2": C2, "no_C2_C3": C2 | C3}

# Sanity: the defect labels reproduce the published verdicts.
assert all((not r["defects"]) == r["complete"] for r in rows), "defect labels must match verdicts"


def complete_under(r, drop):
    return not (r["defects"] - drop)


def clustered(values, groups, B=2000, seed=0):
    values = np.asarray(values, float)
    groups = np.asarray(groups)
    uniq = np.unique(groups)
    idx = {g: np.where(groups == g)[0] for g in uniq}
    rng = np.random.default_rng(seed)
    bs = [values[np.concatenate([idx[g] for g in rng.choice(uniq, len(uniq))])].mean() for _ in range(B)]
    return [round(float(np.percentile(bs, 2.5)) * 100, 1), round(float(np.percentile(bs, 97.5)) * 100, 1)]


def kendall_tau(a, b):
    from scipy.stats import kendalltau
    return float(kendalltau(a, b).statistic)


out = {}
surfaces = sorted({r["surface"] for r in rows})
base_rank = None
for vname, drop in list(variants.items()) + [("capable_only", set())]:
    R = [r for r in rows if vname != "capable_only" or r["surface"] not in LIMITED]
    res = {}
    for tier in ("stable", "stress"):
        T = [r for r in R if r["tier"] == tier]
        v = [complete_under(r, drop) for r in T]
        res[tier] = dict(n=len(T), complete_pct=round(100 * float(np.mean(v)), 1),
                         ci=clustered(v, [r["scenario"] for r in T]))
    inc = [r for r in R if not complete_under(r, drop)]
    ro = [("missing_call" not in r["defects"]) for r in inc]
    res["recall_only_pass_pct"] = round(100 * float(np.mean(ro)), 1) if inc else None
    res["recall_only_ci"] = clustered(ro, [r["scenario"] for r in inc]) if inc else None
    st = {s: float(np.mean([complete_under(r, drop) for r in R if r["tier"] == "stable" and r["surface"] == s]))
          for s in surfaces if any(r["surface"] == s for r in R)}
    res["stable_by_surface"] = {s: round(100 * v, 1) for s, v in sorted(st.items(), key=lambda kv: -kv[1])}
    if vname == "full":
        base_rank = st
    else:
        common = [s for s in st if s in base_rank]
        res["kendall_tau_vs_full"] = round(kendall_tau([base_rank[s] for s in common], [st[s] for s in common]), 2)
    out[vname] = res

json.dump(out, open("contract_sensitivity.json", "w"), indent=1)
for k, v in out.items():
    print(k, {t: v[t] for t in ("stable", "stress")}, "recall-only", v["recall_only_pass_pct"], v["recall_only_ci"],
          "tau", v.get("kendall_tau_vs_full"))
print("no_C3 ranking:", list(out["no_C3"]["stable_by_surface"].items())[:15])
