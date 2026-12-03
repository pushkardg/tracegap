import json, sys, math
from collections import Counter, defaultdict
import numpy as np
ROOT=sys.argv[1] if len(sys.argv)>1 else str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0, ROOT)
from tracegap.tiers import tier, tiers_for, scenarios_for
from tracegap.tasks import defects_from
core=json.load(open(f"{ROOT}/results/results.json")); gen=json.load(open(f"{ROOT}/results/generated/results.json"))
rows=[]
for d in (core,gen):
    t=tiers_for(d); sc=scenarios_for(d)
    for r in d["results"]:
        r=dict(r); r["tier"]=t[r["scenario"]]; r["suite"]="core" if d is core else "gen"; rows.append(r)
st=[r for r in rows if r["tier"]=="stable"]; ss=[r for r in rows if r["tier"]=="stress"]
print("stable",len(st),sum(r["complete"] for r in st)/len(st), "stress",len(ss),sum(r["complete"] for r in ss)/len(ss))
surf=sorted({r["adapter"] for r in rows})
per=[np.mean([r["complete"] for r in st if r["adapter"]==a]) for a in surf]
print("mean of per-surface stable", np.mean(per), "n per surface", Counter(r["adapter"] for r in st).most_common(2))
C={"C1":{"missing_call"},"C2":{"false_success","status_mismatch"},"C3":{"invisible_attempt"},"C4":{"duplicate","phantom"},"C5":{"isolation"}}
out={}
print("\nsurface  | C1 C2 C3 C4 C5 | complete&faithful% | faithful% | stable fail->ok")
for a in surf:
    rs=[r for r in st if r["adapter"]==a]
    labs=[set(defects_from(r["failures"],[])) for r in rs]
    v={c:100*np.mean([bool(l&s) for l in labs]) for c,s in C.items()}
    cf=100*np.mean([r["complete"] and r["faithful"] for r in rs]); f=100*np.mean([r["faithful"] for r in rs])
    out[a]=dict(v, cf=cf, f=f, n=len(rs))
    print(f"{a:28s}", " ".join(f"{v[c]:5.1f}" for c in C), f"{cf:6.1f} {f:6.1f}", sum(r["misreported_ok"] for r in rs))
# fail->ok by surface all tiers, and how many cases had no recorded call executed
print("\nfail->ok all:",{a:sum(r["misreported_ok"] for r in rows if r["adapter"]==a) for a in surf if sum(r["misreported_ok"] for r in rows if r["adapter"]==a)})
# cases that are vacuously faithful: nothing checked
vac=[r for r in st if r["args_checked"]+r["output_checked"]==0]
print("stable cases with no fidelity field checked:",len(vac), Counter(r["adapter"] for r in vac).most_common(5))
# per-call rates: see percall.py (counts each emitted call once)
json.dump(out,open("percond.json","w"),indent=1)
