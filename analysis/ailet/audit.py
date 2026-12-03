"""Selective auditing: can a learned validator decide which traces to audit against independent evidence?

Every task case gets a held-out probability of being incomplete (T1) from gradient-boosted trees trained
with its framework AND its scenario fold unseen (the LOFO+scenario protocol of scen_split.py: five
scenario folds, seed 0). Traces are ranked by that probability and audited from the top. We compare:
  gbt     ranked by predicted probability
  rules   rule-flagged traces first (rule: an absent call never ran), ties broken at random (expected value)
  random  expected value of auditing a random subset
and report recall of incomplete traces at audit budgets, precision, average precision (PR-AUC),
Brier score, and the budget needed to find 90% of incomplete traces. Budgets count traces, i.e. they
assume equal audit cost per trace; a cost-weighted variant counts emitted calls instead. Robustness:
per-framework results (ranking within each framework) and current-release observations only.

Usage: python analysis/ailet/audit.py [ROOT]   (writes audit.json to the cwd; ~5 min)
"""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, brier_score_loss

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("lb", ROOT / "analysis/learned_baselines.py")
lb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lb)
from tracegap import tasks  # noqa: E402

allx = lb.load_all()
fws = sorted({e["framework"] for e in allx})


def skey(e):
    p = e["id"].split("/")
    return ("core" if p[1] == "core" else "gen", p[-2])


keys = sorted({skey(e) for e in allx})
perm = np.random.default_rng(0).permutation(len(keys))
fold = {keys[i]: j % 5 for j, i in enumerate(perm)}
X = {e["id"]: lb.case_features(e) for e in allx}

prob = {}
for f in fws:
    for k in range(5):
        tr = [e for e in allx if e["framework"] != f and fold[skey(e)] != k]
        te = [e for e in allx if e["framework"] == f and fold[skey(e)] == k]
        if not te:
            continue
        y = np.array([not e["label_complete"] for e in tr])
        m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, random_state=0)
        m.fit(np.stack([X[e["id"]] for e in tr]), y)
        p = m.predict_proba(np.stack([X[e["id"]] for e in te]))[:, list(m.classes_).index(True)]
        prob.update({e["id"]: float(v) for e, v in zip(te, p)})

ids = [e["id"] for e in allx]
y = np.array([not e["label_complete"] for e in allx])
p = np.array([prob[i] for i in ids])
rule = np.array([not tasks.heuristic(e)["complete"] for e in allx], float)
N, P = len(y), int(y.sum())
budgets = [0.05, 0.10, 0.20, 0.50]


def curve_from_order(order):
    found = np.cumsum(y[order])
    return found


def stats_ranked(score, rng_ties=None, reps=200):
    """Recall/precision at budgets; for tied scores average over random tie-breaks."""
    rng = np.random.default_rng(1)
    rec = {b: [] for b in budgets}
    need90 = []
    for _ in range(reps if rng_ties else 1):
        jitter = rng.random(N) * 1e-9 if rng_ties else np.zeros(N)
        order = np.argsort(-(score + jitter), kind="stable")
        found = curve_from_order(order)
        for b in budgets:
            rec[b].append(found[int(round(b * N)) - 1] / P)
        need90.append((np.searchsorted(found, 0.9 * P) + 1) / N)
    return {f"recall@{int(b*100)}%": float(np.mean(rec[b])) for b in budgets} | \
           {f"precision@{int(b*100)}%": float(np.mean(rec[b]) * P / round(b * N)) for b in budgets} | \
           {"budget_for_90pct_recall": float(np.mean(need90))}


out = {"n": N, "incomplete": P, "prevalence": P / N,
       "gbt": stats_ranked(p) | {"average_precision": float(average_precision_score(y, p)),
                                 "brier": float(brier_score_loss(y, p))},
       "rules": stats_ranked(rule, rng_ties=True) | {"average_precision": float(average_precision_score(y, rule))},
       "random": {f"recall@{int(b*100)}%": b for b in budgets} | {"budget_for_90pct_recall": 0.9,
                                                                   "average_precision": P / N}}
# --- robustness ---------------------------------------------------------------
ncalls = np.array([max(1, len(json.loads(e["emissions_json"]))) for e in allx])


def budget90(order, cost):
    found = np.cumsum(y[order])
    spent = np.cumsum(cost[order])
    return float(spent[np.searchsorted(found, 0.9 * P)] / cost.sum())


out["cost_weighted"] = {"gbt_calls_for_90pct": budget90(np.argsort(-p, kind="stable"), ncalls),
                        "gbt_by_risk_per_call_calls_for_90pct": budget90(np.argsort(-(p / ncalls), kind="stable"), ncalls),
                        "random_calls_for_90pct": 0.9}
per = {}
for f in fws:
    m = np.array([e["framework"] == f for e in allx])
    yf, pf = y[m], p[m]
    if yf.sum() == 0:
        continue
    order = np.argsort(-pf, kind="stable")
    found = np.cumsum(yf[order])
    per[f] = {"n": int(m.sum()), "incomplete": int(yf.sum()),
              "recall@20%": float(found[int(round(0.2 * m.sum())) - 1] / yf.sum()),
              "budget_for_90pct_recall": float((np.searchsorted(found, 0.9 * yf.sum()) + 1) / m.sum()),
              "prevalence": float(yf.mean()),
              "average_precision": float(average_precision_score(yf, pf))}
out["per_framework"] = per
for k in ("budget_for_90pct_recall", "average_precision"):
    v = [d[k] for d in per.values()]
    out[f"per_framework_{k}_mean_sd_range"] = [float(np.mean(v)), float(np.std(v)), float(min(v)), float(max(v))]
cur = np.array([i.startswith("current/") for i in ids])
yc, pc = y[cur], p[cur]
oc = np.argsort(-pc, kind="stable")
fc = np.cumsum(yc[oc])
rc = rule[cur]
rng2 = np.random.default_rng(1)
rule_need = []
for _ in range(200):
    o = np.argsort(-(rc + rng2.random(len(rc)) * 1e-9), kind="stable")
    f_ = np.cumsum(yc[o])
    rule_need.append((np.searchsorted(f_, 0.9 * yc.sum()) + 1) / cur.sum())
out["current_only"] = {"rules_budget_for_90pct_recall": float(np.mean(rule_need)),
                       "minimum_budget_for_90pct_recall": float(0.9 * yc.mean()),
                       "n": int(cur.sum()), "prevalence": float(yc.mean()),
                       "recall@20%": float(fc[int(round(0.2 * cur.sum())) - 1] / yc.sum()),
                       "budget_for_90pct_recall": float((np.searchsorted(fc, 0.9 * yc.sum()) + 1) / cur.sum()),
                       "average_precision": float(average_precision_score(yc, pc))}
# current releases only: per framework (with the minimum possible budget, 0.9 x prevalence) and in calls
percur = {}
for f in fws:
    m = cur & np.array([e["framework"] == f for e in allx])
    yf, pf = y[m], p[m]
    if yf.sum() == 0:
        continue
    found = np.cumsum(yf[np.argsort(-pf, kind="stable")])
    percur[f] = {"n": int(m.sum()), "incomplete": int(yf.sum()),
                 "budget_for_90pct_recall": float((np.searchsorted(found, 0.9 * yf.sum()) + 1) / m.sum()),
                 "minimum_budget_for_90pct_recall": float(0.9 * yf.mean())}
out["current_only"]["per_framework"] = percur
v = [d["budget_for_90pct_recall"] for d in percur.values()]
out["current_only"]["per_framework_budget_range"] = [float(min(v)), float(max(v))]
out["current_only"]["per_framework_gap_to_minimum_range"] = [
    float(min(d["budget_for_90pct_recall"] - d["minimum_budget_for_90pct_recall"] for d in percur.values())),
    float(max(d["budget_for_90pct_recall"] - d["minimum_budget_for_90pct_recall"] for d in percur.values()))]
cc = ncalls[cur]
_found = np.cumsum(yc[oc]); _spent = np.cumsum(cc[oc])
out["current_only"]["gbt_calls_for_90pct"] = float(_spent[np.searchsorted(_found, 0.9 * yc.sum())] / cc.sum())
# minimum in calls: audit the cheapest incomplete traces first
_omin = np.lexsort((cc, ~yc.astype(bool)))
_fm = np.cumsum(yc[_omin]); _sm = np.cumsum(cc[_omin])
out["current_only"]["minimum_calls_for_90pct"] = float(_sm[np.searchsorted(_fm, 0.9 * yc.sum())] / cc.sum())
# pooled per-framework minimum, for the gap
for f, d in out["per_framework"].items():
    d["minimum_budget_for_90pct_recall"] = 0.9 * d["prevalence"]
json.dump(out, open("audit.json", "w"), indent=1)
print(json.dumps(out, indent=1))
