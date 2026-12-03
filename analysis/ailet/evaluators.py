"""Downstream-evaluator experiment: do recording gaps change what trace-based evaluators can conclude?

Four evaluators answer a question about each current-release case. The correct answer comes from ground
truth (emission log and tool-side execution log). A trace-side evaluator sees only what a downstream
consumer has: the emission log and a trace. It answers cautiously and returns one of
  right         determinate and equal to ground truth
  wrong         determinate and different, or a range that excludes ground truth
  undetermined  the trace admits several answers, including the right one
  unknown       the surface does not capture a field the question needs (status), so no answer
Each evaluator runs on the framework-recorded trace and on the ideal trace a contract-satisfying surface
would record (one record per executed call, status ok / error / incomplete for cancelled or unfinished
calls, plus one visible error record per requested call that never executed). A case's verdict is LOST
when the ideal trace answers it rightly but the recorded trace does not (wrong or undetermined).

Questions (the first two are about requested calls, the last two about actual executions):
  succeeded   did every requested call succeed?
  failed      which tools failed or never ran, and how often (a multiset of tool names, not call identities)?
  executions  how many tool executions occurred?
  tools_run   which tools executed?
Caution rules, using only consumer-visible information:
  * fewer records than emitted calls -> some calls are unaccounted for; "failed" is undetermined, and
    "succeeded" abstains unless a visible failure already settles it as False
  * an ok record is taken as evidence of execution (the evaluator trusts ok statuses); error may be a
    rejected call or a failed execution, and incomplete may be a cancelled call that never started, so
    both leave execution undetermined.
  * "failed" compares tool-name multisets (which tools failed, how often), not individual call identities.
  * "unknown" verdicts are excluded from lost/wrong rates; lost counts wrong or undetermined verdicts where
    the ideal trace is right.
  * an emitted call with no record may have executed or not; uncertain for execution questions.

Nothing is rerun; the input is hf-dataset/data/current.parquet.
Usage: python analysis/ailet/evaluators.py [ROOT]   (writes evaluators.json to the current directory)
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
from table_io import read_table  # noqa: E402
df = read_table(ROOT / "hf-dataset/data/current.parquet")

RIGHT, WRONG, UND, UNK = "right", "wrong", "undetermined", "unknown"
MAP = {"ok": "ok", "error": "error", "cancelled": "incomplete", "running": "incomplete"}


def norm(name):
    """Semantic Kernel records plugin-qualified names (tools-echo); a consumer would strip the plugin."""
    return name[len("tools-"):] if isinstance(name, str) and name.startswith("tools-") else name


def ideal_trace(r):
    led = json.loads(r.ledger_json)
    ran = {l["tag"] for l in led}
    recs = [(l["name"], MAP[l["status"]]) for l in led]
    recs += [(e["name"], "error") for e in json.loads(r.emissions_json) if e["tag"] not in ran]
    return recs


def recorded_trace(r, no_status):
    recs = [(norm(e["name"]), e.get("status")) for e in json.loads(r.recorded_json)]
    if no_status:
        recs = [(n, "unknown") for n, _ in recs]
    return recs


def truth(r):
    em = json.loads(r.emissions_json)
    led = json.loads(r.ledger_json)
    by_tag = {l["tag"]: l["status"] for l in led}
    failed = Counter(e["name"] for e in em if by_tag.get(e["tag"]) != "ok")
    return dict(succeeded=not failed, failed=failed, executions=len(led),
                tools_run=frozenset(l["name"] for l in led))


def answer(recs, emitted_names):
    """Cautious answers from a trace plus the emission log. Values are ('exact', v), ('range', lo, hi)
    for counts, ('sets', definite, possible) for tool sets, UND or UNK."""
    n_em, n_rec = len(emitted_names), len(recs)
    has_unknown = any(s in (None, "unknown") for _, s in recs)
    missing = max(0, n_em - n_rec)
    out = {}
    # questions about requested calls
    if has_unknown:
        out["succeeded"] = out["failed"] = UNK
    elif missing:
        any_fail = any(s != "ok" for _, s in recs)
        out["succeeded"] = ("exact", False) if any_fail else UND  # a missing call may or may not have failed
        out["failed"] = UND
    else:
        out["succeeded"] = ("exact", all(s == "ok" for _, s in recs))
        out["failed"] = ("exact", Counter(n for n, s in recs if s != "ok"))
    # questions about executions
    definite = [n for n, s in recs if s == "ok"]
    uncertain = [n for n, s in recs if s != "ok"]
    lo, hi = len(definite), len(definite) + len(uncertain) + missing
    out["executions"] = ("range", lo, hi)
    poss = set(definite) | set(uncertain)
    if missing:
        poss |= set(emitted_names)  # an unaccounted call could be any requested tool
    out["tools_run"] = ("sets", frozenset(definite), frozenset(poss))
    return out


def grade(q, a, t):
    if a == UNK:
        return UNK
    if a == UND:
        return UND
    if a[0] == "exact":
        return RIGHT if a[1] == t else WRONG
    if a[0] == "range":
        _, lo, hi = a
        if not lo <= t <= hi:
            return WRONG
        return RIGHT if lo == hi else UND
    _, definite, possible = a
    if not (definite <= t <= possible):
        return WRONG
    return RIGHT if definite == possible else UND


Q = ("succeeded", "failed", "executions", "tools_run")
NO_STATUS = {f"{r.framework}/{r.surface}" for r in df.itertuples()
             if any(e.get("status") in (None, "unknown") for e in json.loads(r.recorded_json))}

rows = []
for r in df.itertuples():
    if not r.calibrated or r.harness_error:
        continue
    surf = f"{r.framework}/{r.surface}"
    t = truth(r)
    names = [e["name"] for e in json.loads(r.emissions_json)]
    rec = answer(recorded_trace(r, surf in NO_STATUS), names)
    ide = answer(ideal_trace(r), names)
    row = dict(surface=surf, scenario=f"{r.suite}/{r.scenario_id}", tier=r.tier, complete=bool(r.complete))
    for q in Q:
        row[f"{q}_rec"] = grade(q, rec[q], t[q])
        row[f"{q}_ideal"] = grade(q, ide[q], t[q])
    rows.append(row)
D = pd.DataFrame(rows)
assert (D[[f"{q}_ideal" for q in Q]] != WRONG).all().all(), "the ideal trace must never be wrong"


def clustered_ci(flags, groups, B=2000, seed=0):
    flags = np.asarray(flags, float)
    keys = np.asarray(groups)
    uniq = np.unique(keys)
    idx = {k: np.where(keys == k)[0] for k in uniq}
    rng = np.random.default_rng(seed)
    means = [flags[np.concatenate([idx[k] for k in rng.choice(uniq, len(uniq))])].mean() for _ in range(B)]
    return [float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))]


def summarize(T):
    res = {}
    lost_any = np.zeros(len(T), bool)
    wrong_any = np.zeros(len(T), bool)
    for q in Q:
        rec, ide = T[f"{q}_rec"], T[f"{q}_ideal"]
        known = rec != UNK
        lost = (ide == RIGHT) & rec.isin([WRONG, UND])
        wrong = rec == WRONG
        lost_any |= lost.values
        wrong_any |= wrong.values
        res[q] = dict(unknown=float((~known).mean()),
                      lost=float(lost[known].mean()), lost_ci=clustered_ci(lost[known], T.scenario[known]),
                      wrong=float(wrong[known].mean()),
                      undetermined_recorded=float((rec[known] == UND).mean()),
                      undetermined_ideal=float((ide[known] == UND).mean()))
    res["any"] = dict(lost=float(lost_any.mean()), lost_ci=clustered_ci(lost_any, T.scenario),
                      wrong=float(wrong_any.mean()), wrong_ci=clustered_ci(wrong_any, T.scenario))
    res["any_lost_given_complete"] = float(lost_any[T.complete.values].mean())
    res["any_wrong_given_complete"] = float(wrong_any[T.complete.values].mean())
    res["any_lost_given_incomplete"] = float(lost_any[~T.complete.values].mean())
    return res


# Table rows use surfaces that capture status, so every question is answerable on the same cases;
# surfaces without status are summarized separately.
A = D[~D.surface.isin(NO_STATUS)]
out = {"n_cases": int(len(D)), "n_cases_with_status": int(len(A)), "no_status_surfaces": sorted(NO_STATUS),
       "by_tier": {t: summarize(A if t == "all" else A[A.tier == t]) for t in ("stable", "stress", "all")},
       "no_status_by_tier": {t: summarize(D[D.surface.isin(NO_STATUS) & ((D.tier == t) | (t == "all"))])
                             for t in ("stable", "stress", "all")}}
# Wrong 'succeeded' verdicts are false successes or false failures?
for t in ("stable", "stress"):
    T = A[(A.tier == t) & (A.succeeded_rec == WRONG)]
    out["by_tier"][t]["succeeded_wrong_count"] = int(len(T))
out["per_surface"] = {s: {q: dict(lost=float(((T[f"{q}_ideal"] == RIGHT) & T[f"{q}_rec"].isin([WRONG, UND]))[T[f"{q}_rec"] != UNK].mean())
                                  if (T[f"{q}_rec"] != UNK).any() else None,
                                  wrong=float((T[f"{q}_rec"] == WRONG).mean())) for q in Q}
                      for s, T in D.groupby("surface")}
json.dump(out, open("evaluators.json", "w"), indent=1)
print(json.dumps(out["by_tier"], indent=1))
