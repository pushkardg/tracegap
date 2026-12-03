"""Penalized logistic regression that keeps every surface, including perfectly complete crewai/events.

Same design as regress.py (binary scenario conditions, log call count, surface fixed effects) on all 6,000
generated cases, fitted with an L2 penalty (sklearn, C=10; the intercept and all coefficients are
penalized equally) so the separated fixed effect stays finite. 95% intervals from a scenario-clustered
bootstrap (500 resamples). Also reports pairwise correlations between the binary conditions.

Usage: python analysis/ailet/regress_penalized.py [ROOT]
"""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("an", ROOT / "analysis/analyze.py")
an = importlib.util.module_from_spec(spec)
spec.loader.exec_module(an)
from tracegap.generator import generate  # noqa: E402

gen = json.loads((ROOT / "results/generated/results.json").read_text())
feats = {s.id: an.features(s) for s in generate(200, 1)}
res = gen["results"]
surfaces = sorted({r["adapter"] for r in res})
keys = [k for k, _ in an.CONDS if k != "stress"]
X = np.array([[float(feats[r["scenario"]][k]) for k in keys] + [np.log1p(feats[r["scenario"]]["calls"])]
              + [float(r["adapter"] == a) for a in surfaces[1:]] for r in res])
y = np.array([int(r["complete"]) for r in res])
g = np.array([r["scenario"] for r in res])
names = keys + ["log1p_calls"]


def fit(Xs, ys):
    return LogisticRegression(C=10, max_iter=5000).fit(Xs, ys).coef_[0][:len(names)]


point = fit(X, y)
uniq = np.unique(g)
idx = {s: np.where(g == s)[0] for s in uniq}
rng = np.random.default_rng(0)
boots = []
for _ in range(500):
    sel = np.concatenate([idx[s] for s in rng.choice(uniq, len(uniq))])
    boots.append(fit(X[sel], y[sel]))
boots = np.array(boots)
out = {}
for i, n in enumerate(names):
    lo, hi = np.percentile(boots[:, i], [2.5, 97.5])
    out[n] = dict(odds_ratio=round(float(np.exp(point[i])), 2), ci=[round(float(np.exp(lo)), 2), round(float(np.exp(hi)), 2)])
sc = np.array([[float(feats[s][k]) for k in keys] for s in sorted(feats)])
corr = np.corrcoef(sc.T)
out["condition_correlations_over_scenarios"] = {f"{keys[i]}~{keys[j]}": round(float(corr[i, j]), 2)
                                                for i in range(len(keys)) for j in range(i + 1, len(keys))
                                                if abs(corr[i, j]) >= 0.2}
json.dump(out, open("regress_penalized.json", "w"), indent=1)
print(json.dumps(out, indent=1))
