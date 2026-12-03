"""Per-call recording failure rate by scenario size, each emitted call counted at most once.
Every emitted call falls in exactly one scorer branch:
  executed & unrecorded            -> executed - executed_recorded
  executed & recorded, wrong status -> status_checked - status_correct (only where status is captured)
  never executed & not visible     -> unexecuted - unexecuted_visible (includes never-run calls recorded as ok)
Predicted completeness: (a) homogeneous independent model, one pooled per-call rate;
(b) heterogeneous independent model, a separate per-call rate per surface x size bin."""
import json, sys
import numpy as np
ROOT=sys.argv[1] if len(sys.argv)>1 else str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0,ROOT)
from tracegap.generator import generate
g=json.load(open(f"{ROOT}/results/generated/results.json"))["results"]
sc={s.id:s for s in generate(200,1)}
def ncalls(s):
    n=0
    def w(rs):
        nonlocal n
        for t in rs.turns: n+=len(t.calls)
        if rs.nested: w(rs.nested)
    for rs in s.runs: w(rs)
    return n
def bad(r): return (r["executed"]-r["executed_recorded"])+(r["status_checked"]-r["status_correct"])+(r["unexecuted"]-r["unexecuted_visible"])
def em(r): return r["executed"]+r["unexecuted"]
# sanity: every incomplete case has >=1 bad call or a case-level failure (dup/phantom/isolation)
mism=sum(1 for r in g if (bad(r)>0) != (not r["complete"]))
print("cases where per-call badness disagrees with case verdict:",mism)
bins=[(1,3),(4,6),(7,10),(11,15),(16,99)]
out=[]
for lo,hi in bins:
    rs=[r for r in g if lo<=ncalls(sc[r["scenario"]])<=hi]
    p=sum(map(bad,rs))/sum(map(em,rs))
    homo=np.mean([(1-p)**em(r) for r in rs])
    het=[]
    for a in {r["adapter"] for r in rs}:
        ra=[r for r in rs if r["adapter"]==a]; pa=sum(map(bad,ra))/sum(map(em,ra))
        het+= [(1-pa)**em(r) for r in ra]
    out.append((f"{lo}-{hi}",len(rs),round(float(np.mean([r['complete'] for r in rs])),3),round(p,4),round(float(homo),3),round(float(np.mean(het)),3)))
for o in out: print(o)
