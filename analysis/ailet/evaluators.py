"""Downstream-evaluator experiment: do recording gaps change what trace-based evaluators conclude?

Each evaluator is applied twice to every current-release case: once to the framework-recorded trace,
and once to the ideal trace a contract-satisfying surface would record, derived from ground truth:
one record per executed call (status ok, error, or incomplete for cancelled/still-running calls) plus
one visible error record per requested call that never executed (rejected). Comparing against the ideal
trace, rather than the raw tool-side log, isolates recording gaps from evaluator semantics: a
contract-complete trace yields the same verdicts (checked below as any_given_complete).
Nothing is rerun; the inputs are hf-dataset/data/current.parquet.

Evaluators (per case):
  success      binary: did every executed tool call succeed?
  attribution  which tool failed first (None if none)?
  count        how many tool executions happened (cost/efficiency)?
  tools_run    which tools executed (policy compliance: was a given tool run?)

A trace-side evaluator returns "unknown" when the surface does not capture the field it needs
(status for success/attribution). Unknowns are reported separately and excluded from disagreement.

Usage: python analysis/ailet/evaluators.py [ROOT]   (writes evaluators.json to the current directory)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
df = pd.read_parquet(ROOT / "hf-dataset/data/current.parquet")

UNKNOWN = "unknown"


MAP = {"ok": "ok", "error": "error", "cancelled": "incomplete", "running": "incomplete"}


def gt_view(r):
    """Ideal trace: executed calls with mapped status, plus rejected calls as visible errors."""
    led = json.loads(r.ledger_json)
    ran = {l["tag"] for l in led}
    calls = [(l["name"], MAP[l["status"]]) for l in led]
    calls += [(e["name"], "error") for e in json.loads(r.emissions_json) if e["tag"] not in ran]
    return calls


def norm(name):
    """Semantic Kernel records plugin-qualified names (tools-echo); a consumer would strip the plugin."""
    return name[len("tools-"):] if isinstance(name, str) and name.startswith("tools-") else name


def tr_view(r):
    return [(norm(e["name"]), e.get("status")) for e in json.loads(r.recorded_json)]


def _unknown(calls):
    return any(s in (None, "unknown") for _, s in calls)


def success(calls):
    if _unknown(calls):
        return UNKNOWN
    return all(s == "ok" for _, s in calls)


def attribution(calls):
    """Which tools failed (order-insensitive: parallel calls have no reliable order)."""
    if _unknown(calls):
        return UNKNOWN
    return frozenset(n for n, s in calls if s != "ok")


def count(calls):
    return sum(1 for n, _ in calls if n is not None)


def tools_run(calls):
    return frozenset(n for n, _ in calls if n is not None)


# Surfaces that never capture status (smolagents memory) get "unknown" success/attribution verdicts.
NO_STATUS = {f"{r.framework}/{r.surface}" for r in df.itertuples()
             if any(e.get("status") in (None, "unknown") for e in json.loads(r.recorded_json))}

rows = []
for r in df.itertuples():
    if not r.calibrated or r.harness_error:
        continue
    g, t = gt_view(r), tr_view(r)
    if f"{r.framework}/{r.surface}" in NO_STATUS:
        t = [(n, "unknown") for n, _ in t] or [(None, "unknown")]
    rows.append(dict(surface=f"{r.framework}/{r.surface}", scenario=(r.suite, r.scenario_id), tier=r.tier,
                     complete=bool(r.complete),
                     succ_g=success(g), succ_t=success(t), attr_g=attribution(g), attr_t=attribution(t),
                     cnt_g=count(g), cnt_t=count(t), tools_g=tools_run(g), tools_t=tools_run(t)))
D = pd.DataFrame(rows)


def clustered_ci(flags, groups, B=2000, seed=0):
    """Scenario-clustered bootstrap 95% interval for a mean."""
    flags = np.asarray(flags, float)
    keys = pd.Series(groups).astype(str).values
    uniq = np.unique(keys)
    idx = {k: np.where(keys == k)[0] for k in uniq}
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(B):
        pick = rng.choice(uniq, len(uniq))
        sel = np.concatenate([idx[k] for k in pick])
        means.append(flags[sel].mean())
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


out = {"n_cases": int(len(D)), "evaluators": {}}
for tier in ("stable", "stress", "all"):
    T = D if tier == "all" else D[D.tier == tier]
    res = {}
    # success
    known = T[T.succ_t != UNKNOWN]
    dis = (known.succ_t != known.succ_g)
    fs = ((known.succ_t == True) & (known.succ_g == False))  # noqa: E712
    ff = ((known.succ_t == False) & (known.succ_g == True))  # noqa: E712
    res["success"] = dict(n=int(len(T)), unknown=float((T.succ_t == UNKNOWN).mean()),
                          disagree=float(dis.mean()), disagree_ci=clustered_ci(dis, known.scenario),
                          false_success=float(fs.mean()),
                          false_success_given_gt_failure=float(fs.sum() / max(1, (known.succ_g == False).sum())),  # noqa: E712
                          false_failure=float(ff.mean()))
    known = T[T.attr_t != UNKNOWN]
    dis = (known.attr_t != known.attr_g)
    has_fail = known.attr_g.apply(lambda a: bool(a))
    res["attribution"] = dict(unknown=float((T.attr_t == UNKNOWN).mean()), disagree=float(dis.mean()),
                              disagree_ci=clustered_ci(dis, known.scenario),
                              wrong_given_gt_failure=float((dis & has_fail).sum() / max(1, has_fail.sum())),
                              missed_failure=float((known.attr_t.apply(lambda a: not a) & has_fail).mean()))
    dis = (T.cnt_t != T.cnt_g)
    res["count"] = dict(disagree=float(dis.mean()), disagree_ci=clustered_ci(dis, T.scenario),
                        mean_abs_error=float((T.cnt_t - T.cnt_g).abs().mean()),
                        under=float((T.cnt_t < T.cnt_g).mean()), over=float((T.cnt_t > T.cnt_g).mean()))
    hidden = T.apply(lambda x: bool(x.tools_g - x.tools_t), axis=1)
    phantom = T.apply(lambda x: bool(x.tools_t - x.tools_g), axis=1)
    dis = hidden | phantom
    res["tools_run"] = dict(disagree=float(dis.mean()), disagree_ci=clustered_ci(dis, T.scenario),
                            hidden_execution=float(hidden.mean()), never_run_reported=float(phantom.mean()))
    anyd = (T.succ_t.astype(str) != T.succ_g.astype(str)) & (T.succ_t != UNKNOWN)
    anyd = anyd | ((T.attr_t.astype(str) != T.attr_g.astype(str)) & (T.attr_t != UNKNOWN)) | (T.cnt_t != T.cnt_g) | dis
    res["any"] = dict(disagree=float(anyd.mean()), disagree_ci=clustered_ci(anyd, T.scenario))
    # how often a contract-complete trace still misleads (should be ~0 except where fields are uncaptured)
    res["any_given_complete"] = float(anyd[T.complete].mean()) if T.complete.any() else None
    res["any_given_incomplete"] = float(anyd[~T.complete].mean()) if (~T.complete).any() else None
    out["evaluators"][tier] = res

per = {}
for s, T in D.groupby("surface"):
    known = T[T.succ_t != UNKNOWN]
    per[s] = dict(success_disagree=None if not len(known) else float((known.succ_t != known.succ_g).mean()),
                  false_success=None if not len(known) else float(((known.succ_t == True) & (known.succ_g == False)).mean()),  # noqa: E712
                  count_disagree=float((T.cnt_t != T.cnt_g).mean()),
                  tools_disagree=float(T.apply(lambda x: x.tools_g != x.tools_t, axis=1).mean()))
out["per_surface"] = per
json.dump(out, open("evaluators.json", "w"), indent=1, default=str)
print(json.dumps(out["evaluators"], indent=1, default=str))
