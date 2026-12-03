"""Does the cancellation finding depend on how the harness cancels?

The benchmark cancels a run by calling ``task.cancel()`` on it after the scenario's delay. Applications
usually cancel through other routes. This script re-runs every core cancellation scenario (S17, S18)
and the first 18 generated scenarios that cancel, on the given surfaces, in both modes, under four
triggers, and compares each case's verdict and failure list with the harness trigger:

  harness    the benchmark's own trigger: loop.call_later(delay, task.cancel)
  wait_for   an application timeout:      await asyncio.wait_for(run, delay)
  timeout    a scoped deadline:           async with asyncio.timeout(delay): await run
  taskgroup  a failing sibling task:      a TaskGroup sibling raises after delay, cancelling the run
             (how a request handler is torn down when, e.g., a client disconnects or a peer fails)

All four end in asyncio.CancelledError delivered inside the tool; they differ in what the caller sees
(CancelledError, TimeoutError or an ExceptionGroup) and in where the cancellation originates.

Run inside each framework's pinned environment, e.g.
  venvs/core/bin/python analysis/ailet/cancel_triggers.py openai-agents/tracing autogen/otel ...
Writes cancel_triggers_<env-or-first-surface>.json to the current directory; merge with --merge.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TRIGGERS = ("harness", "wait_for", "timeout", "taskgroup")
N_GEN = 18


class _Sibling(Exception):
    pass


def scenarios():
    from tracegap.generator import generate
    from tracegap.scenarios import SCENARIOS
    core = [s for s in SCENARIOS if s.cancel_after]
    gen = [s for s in generate(200, 1) if s.cancel_after][:N_GEN]
    return core + gen


def with_trigger(adapter, scn, trigger):
    """Return (adapter, scenario) such that the harness applies `trigger` instead of its own."""
    if trigger == "harness":
        return adapter, scn
    delay = scn.cancel_after
    scn = copy.deepcopy(scn)
    scn.cancel_after = None  # the wrapper below cancels instead
    orig = adapter.run

    async def run(i, rs, s, mode):
        if trigger == "wait_for":
            return await asyncio.wait_for(orig(i, rs, s, mode), delay)
        if trigger == "timeout":
            async with asyncio.timeout(delay):
                return await orig(i, rs, s, mode)
        if trigger == "taskgroup":
            async def sibling():
                await asyncio.sleep(delay)
                raise _Sibling("peer failed")
            async with asyncio.TaskGroup() as tg:
                tg.create_task(orig(i, rs, s, mode))
                tg.create_task(sibling())
        raise ValueError(trigger)

    adapter.run = run
    return adapter, scn


async def main(keys):
    from tracegap.adapters import ADAPTERS
    from tracegap.harness import run_case
    out = []
    for key in keys:
        for s in scenarios():
            for mode in ("invoke", "stream"):
                for trig in TRIGGERS:
                    a, scn = with_trigger(ADAPTERS[key](), s, trig)
                    r = await run_case(a, scn, mode)
                    cancelled = [le for le in r.trace.get("ledger", [])] if r.trace else []
                    out.append(dict(surface=key, scenario=s.id, mode=mode, trigger=trig,
                                    complete=r.complete, faithful=r.faithful, outcome=r.run_outcome,
                                    misreported_ok=r.misreported_ok,
                                    tools_cancelled=sum(le["status"] == "cancelled" for le in cancelled),
                                    failures=sorted(r.failures)))
        print(key, "done", flush=True)
    return out


def merge(paths):
    from tracegap.tiers import tier
    tiers = {s.id: tier(s) for s in scenarios()}
    rows = [r for p in paths for r in json.loads(Path(p).read_text())]
    for r in rows:
        r["tier"] = tiers[r["scenario"]]
    base = {(r["surface"], r["scenario"], r["mode"]): r for r in rows if r["trigger"] == "harness"}
    summary = {}
    for trig in TRIGGERS[1:]:
        R = [r for r in rows if r["trigger"] == trig]
        same_verdict = sum(r["complete"] == base[(r["surface"], r["scenario"], r["mode"])]["complete"] for r in R)
        same_fail = sum(r["failures"] == base[(r["surface"], r["scenario"], r["mode"])]["failures"] for r in R)
        diffs = sorted({(r["surface"], r["scenario"], r["mode"]) for r in R
                        if r["complete"] != base[(r["surface"], r["scenario"], r["mode"])]["complete"]})
        RS = [r for r in R if r["tier"] == "stable"]
        same_stable = sum(r["complete"] == base[(r["surface"], r["scenario"], r["mode"])]["complete"] for r in RS)
        summary[trig] = dict(cases=len(R), same_verdict=same_verdict, same_failures=same_fail,
                             stable_cases=len(RS), stable_same_verdict=same_stable,
                             tool_cancelled_in=sum(r["tools_cancelled"] > 0 for r in R),
                             verdict_differs=[list(d) for d in diffs])
    by_surface = {}
    for s in sorted({r["surface"] for r in rows}):
        R = [r for r in rows if r["surface"] == s]
        by_surface[s] = {t: dict(complete=sum(r["complete"] for r in R if r["trigger"] == t),
                                 cases=sum(r["trigger"] == t for r in R),
                                 cancelled_call_recorded_ok=sum(r["misreported_ok"] for r in R if r["trigger"] == t))
                         for t in TRIGGERS}
    res = dict(summary=summary, by_surface=by_surface, scenarios=sorted({r["scenario"] for r in rows}),
               stable_scenarios=sorted({r["scenario"] for r in rows if r["tier"] == "stable"}))
    Path("cancel_triggers.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "--merge":
        merge(sys.argv[2:])
    else:
        keys = sys.argv[1:]
        rows = asyncio.run(main(keys))
        Path(f"cancel_triggers_{keys[0].split('/')[0]}.json").write_text(json.dumps(rows, indent=1))
