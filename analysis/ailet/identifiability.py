"""Empirical identifiability: do observationally identical inputs carry different ground-truth labels?

A validator sees O = (surface, mode, run outcome, emission log, recorded trace), with the harness tag
masked, as in the learning tasks. If two cases share O but differ in label, no function of O can be
right on both. For each representation we report the number of conflicting groups and the accuracy
ceiling A_max = (1/N) * sum_o max_y n(o, y) for T1 (complete?) and T4 (per-call execution status).

Representations:
  full      the complete observation O (run-group ids canonicalized to first-appearance order)
  features  the 24 surface-agnostic case features used by the GBT baseline (T1 only)

Usage: python analysis/ailet/identifiability.py [ROOT]   (writes identifiability.json to the cwd)
"""
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("lb", ROOT / "analysis/learned_baselines.py")
lb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lb)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from table_io import read_table  # noqa: E402
df = pd.concat([read_table(ROOT / f"hf-dataset/tasks/{s}.parquet") for s in ("train", "validation", "test")],
               ignore_index=True)


def canon_recorded(js):
    rec = json.loads(js)
    gmap = {}
    out = []
    for e in rec:
        g = e.get("group")
        if g not in gmap:
            gmap[g] = len(gmap)
        e = dict(e, group=gmap[g])
        out.append(e)
    return json.dumps(out, sort_keys=True)


def full_key(r, surface=True):
    return json.dumps([f"{r.framework}/{r.surface}" if surface else None, r.mode, r.run_outcome,
                       json.loads(r.emissions_json), canon_recorded(r.recorded_json)], sort_keys=True)


def ceiling(keys, labels):
    groups = defaultdict(Counter)
    for k, y in zip(keys, labels):
        groups[k][y] += 1
    n = len(keys)
    correct = sum(c.most_common(1)[0][1] for c in groups.values())
    conflicting = [k for k, c in groups.items() if len(c) > 1]
    affected = sum(sum(groups[k].values()) for k in conflicting)
    return dict(n=n, distinct_observations=len(groups), conflicting_groups=len(conflicting),
                cases_in_conflicting_groups=affected, accuracy_ceiling=correct / n), groups, conflicting


out = {}
fkeys = [full_key(r) for r in df.itertuples()]
y1 = [bool(v) for v in df.label_complete]
y4 = [tuple(v) for v in df.label_call_status]
out["full_T1"], g1, c1 = ceiling(fkeys, y1)
out["full_T4"], g4, c4 = ceiling(fkeys, y4)
# Surface-blind: the validator does not know which surface produced the trace (as for an unseen framework)
bkeys = [full_key(r, surface=False) for r in df.itertuples()]
out["blind_T1"], gb, cb = ceiling(bkeys, y1)
out["blind_T4"], _, _ = ceiling(bkeys, y4)
bidx = defaultdict(list)
for i, k in enumerate(bkeys):
    bidx[k].append(i)
out["blind_T1_examples"] = [{"ids": df.iloc[bidx[k]].id.tolist(), "label_complete": df.iloc[bidx[k]].label_complete.tolist(),
                             "call_status": [list(v) for v in df.iloc[bidx[k]].label_call_status]} for k in cb[:30]]
t4idx = defaultdict(list)
for i, k in enumerate(fkeys):
    t4idx[k].append(i)
out["full_T4_conflict_surfaces"] = sorted({"/".join(df.iloc[i].id.split("/")[2:4]) for k in c4 for i in t4idx[k]})
out["full_T4_examples"] = [{"ids": df.iloc[t4idx[k]].id.tolist(), "call_status": [list(v) for v in df.iloc[t4idx[k]].label_call_status]} for k in c4]

# Show what the conflicts are: which ids collide, with which labels
examples = []
idx = defaultdict(list)
for i, k in enumerate(fkeys):
    idx[k].append(i)
for k in c1[:200]:
    rows = df.iloc[idx[k]]
    examples.append({"ids": rows.id.tolist(), "label_complete": rows.label_complete.tolist(),
                     "call_status": [list(v) for v in rows.label_call_status]})
out["full_T1_examples"] = examples[:20]
kinds = Counter()
for ex in examples:
    sc = {i.split("/")[-2] for i in ex["ids"]}
    src = {i.split("/")[0] for i in ex["ids"]}
    kinds[("same scenario" if len(sc) == 1 else "different scenarios",
           "across releases" if len({i.split("/")[4] for i in ex["ids"]}) > 1 else "same release",
           "+".join(sorted(src)))] += 1
out["full_T1_conflict_kinds"] = {" | ".join(k): v for k, v in kinds.items()}

ex = [dict(e, id=e["id"]) for e in df.to_dict("records")]
feat_keys = [tuple(round(float(x), 6) for x in lb.case_features(e)) for e in ex]
out["features_T1"], _, _ = ceiling(feat_keys, y1)

json.dump(out, open("identifiability.json", "w"), indent=1, default=str)
print(json.dumps({k: v for k, v in out.items() if not k.endswith("examples")}, indent=1, default=str))
for e in out["full_T1_examples"][:5]:
    print(e)
