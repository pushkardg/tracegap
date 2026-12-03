"""Scenario-held-out and framework+scenario-held-out evaluation for TraceGap T1-T4 (GBT, LR)."""
import json, sys, importlib.util, time
import numpy as np
ROOT=sys.argv[1] if len(sys.argv)>1 else str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0,ROOT)
spec=importlib.util.spec_from_file_location("lb", f"{ROOT}/analysis/learned_baselines.py"); lb=importlib.util.module_from_spec(spec); spec.loader.exec_module(lb)
from tracegap import tasks
cf,cl={},{}
_case,_call=lb.case_features,lb.call_features
lb.case_features=lambda e: cf[e["id"]] if e["id"] in cf else cf.setdefault(e["id"],_case(e))
lb.call_features=lambda e: cl[e["id"]] if e["id"] in cl else cl.setdefault(e["id"],_call(e))
allx=lb.load_all()
def skey(e):
    p=e["id"].split("/"); return ("core" if p[1]=="core" else "gen", p[-2])
keys=sorted({skey(e) for e in allx}); rng=np.random.default_rng(0); perm=rng.permutation(len(keys))
fold={keys[i]:j%5 for j,i in enumerate(perm)}
fws=sorted({e["framework"] for e in allx})
def pooled(pairs, kind):
    preds={}
    for tr,te in pairs:
        if te: preds.update(lb.run(tr,te,kind))
    return preds
def per_fw_mean(preds):
    out={}
    for f in fws:
        te=[e for e in allx if e["framework"]==f and e["id"] in preds]
        ev=tasks.evaluate(te,preds)
        pos1=any(not e["label_complete"] for e in te); pos2=any(not e["label_faithful"] for e in te); pos3=any(e["label_defects"] for e in te)
        out[f]={"T1":ev["T1_completeness"]["defect_f1"] if pos1 else None,"T2":ev["T2_fidelity"]["defect_f1"] if pos2 else None,
                "T3":ev["T3_defects"]["macro_f1"] if pos3 else None,"T4":ev["T4_reconstruction"]["case_exact_match"]}
    agg={t:(float(np.mean([v[t] for v in out.values() if v[t] is not None])),float(np.std([v[t] for v in out.values() if v[t] is not None])),
            sum(v[t] is not None for v in out.values())) for t in ("T1","T2","T3","T4")}
    return agg,out
def overall(preds):
    te=[e for e in allx if e["id"] in preds]; ev=tasks.evaluate(te,preds)
    return {"T1":ev["T1_completeness"]["defect_f1"],"T2":ev["T2_fidelity"]["defect_f1"],"T3":ev["T3_defects"]["macro_f1"],"T4":ev["T4_reconstruction"]["case_exact_match"]}
res={}
KINDS=sys.argv[2:] or ["gbm"]
for kind in KINDS:
    t=time.time()
    scen=pooled([([e for e in allx if fold[skey(e)]!=k],[e for e in allx if fold[skey(e)]==k]) for k in range(5)],kind)
    lofo=pooled([([e for e in allx if e["framework"]!=f],[e for e in allx if e["framework"]==f]) for f in fws],kind)
    both=pooled([([e for e in allx if e["framework"]!=f and fold[skey(e)]!=k],[e for e in allx if e["framework"]==f and fold[skey(e)]==k]) for f in fws for k in range(5)],kind)
    res[kind]={"scenario_heldout_pooled":overall(scen),"lofo":per_fw_mean(lofo)[0],"lofo_scenario":per_fw_mean(both)[0],
               "lofo_scenario_perfw":per_fw_mean(both)[1]}
    print(kind, round(time.time()-t), json.dumps({k:v for k,v in res[kind].items() if k!="lofo_scenario_perfw"}), flush=True)
json.dump(res,open("scen_split_" + "_".join(KINDS) + ".json", "w"),indent=1)
