"""Rules baseline under every protocol, and GBT T4 split by complete/incomplete traces."""
import json, sys, importlib.util
import numpy as np
ROOT=sys.argv[1] if len(sys.argv)>1 else str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0,ROOT)
spec=importlib.util.spec_from_file_location("lb", f"{ROOT}/analysis/learned_baselines.py"); lb=importlib.util.module_from_spec(spec); spec.loader.exec_module(lb)
from tracegap import tasks
from sklearn.ensemble import HistGradientBoostingClassifier
allx=lb.load_all(); fws=sorted({e["framework"] for e in allx})
def skey(e):
    p=e["id"].split("/"); return ("core" if p[1]=="core" else "gen", p[-2])
keys=sorted({skey(e) for e in allx}); rng=np.random.default_rng(0); perm=rng.permutation(len(keys))
fold={keys[i]:j%5 for j,i in enumerate(perm)}
rules={e["id"]:tasks.heuristic(e) for e in allx}
def ev(te,p):
    r=tasks.evaluate(te,p); return {"T1":r["T1_completeness"]["defect_f1"],"T2":r["T2_fidelity"]["defect_f1"],"T3":r["T3_defects"]["macro_f1"],"T4":r["T4_reconstruction"]["case_exact_match"]}
out={"rules":{}}
# random split (5 seeds as in learned_baselines)
rs=[]
for seed in range(5):
    perm2=np.random.default_rng(100+seed).permutation(len(allx)); te=[allx[i] for i in perm2[int(0.8*len(allx)):]]
    rs.append(ev(te,rules))
out["rules"]["random"]={t:float(np.mean([r[t] for r in rs])) for t in rs[0]}
out["rules"]["heldout"]=ev([e for e in allx if lb.split_of(e["framework"])=="test"],rules)
out["rules"]["scen_pooled"]=ev(allx,rules)
per={}
for f in fws:
    te=[e for e in allx if e["framework"]==f]; r=ev(te,rules)
    per[f]={"T1":r["T1"] if any(not e["label_complete"] for e in te) else None,"T3":r["T3"] if any(e["label_defects"] for e in te) else None,"T4":r["T4"],
            "T2":r["T2"] if any(not e["label_faithful"] for e in te) else None}
out["rules"]["lofo"]={t:(float(np.mean([v[t] for v in per.values() if v[t] is not None])),float(np.std([v[t] for v in per.values() if v[t] is not None]))) for t in ("T1","T2","T3","T4")}
print(json.dumps(out),flush=True)
# T4 GBT under official split and LOFO+scen, split by label_complete
def t4(train,test):
    C=[(f,s) for e in train for f,s in zip(lb.call_features(e),e["label_call_status"])]
    m=HistGradientBoostingClassifier(max_iter=300,learning_rate=0.08,random_state=0).fit(np.stack([f for f,_ in C]),np.array([s for _,s in C]))
    return {e["id"]:list(m.predict(np.stack(lb.call_features(e)))) for e in test}
def split_exact(te,pred):
    res={}
    for name,sel in (("complete",lambda e:e["label_complete"]),("incomplete",lambda e:not e["label_complete"])):
        xs=[e for e in te if sel(e)]
        res[name]=(float(np.mean([list(pred[e["id"]])==list(e["label_call_status"]) for e in xs])),len(xs))
    return res
tr=[e for e in allx if lb.split_of(e["framework"])=="train"]; te=[e for e in allx if lb.split_of(e["framework"])=="test"]
out["t4_heldout"]={"gbm":split_exact(te,t4(tr,te)),"rules":split_exact(te,{k:v["call_status"] for k,v in rules.items()})}
print(json.dumps(out["t4_heldout"]),flush=True)
pred={}
for f in fws:
    for k in range(5):
        tr=[e for e in allx if e["framework"]!=f and fold[skey(e)]!=k]; te=[e for e in allx if e["framework"]==f and fold[skey(e)]==k]
        if te: pred.update(t4(tr,te))
out["t4_lofo_scen"]={"gbm":split_exact(allx,pred),"rules":split_exact(allx,{k:v["call_status"] for k,v in rules.items()})}
per={}
for f in fws:
    te=[e for e in allx if e["framework"]==f]
    per[f]={"gbm":split_exact(te,pred),"rules":split_exact(te,{k:v["call_status"] for k,v in rules.items()})}
out["t4_lofo_scen_per_framework"]=per
def msd(kind,name):
    v=[d[kind][name][0] for d in per.values() if d[kind][name][1]>0]
    return [float(np.mean(v)),float(np.std(v)),len(v)]
out["t4_lofo_scen_framework_mean_sd"]={k:{n:msd(k,n) for n in ("complete","incomplete")} for k in ("gbm","rules")}
print(json.dumps(out["t4_lofo_scen"]),flush=True)
json.dump(out,open("rules_t4.json","w"),indent=1)
