"""Selective auditing: can a learned validator decide which traces to audit against independent evidence?

Every task case gets a held-out probability of being incomplete (T1) from gradient-boosted trees trained
with its framework AND its scenario fold unseen (the LOFO+scenario protocol of scen_split.py: five
scenario folds, seed 0). Traces are ranked by that probability and audited from the top. We compare:
  gbt     ranked by predicted probability
  rules   rule-flagged traces first (rule: an absent call never ran), ties broken at random (expected value)
  random  expected value of auditing a random subset
and report recall of incomplete traces at audit budgets, precision, average precision (PR-AUC),
Brier score, and the budget needed to find 90% of incomplete traces.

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
json.dump(out, open("audit.json", "w"), indent=1)
print(json.dumps(out, indent=1))
