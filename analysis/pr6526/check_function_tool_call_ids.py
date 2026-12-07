"""Check openai/openai-agents-python#6526 (`TracingProcessor.on_function_tool_call_id`).

For each scenario, a processor records the call ID delivered for each function span, and each
tool records, from inside its own body, the ID of the call it is running (`ToolContext.tool_call_id`)
together with the span it is running in (`get_current_span()`). That tool-side log is the ground
truth: for every call that actually ran, the processor must have attached that call's ID to that
same span. Calls that never ran (guardrail, approval rejection, unknown tool) must not be reported
as having run.

Scripted models only; no API key or network. IDs and arguments are synthetic.
Run:  python check_function_tool_call_ids.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from dataclasses import dataclass, field
from typing import Any

from agents import (
    Agent,
    RunConfig,
    Runner,
    ToolGuardrailFunctionOutput,
    function_tool,
    set_trace_processors,
    tool_input_guardrail,
)
from agents.testing import ScriptedModel
from agents.testing.model import assistant_message, function_call
from agents.tool_context import ToolContext
from agents.tracing import get_current_span
from agents.tracing.processor_interface import TracingProcessor
from agents.tracing.span_data import FunctionSpanData

# ---------------------------------------------------------------- recording


@dataclass
class SpanRecord:
    span_id: str
    name: str
    call_ids: list[str] = field(default_factory=list)
    error: bool = False
    ended: bool = False


class IdProcessor(TracingProcessor):
    def __init__(self) -> None:
        self.spans: dict[str, SpanRecord] = {}
        self.callbacks = 0

    def on_trace_start(self, trace: Any) -> None:
        pass

    def on_trace_end(self, trace: Any) -> None:
        pass

    def on_span_start(self, span: Any) -> None:
        if isinstance(span.span_data, FunctionSpanData):
            self.spans[span.span_id] = SpanRecord(span.span_id, span.span_data.name)

    def on_function_tool_call_id(self, span: Any, call_id: str) -> None:
        self.callbacks += 1
        rec = self.spans.setdefault(span.span_id, SpanRecord(span.span_id, span.span_data.name))
        rec.call_ids.append(call_id)

    def on_span_end(self, span: Any) -> None:
        if span.span_id in self.spans:
            self.spans[span.span_id].ended = True
            self.spans[span.span_id].error = span.error is not None

    def shutdown(self) -> None:
        pass

    def force_flush(self) -> None:
        pass


ran: list[tuple[str, str]] = []  # (call_id seen by the tool, span_id it ran in)


def _note(ctx: ToolContext[Any]) -> None:
    span = get_current_span()
    ran.append((ctx.tool_call_id, span.span_id if span is not None else "<none>"))


@function_tool
async def lookup(ctx: ToolContext[Any], key: str) -> str:
    """Looks up a key."""
    _note(ctx)
    await asyncio.sleep(0.01 if key != "slow" else 0.2)
    if key == "bad":
        raise RuntimeError("lookup failed")
    return f"value-{key}"


@function_tool
async def slow(ctx: ToolContext[Any]) -> str:
    """Takes a while."""
    _note(ctx)
    await asyncio.sleep(5)
    return "late"


@function_tool(timeout=0.05)
async def times_out(ctx: ToolContext[Any]) -> str:
    """Never finishes in time."""
    _note(ctx)
    await asyncio.sleep(5)
    return "late"


@function_tool(needs_approval=True)
async def send(ctx: ToolContext[Any], text: str) -> str:
    """Needs approval."""
    _note(ctx)
    return "sent"


@tool_input_guardrail
def block_all(data: Any) -> ToolGuardrailFunctionOutput:
    return ToolGuardrailFunctionOutput.reject_content("blocked")


@function_tool(tool_input_guardrails=[block_all])
async def guarded(ctx: ToolContext[Any], text: str) -> str:
    """Always blocked by its input guardrail."""
    _note(ctx)
    return "ran"


# ---------------------------------------------------------------- checking


@dataclass
class Result:
    name: str
    ok: bool
    detail: str


def _check(name: str, proc: IdProcessor, expect_ran: set[str], expect_spans_without_run: set[str]) -> Result:
    problems: list[str] = []
    by_span = {s.span_id: s for s in proc.spans.values()}
    ran_ids = {cid for cid, _ in ran}
    if ran_ids != expect_ran:
        problems.append(f"tools ran {sorted(ran_ids)}, expected {sorted(expect_ran)}")
    for cid, span_id in ran:
        rec = by_span.get(span_id)
        if rec is None:
            problems.append(f"{cid}: ran in a span the processor never saw")
        elif rec.call_ids != [cid]:
            problems.append(f"{cid}: its span got IDs {rec.call_ids}")
    ran_spans = {span_id for _, span_id in ran}
    others = [s for s in by_span.values() if s.span_id not in ran_spans]
    other_ids = sorted(cid for s in others for cid in s.call_ids)
    if sorted(expect_spans_without_run) != other_ids:
        problems.append(f"spans whose tool didn't run carry IDs {other_ids}, expected {sorted(expect_spans_without_run)}")
    for s in by_span.values():
        if len(s.call_ids) > 1:
            problems.append(f"a span got {len(s.call_ids)} IDs")
    summary = (
        f"function spans={len(by_span)}, callbacks={proc.callbacks}, tools ran={len(ran)}, "
        f"spans whose tool didn't run={len(others)}"
    )
    return Result(name, not problems, summary + ("" if not problems else " | " + "; ".join(problems)))


def _model(*turns: list[Any]) -> ScriptedModel:
    model = ScriptedModel()
    model.extend([*turns, [assistant_message("done")]])
    return model


def _fc(name: str, call_id: str, **args: Any) -> Any:
    return function_call(name, args, call_id=call_id)


async def _run(agent: Agent, streamed: bool, **kw: Any) -> Any:
    if not streamed:
        return await Runner.run(agent, "go", **kw)
    result = Runner.run_streamed(agent, "go", **kw)
    async for _ in result.stream_events():
        pass
    return result


async def scenario(name: str, streamed: bool, turns: list[list[Any]], tools: list[Any],
                   expect_ran: set[str], expect_unran: set[str] = frozenset(), **kw: Any) -> Result:
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    agent = Agent(name="a", model=_model(*turns), tools=tools)
    try:
        await _run(agent, streamed, **kw)
    except Exception:
        pass
    return _check(name + (" (streamed)" if streamed else ""), proc, expect_ran, set(expect_unran))


async def approval(streamed: bool, approve: bool) -> Result:
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    agent = Agent(name="a", model=_model([_fc("send", "call_s", text="hi")]), tools=[send])
    first = await _run(agent, streamed)
    state = first.to_state()
    (state.approve if approve else state.reject)(first.interruptions[0])
    second = Runner.run_streamed(agent, state) if streamed else None
    if streamed:
        async for _ in second.stream_events():
            pass
    else:
        await Runner.run(agent, state)
    label = f"approval then {'approve' if approve else 'reject'}"
    expect_ran = {"call_s"} if approve else set()
    expect_unran = {"call_s"} if approve else {"call_s"}
    if not approve:
        # The span created when the approval was requested; a rejection may add another.
        n = sum(1 for s in proc.spans.values() if s.call_ids == ["call_s"])
        expect_unran = {"call_s"} if n == 1 else {"call_s"}
        res = _check(label + (" (streamed)" if streamed else ""), proc, expect_ran,
                     {cid for s in proc.spans.values() for cid in s.call_ids})
        return res
    return _check(label + (" (streamed)" if streamed else ""), proc, expect_ran, expect_unran)


async def cancelled(streamed: bool) -> Result:
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    agent = Agent(name="a", model=_model([_fc("slow", "call_c")]), tools=[slow])
    if streamed:
        result = Runner.run_streamed(agent, "go")

        async def consume() -> None:
            async for _ in result.stream_events():
                pass

        task = asyncio.create_task(consume())
        while not ran:
            await asyncio.sleep(0.01)
        result.cancel()
        await asyncio.gather(task, return_exceptions=True)
    else:
        task = asyncio.create_task(Runner.run(agent, "go"))
        while not ran:
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0.05)
    return _check("cancelled mid-tool" + (" (streamed)" if streamed else ""), proc, {"call_c"}, set())


async def concurrent_runs() -> Result:
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    a1 = Agent(name="a1", model=_model([_fc("lookup", "call_r1", key="x")]), tools=[lookup])
    a2 = Agent(name="a2", model=_model([_fc("lookup", "call_r2", key="x")]), tools=[lookup])
    await asyncio.gather(Runner.run(a1, "go"), Runner.run(a2, "go"))
    return _check("two runs at once, same tool and arguments", proc, {"call_r1", "call_r2"}, set())


async def tracing_disabled() -> Result:
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    agent = Agent(name="a", model=_model([_fc("lookup", "call_d", key="x")]), tools=[lookup])
    await Runner.run(agent, "go", run_config=RunConfig(tracing_disabled=True))
    ok = proc.callbacks == 0 and not proc.spans
    return Result("tracing disabled", ok, f"callbacks={proc.callbacks}, spans={len(proc.spans)}")


async def mcp_tool(streamed: bool) -> Result:
    from agents.mcp import MCPServerStdio

    server_code = textwrap.dedent('''
        try:
            from mcp.server.mcpserver import MCPServer as FastMCP
        except ImportError:
            from mcp.server.fastmcp import FastMCP
        app = FastMCP("t")
        @app.tool()
        def echo(text: str) -> str:
            return text
        app.run()
    ''')
    ran.clear()
    proc = IdProcessor()
    set_trace_processors([proc])
    async with MCPServerStdio(params={"command": sys.executable, "args": ["-c", server_code]},
                              cache_tools_list=True) as server:
        agent = Agent(name="a", model=_model([_fc("echo", "call_m1", text="a"), _fc("echo", "call_m2", text="b")]),
                      mcp_servers=[server])
        await _run(agent, streamed)
    # MCP tools run in another process, so check the spans directly.
    ids = sorted(cid for s in proc.spans.values() for cid in s.call_ids)
    ok = ids == ["call_m1", "call_m2"] and all(len(s.call_ids) == 1 for s in proc.spans.values())
    return Result("MCP tool, two calls" + (" (streamed)" if streamed else ""), ok,
                  f"function spans={len(proc.spans)}, callbacks={proc.callbacks}, one ID per span={ok}")


async def main() -> int:
    results: list[Result] = []
    for streamed in (False, True):
        results.append(await scenario(
            "two parallel calls to the same tool", streamed,
            [[_fc("lookup", "call_a", key="slow"), _fc("lookup", "call_b", key="x")]], [lookup],
            {"call_a", "call_b"}))
        results.append(await scenario(
            "parallel calls, one fails", streamed,
            [[_fc("lookup", "call_a", key="x"), _fc("lookup", "call_b", key="bad")]], [lookup],
            {"call_a", "call_b"}))
        results.append(await scenario(
            "same arguments twice", streamed,
            [[_fc("lookup", "call_a", key="x"), _fc("lookup", "call_b", key="x")]], [lookup],
            {"call_a", "call_b"}))
        results.append(await scenario(
            "unknown tool (returned to model)", streamed,
            [[_fc("no_such_tool", "call_u")]], [lookup], set(),
            run_config=RunConfig(tool_not_found_behavior="return_error_to_model")))
        results.append(await scenario(
            "input guardrail blocks the call", streamed,
            [[_fc("guarded", "call_g", text="x")]], [guarded], set(), {"call_g"}))
        results.append(await scenario(
            "tool timeout", streamed, [[_fc("times_out", "call_t")]], [times_out], {"call_t"}))
        results.append(await scenario(
            "invalid arguments", streamed,
            [[_fc("lookup", "call_i", wrong="x")]], [lookup], set(), {"call_i"}))
        results.append(await approval(streamed, approve=True))
        results.append(await approval(streamed, approve=False))
        results.append(await cancelled(streamed))
        results.append(await mcp_tool(streamed))
    results.append(await concurrent_runs())
    results.append(await tracing_disabled())

    width = max(len(r.name) for r in results)
    for r in results:
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<{width}}  {r.detail}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
