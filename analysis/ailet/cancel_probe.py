"""Can a consumer tell a cancelled tool call from a completed one by anything other than span status?

Runs S17 (run cancelled 0.3 s into a 2 s tool call) and S01 (one successful call) on a surface and dumps
every finished span: status, attributes (keys and short values), events, duration, and the status of
the tool span's parent chain. Run inside the framework's pinned environment:

  .envs/semantic-kernel/bin/python analysis/ailet/cancel_probe.py semantic-kernel/otel
  .envs/google-adk/bin/python      analysis/ailet/cancel_probe.py google-adk/otel
  .envs/core/bin/python            analysis/ailet/cancel_probe.py autogen/otel
  .envs/core/bin/python            analysis/ailet/cancel_probe.py openai-agents/tracing

Writes cancel_probe_<surface>.json to the current directory.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tracegap import otel_util  # noqa: E402
from tracegap.adapters import ADAPTERS  # noqa: E402
from tracegap.harness import run_case  # noqa: E402
from tracegap.scenarios import SCENARIOS  # noqa: E402

key = sys.argv[1]
SC = {s.id: s for s in SCENARIOS}


def short(v, n=120):
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return s if len(s) <= n else s[:n] + "..."


OAI = []
if key.startswith("openai-agents"):
    from agents.tracing import TracingProcessor, add_trace_processor

    class Dump(TracingProcessor):
        def on_trace_start(self, t): pass
        def on_trace_end(self, t): pass
        def on_span_start(self, s): pass
        def shutdown(self): pass
        def force_flush(self): pass

        def on_span_end(self, s):
            OAI.append({"type": type(s.span_data).__name__, "export": short(s.span_data.export(), 300),
                        "error": s.error, "started": s.started_at, "ended": s.ended_at,
                        "span_id": s.span_id, "parent_id": s.parent_id})

    DUMP = Dump()


def dump_otel():
    spans = otel_util.provider()[1].get_finished_spans()
    by_id = {s.context.span_id: s for s in spans}
    out = []
    for s in spans:
        chain, p = [], s.parent
        while p is not None and p.span_id in by_id:
            ps = by_id[p.span_id]
            chain.append({"name": ps.name, "status": ps.status.status_code.name,
                          "description": ps.status.description})
            p = ps.parent
        out.append({"name": s.name, "status": s.status.status_code.name, "description": s.status.description,
                    "duration_ms": round((s.end_time - s.start_time) / 1e6, 1),
                    "attributes": {k: short(v) for k, v in (s.attributes or {}).items()},
                    "events": [{"name": e.name, "attributes": {k: short(v) for k, v in (e.attributes or {}).items()}}
                               for e in s.events],
                    "parent_chain": chain})
    return out


async def main():
    res = {}
    for sid in ("S01", "S17"):
        adapter = ADAPTERS[key]()
        OAI.clear()
        if key.startswith("openai-agents"):
            # the adapter replaces the trace processors at setup; add ours afterwards
            orig = adapter.setup_case

            async def setup_with_dump(scn, mode, _orig=orig):
                await _orig(scn, mode)
                add_trace_processor(DUMP)
            adapter.setup_case = setup_with_dump
        r = await run_case(adapter, SC[sid], "invoke")
        res[sid] = {"complete": r.complete, "failures": r.failures,
                    "spans": OAI[:] if key.startswith("openai-agents") else dump_otel()}
    Path(f"cancel_probe_{key.replace('/', '_')}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: {"complete": v["complete"], "n_spans": len(v["spans"])} for k, v in res.items()}))


asyncio.run(main())
