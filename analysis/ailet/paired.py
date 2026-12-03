"""Paired rule-vs-GBT comparison per held-out framework (framework and scenarios both unseen).

For each framework f and scenario fold k, GBT is trained on cases from other frameworks and other
scenario folds and scored on (f, k); predictions are pooled per framework. The rule (tasks.heuristic)
needs no training and is scored on the same cases. A task is scored for a framework only if that
framework has positives for it (T1: incomplete traces; T2: unfaithful; T3: any defect label); CrewAI
has 6 incomplete traces, all from past releases, so its T1 F1 rests on those 6.

Reports, per task: per-framework scores for both methods, the number of frameworks where GBT wins,
the mean paired difference, a bootstrap 95% interval over frameworks, and pooled T4 next to the
per-framework mean (the two summaries differ because frameworks differ in size and prevalence).

Usage: python analysis/ailet/paired.py [ROOT]   (writes paired.json; about 10-20 minutes)
"""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("lb", f"{ROOT}/analysis/learned_baselines.py")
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
fold = {keys[i]: j % 5 for j, i in enumerate(perm)}  # same folds as scen_split.py / rules_t4.py

gbt = {}
for f in fws:
    for k in range(5):
        tr = [e for e in allx if e["framework"] != f and fold[skey(e)] != k]
        te = [e for e in allx if e["framework"] == f and fold[skey(e)] == k]
        if te:
            gbt.update(lb.run(tr, te, "gbm"))
    print("done", f, flush=True)
rule = {e["id"]: tasks.heuristic(e) for e in allx}


def score(te, preds):
    r = tasks.evaluate(te, preds)
    return {"T1": r["T1_completeness"]["defect_f1"], "T2": r["T2_fidelity"]["defect_f1"],
            "T3": r["T3_defects"]["macro_f1"], "T4": r["T4_reconstruction"]["case_exact_match"]}


per = {}
for f in fws:
    te = [e for e in allx if e["framework"] == f]
    has = {"T1": any(not e["label_complete"] for e in te), "T2": any(not e["label_faithful"] for e in te),
           "T3": any(e["label_defects"] for e in te), "T4": True}
    g, r = score(te, gbt), score(te, rule)
    per[f] = {t: ({"gbt": g[t], "rule": r[t], "n_pos": None} if has[t] else None) for t in g}
    per[f]["T1"] and per[f]["T1"].update(n_pos=sum(not e["label_complete"] for e in te))

rng = np.random.default_rng(1)
summary = {}
for t in ("T1", "T2", "T3", "T4"):
    pairs = [(f, v[t]["gbt"], v[t]["rule"]) for f, v in per.items() if v[t] is not None]
    d = np.array([g - r for _, g, r in pairs])
    boot = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(5000)]
    summary[t] = dict(frameworks=len(d), gbt_wins=int((d > 0).sum()), ties=int((d == 0).sum()),
                      losses=[f for f, g, r in pairs if g < r],
                      mean_diff=round(float(d.mean()), 3),
                      ci95=[round(float(np.percentile(boot, 2.5)), 3), round(float(np.percentile(boot, 97.5)), 3)])
summary["T4_pooled"] = {"gbt": score(allx, gbt)["T4"], "rule": score(allx, rule)["T4"]}
out = {"per_framework": per, "summary": summary}
json.dump(out, open("paired.json", "w"), indent=1)
print(json.dumps(summary, indent=1))
