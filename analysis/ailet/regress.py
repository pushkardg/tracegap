"""Logistic regression of case completeness on scenario conditions (generated suite, scenario-clustered CIs).

Usage: python analysis/ailet/regress.py [ROOT]   (writes regress.json to the current directory)
"""
import json, sys, importlib.util
import numpy as np, statsmodels.api as sm
ROOT=sys.argv[1] if len(sys.argv)>1 else str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0,ROOT)
spec=importlib.util.spec_from_file_location("an", f"{ROOT}/analysis/analyze.py"); an=importlib.util.module_from_spec(spec); spec.loader.exec_module(an)
from tracegap.generator import generate
gen=json.load(open(f"{ROOT}/results/generated/results.json"))
feats={s.id:an.features(s) for s in generate(200,1)}
res=gen["results"]
# Surfaces whose completeness never varies (crewai/events is complete on all 400 cases) are perfectly
# separated by their fixed effect, which has no finite MLE; exclude them before building the design.
varying={a for a in {r["adapter"] for r in res} if len({r["complete"] for r in res if r["adapter"]==a})>1}
dropped=sorted({r["adapter"] for r in res}-varying)
res=[r for r in res if r["adapter"] in varying]; surfaces=sorted(varying)
keys=[k for k,_ in an.CONDS if k!="stress"]
X=[[float(feats[r["scenario"]][k]) for k in keys]+[np.log1p(feats[r["scenario"]]["calls"])]+[float(r["adapter"]==a) for a in surfaces[1:]] for r in res]
y=[int(r["complete"]) for r in res]; g=[r["scenario"] for r in res]
X=sm.add_constant(np.array(X))
m=sm.Logit(np.array(y),X).fit(disp=0,cov_type="cluster",cov_kwds={"groups":np.unique(g,return_inverse=True)[1]})
names=["const"]+keys+["log1p_calls"]
for i,n in enumerate(names):
    lo,hi=m.conf_int()[i]; print(f"{n:14s} {m.params[i]:+.2f} [{lo:+.2f},{hi:+.2f}] OR={np.exp(m.params[i]):.2f} [{np.exp(lo):.2f},{np.exp(hi):.2f}] p={m.pvalues[i]:.3g}")
print("n",len(y),"scenarios",len(set(g)),"excluded surfaces (no outcome variation):",dropped)
out = {"n": len(y), "scenarios": len(set(g)), "excluded_surfaces": dropped,
       "odds_ratios": {n: dict(or_=float(np.exp(m.params[i])), lo=float(np.exp(m.conf_int()[i][0])),
                               hi=float(np.exp(m.conf_int()[i][1])), p=float(m.pvalues[i]))
                       for i, n in enumerate(names) if n != "const"}}
json.dump(out, open("regress.json", "w"), indent=1)
