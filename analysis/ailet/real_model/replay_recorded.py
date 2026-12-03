"""Replay recorded model responses through every surface and compare with the scripted verdicts.

Each recording (record_claude.py) becomes a scenario whose scripted model returns exactly the recorded
responses: the provider's call ids, the model's own arguments, its calls-per-turn and its number of turns.
The scenario keeps the source scenario's registered tools, turn delays, ending (cancellation, model error,
turn limit) and limits, so only what the model emitted changes. Every call gets the model's own tag if it
supplied a unique one, otherwise a fresh unique tag (counted in the output).

A recording "matches the pattern" of its source when every turn requests the same tools with the same
validity (accepted or rejected by the framework) as the scripted scenario. For matching recordings the
verdicts should agree with the scripted ones; for the others the comparison is reported separately.

  # run inside each framework env (no API key needed):
  venvs/core/bin/python analysis/ailet/real_model/replay_recorded.py run [--recorded DIR] ADAPTER...
  # merge and compare with results/results.json:
  python analysis/ailet/real_model/replay_recorded.py merge replay_*.json
  # pipeline check without a model: provider-style ids (toolu_...) on the scripted calls
  ... replay_recorded.py run --synthetic ADAPTER...
"""
from __future__ import annotations

import asyncio
import copy
import json
import random
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tracegap.core import Call, RunScript, Scenario, Turn  # noqa: E402
from tracegap.scenarios import SCENARIOS  # noqa: E402

SRC = {s.id: s for s in SCENARIOS}
IDS = [f"S{i:02d}" for i in range(1, 21) if i != 11]

from tracegap.adapters.reference import _validate  # noqa: E402
from tracegap.tools import TOOLS  # noqa: E402


def validity(name, args, tools):
    if name not in tools or name not in TOOLS:
        return "rejected"
    try:
        _validate(TOOLS[name], args)
    except TypeError:
        return "rejected"
    return "accepted"


def pattern(turns, tools):
    return [sorted((c["name"], validity(c["name"], c["input"], tools)) for c in t) for t in turns]


def source_turns(s):
    return [[{"id": c.call_id, "name": c.name, "input": dict(c.args)} for c in t.calls] for t in s.runs[0].turns if t.calls]


def synthetic(sid):
    rng = random.Random(sid)
    turns = source_turns(SRC[sid])
    for t in turns:
        for c in t:
            c["id"] = "toolu_01" + "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(22))
    return dict(scenario=sid, model="synthetic", turns=turns, final="done")


def to_scenario(rec):
    src = SRC[rec["scenario"]]
    src_turns = src.runs[0].turns
    seen, retagged, turns = set(), 0, []
    n = 0
    for i, t in enumerate(rec["turns"]):
        calls = []
        for c in t:
            n += 1
            args = dict(c["input"])
            tag = args.get("tag")
            if not isinstance(tag, str) or tag in seen:
                tag, retagged = f"rt{n}", retagged + 1
            seen.add(tag)
            args["tag"] = tag
            calls.append(Call(name=c["name"], args=args, call_id=c["id"]))
        delay = src_turns[i].delay if i < len(src_turns) and src_turns[i].calls else 0.0
        turns.append(Turn(calls=calls, delay=delay))
    end = src_turns[-1]
    if end.raise_error:
        turns.append(Turn(raise_error=end.raise_error))
    else:
        turns.append(Turn(final=rec.get("final") or "done", delay=end.delay))
    scn = Scenario(f"R{src.id[1:]}", src.category, src.title, src.description,
                   [RunScript(turns=turns)], tools=list(src.tools),
                   cancel_after=src.cancel_after, max_model_calls=src.max_model_calls)
    match = pattern(rec["turns"], src.tools) == pattern(source_turns(src), src.tools)
    if src.max_model_calls:  # a turn limit cuts the run; compare only what the limit lets through
        k = src.max_model_calls
        match = pattern(rec["turns"][:k], src.tools) == pattern(source_turns(src)[:k], src.tools)
    return scn, match, retagged


def load_recordings(d, synth):
    if synth:
        return [synthetic(s) for s in IDS]
    return [json.loads(p.read_text()) for p in sorted(Path(d).glob("S*.json"))]


async def run(adapters, recs):
    from tracegap.adapters import ADAPTERS
    from tracegap.harness import run_case
    rows = []
    for key in adapters:
        for rec in recs:
            scn, match, retagged = to_scenario(rec)
            for mode in ("invoke", "stream"):
                r = await run_case(ADAPTERS[key](), copy.deepcopy(scn), mode)
                rows.append(dict(surface=key, scenario=rec["scenario"], mode=mode, model=rec.get("model"),
                                 pattern_match=match, retagged=retagged, calls=sum(len(t) for t in rec["turns"]),
                                 turns=len(rec["turns"]), complete=r.complete, faithful=r.faithful,
                                 error=r.error, failures=sorted(r.failures)))
        print(key, "done", flush=True)
    return rows


def merge(paths):
    rows = [r for p in paths for r in json.loads(Path(p).read_text())]
    base = {(r["adapter"], r["scenario"], r["mode"]): r for r in json.loads((ROOT / "results/results.json").read_text())["results"]}
    out = {"model": sorted({r["model"] for r in rows}), "cases": len(rows)}
    for label, R in (("pattern_match", [r for r in rows if r["pattern_match"]]),
                     ("pattern_differs", [r for r in rows if not r["pattern_match"]])):
        agree = [r["complete"] == base[(r["surface"], r["scenario"], r["mode"])]["complete"] for r in R]
        agree_f = [r["faithful"] == base[(r["surface"], r["scenario"], r["mode"])]["faithful"] for r in R]
        out[label] = dict(scenarios=sorted({r["scenario"] for r in R}), cases=len(R),
                          same_completeness_verdict=sum(agree), same_fidelity_verdict=sum(agree_f),
                          replay_complete_pct=round(100 * sum(r["complete"] for r in R) / max(1, len(R)), 1),
                          scripted_complete_pct=round(100 * sum(base[(r["surface"], r["scenario"], r["mode"])]["complete"] for r in R) / max(1, len(R)), 1),
                          differing=[[r["surface"], r["scenario"], r["mode"]] for r, a in zip(R, agree) if not a])
    out["retagged_calls"] = sum(r["retagged"] for r in rows if r["mode"] == "invoke") // max(1, len({r["surface"] for r in rows}))
    out["harness_errors"] = sum(bool(r["error"]) for r in rows)
    name = "replay_synthetic.json" if out["model"] == ["synthetic"] else "replay_real.json"
    Path(name).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k not in ("pattern_match", "pattern_differs")}))
    for k in ("pattern_match", "pattern_differs"):
        print(k, {x: y for x, y in out[k].items() if x != "differing"}, out[k]["differing"][:10])


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "merge":
        merge(args)
    else:
        synth = "--synthetic" in args
        d = str(ROOT / "results/ailet/real_model/recorded")
        if "--recorded" in args:
            d = args[args.index("--recorded") + 1]
            args = [a for a in args if a not in ("--recorded", d)]
        adapters = [a for a in args if not a.startswith("--")]
        rows = asyncio.run(run(adapters, load_recordings(d, synth)))
        tag = "synthetic" if synth else "real"
        Path(f"replay_{tag}_{adapters[0].split('/')[0]}.json").write_text(json.dumps(rows, indent=1))
