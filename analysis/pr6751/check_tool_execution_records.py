"""TraceGap check for openai/openai-agents-python#6751 (issue #6735): tool execution records.

For every scenario, each tool writes its own log of what actually ran (the ground truth).
The check compares the run's tool execution records (get_tool_executions(result) in later revisions) with
the model's tool calls and that log:

  C1  every function call ID the model sent appears exactly once
  C2  the status agrees with what happened: a tool that ran and returned is "succeeded",
      a tool whose own code never ran is never "succeeded", rejected calls carry a reason,
      and a call waiting for approval is "awaiting_approval" until resumed
  C3  no arguments or secret values appear in the records

Scenarios run streamed and non-streamed. Needs only the SDK branch (no API key):
    PYTHONPATH=<checkout>/src python check_tool_execution_records.py
"""
from __future__ import annotations

import asyncio
from typing import Any

from agents import (
    Agent,
    ModelBehaviorError,
    RunState,
    Runner,
    ToolExecutionRecord,
    ToolGuardrailFunctionOutput,
    ToolInputGuardrailData,
    function_tool,
    tool_input_guardrail,
)
from agents.testing.model import ModelStep, ScriptedModel, assistant_message, function_call

try:  # later revisions expose records through a helper instead of a result attribute
    from agents import get_tool_executions as _get
except ImportError:  # pragma: no cover
    def _get(result):
        return result.tool_executions


def records(result):
    return _get(result)

SECRET = "secret-arg-7f3a"
RAN: list[tuple[str, str]] = []  # (tool, event) written by the tools themselves


def model(*turns: list[Any]) -> ScriptedModel:
    steps = [ModelStep.respond(lambda _, t=t: t) for t in turns]
    steps.append(ModelStep.respond(lambda _: [assistant_message("done")]))
    return ScriptedModel(steps)


@function_tool
def charge(amount: int, note: str = "") -> str:
    """Charge a card."""
    RAN.append(("charge", "returned"))
    return "charged"


@function_tool(failure_error_function=lambda ctx, err: "failed")
def send_email(to: str) -> str:
    """Send an email."""
    RAN.append(("send_email", "started"))
    raise RuntimeError("smtp down")


@function_tool(timeout=0.05, timeout_error_function=lambda ctx, err: "timed out")
async def slow_lookup(q: str) -> str:
    """Slow lookup."""
    RAN.append(("slow_lookup", "started"))
    await asyncio.sleep(5)
    RAN.append(("slow_lookup", "returned"))
    return "late"


@function_tool(needs_approval=True)
def refund(amount: int) -> str:
    """Refund (needs approval)."""
    RAN.append(("refund", "returned"))
    return "refunded"


@tool_input_guardrail
def block_secret(data: ToolInputGuardrailData) -> ToolGuardrailFunctionOutput:
    return ToolGuardrailFunctionOutput.reject_content("blocked")


@function_tool(tool_input_guardrails=[block_secret])
def wire(account: str) -> str:
    """Wire money (always blocked by a guardrail)."""
    RAN.append(("wire", "returned"))
    return "wired"


async def run(agent: Agent[Any], streamed: bool, inp: Any = "go"):
    if not streamed:
        return await Runner.run(agent, inp)
    r = Runner.run_streamed(agent, inp)
    async for _ in r.stream_events():
        pass
    return r


def check(name, records, expected, ran_expected, problems_out):
    """expected: list of (call_id, tool, status, reason). ran_expected: list of (tool, event)."""
    problems = []
    ids = [r.call_id for r in records]
    if len(ids) != len(set(ids)):
        problems.append(f"C1 duplicate call IDs {ids}")
    got = [(r.call_id, r.tool_name, r.status, r.rejection_reason) for r in records]
    if sorted(got) != sorted(expected):
        problems.append(f"records {got} != expected {expected}")
    if sorted(RAN) != sorted(ran_expected):
        problems.append(f"tool log {RAN} != expected {ran_expected}")
    for r in records:
        if r.status == "succeeded" and (r.tool_name, "returned") not in RAN:
            problems.append(f"C2 {r.call_id} succeeded but {r.tool_name} never returned")
        if r.status in ("rejected", "awaiting_approval") and any(t == r.tool_name for t, _ in RAN):
            problems.append(f"C2 {r.call_id} {r.status} but {r.tool_name} ran")
        if r.status == "rejected" and not r.rejection_reason:
            problems.append(f"C2 {r.call_id} rejected without a reason")
    if SECRET in repr(records):
        problems.append("C3 secret argument visible in records")
    problems_out.append((name, problems))


async def main():
    results: list[tuple[str, list[str]]] = []
    for streamed in (False, True):
        mode = "streamed" if streamed else "non-streamed"

        async def simple(name, turns, tools, expected, ran):
            RAN.clear()
            r = await run(Agent(name="a", model=model(*turns), tools=tools), streamed)
            check(f"{name} ({mode})", records(r), expected, ran, results)

        await simple("success", [[function_call("charge", {"amount": 5, "note": SECRET}, call_id="c1")]],
                     [charge], [("c1", "charge", "succeeded", None)], [("charge", "returned")])
        await simple("tool raises (handled)", [[function_call("send_email", {"to": SECRET}, call_id="c1")]],
                     [send_email], [("c1", "send_email", "failed", None)], [("send_email", "started")])
        await simple("invalid arguments", [[function_call("charge", {"amount": SECRET}, call_id="c1")]],
                     [charge], [("c1", "charge", "failed", None)], [])
        await simple("timeout (handled)", [[function_call("slow_lookup", {"q": "x"}, call_id="c1")]],
                     [slow_lookup], [("c1", "slow_lookup", "failed", None)], [("slow_lookup", "started")])
        await simple("input guardrail rejects", [[function_call("wire", {"account": SECRET}, call_id="c1")]],
                     [wire], [("c1", "wire", "rejected", "input_guardrail")], [])
        await simple("parallel calls to one tool",
                     [[function_call("charge", {"amount": i}, call_id=f"c{i}") for i in range(1, 4)]],
                     [charge], [(f"c{i}", "charge", "succeeded", None) for i in range(1, 4)],
                     [("charge", "returned")] * 3)
        await simple("mixed batch",
                     [[function_call("charge", {"amount": 1}, call_id="c1"),
                       function_call("send_email", {"to": "x"}, call_id="c2"),
                       function_call("wire", {"account": "x"}, call_id="c3")]],
                     [charge, send_email, wire],
                     [("c1", "charge", "succeeded", None), ("c2", "send_email", "failed", None),
                      ("c3", "wire", "rejected", "input_guardrail")],
                     [("charge", "returned"), ("send_email", "started")])

        # Unknown tool: the run fails. Streamed runs expose records on the result object after the
        # error; non-streamed runs expose them on RunErrorDetails if the SDK provides that.
        RAN.clear()
        agent = Agent(name="a", model=model([function_call("charge", {"amount": 1}, call_id="c1"),
                                             function_call("ghost", {}, call_id="c2")]), tools=[charge])
        recs = None
        raised = False
        if streamed:
            r = Runner.run_streamed(agent, "go")
            try:
                async for _ in r.stream_events():
                    pass
            except ModelBehaviorError:
                raised = True
            recs = records(r)
            where = "result after error"
        else:
            try:
                await Runner.run(agent, "go")
            except ModelBehaviorError as e:
                raised = True
                recs = getattr(e.run_data, "tool_executions", None) if e.run_data else None
            where = "RunErrorDetails"
        probs = [] if raised else ["run did not raise"]
        if recs is None:
            probs.append(f"no records available from {where}")
        else:
            got = {x.call_id: (x.status, x.rejection_reason) for x in recs}
            if got.get("c2") != ("rejected", "unknown_tool"):
                probs.append(f"ghost call record {got.get('c2')}")
            if got.get("c1") is not None and got["c1"][0] == "succeeded":
                probs.append("charge recorded succeeded although it did not run")
        if ("charge", "returned") in RAN:
            probs.append("charge ran although the batch aborted")
        results.append((f"unknown tool, records from {where} ({mode})", probs))

        # Approval: waiting, then approve or reject after a JSON round trip.
        for decision in ("approve", "reject"):
            RAN.clear()
            agent = Agent(name="a", model=model([function_call("charge", {"amount": 1}, call_id="c1"),
                                                 function_call("refund", {"amount": 2}, call_id="c2")]),
                          tools=[charge, refund])
            first = await run(agent, streamed)
            check(f"approval waiting ({mode})", records(first),
                  [("c1", "charge", "succeeded", None), ("c2", "refund", "awaiting_approval", None)],
                  [("charge", "returned")], results)
            state = await RunState.from_json(agent, first.to_state().to_json())
            interruption = state.get_interruptions()[0]
            (state.approve if decision == "approve" else state.reject)(interruption)
            RAN.clear()
            resumed = await run(agent, streamed, state)
            if decision == "approve":
                check(f"approval approved after restore ({mode})", records(resumed),
                      [("c2", "refund", "succeeded", None)], [("refund", "returned")], results)
            else:
                check(f"approval rejected after restore ({mode})", records(resumed),
                      [("c2", "refund", "rejected", "approval")], [], results)

        # Nested agent tool whose child needs approval (the case the original patch got wrong).
        for decision in ("approve", "reject"):
            RAN.clear()
            child = Agent(name="child", tools=[refund],
                          model=model([function_call("refund", {"amount": 3}, call_id="k1")]))
            async def extract(result: Any) -> str:
                RAN.append(("delegate", "returned"))  # the agent tool finished
                return str(result.final_output)

            delegate = child.as_tool(tool_name="delegate", tool_description="Ask the child",
                                     custom_output_extractor=extract,
                                     on_stream=(lambda e: asyncio.sleep(0)) if streamed else None)
            parent = Agent(name="parent", tools=[delegate],
                           model=model([function_call("delegate", {"input": "go"}, call_id="p1")]))
            first = await run(parent, streamed)
            check(f"nested child waiting ({mode})", records(first),
                  [("p1", "delegate", "awaiting_approval", None)], [], results)
            state = first.to_state()
            (state.approve if decision == "approve" else state.reject)(first.interruptions[0])
            resumed = await run(parent, streamed, state)
            ran = ([("refund", "returned")] if decision == "approve" else []) + [("delegate", "returned")]
            label = "approved" if decision == "approve" else "rejected"
            check(f"nested child {label} ({mode})", records(resumed),
                  [("p1", "delegate", "succeeded", None)], ran, results)

    # Cancelling a streamed run while a tool is running.
    RAN.clear()

    @function_tool
    async def long_task() -> str:
        """Long task."""
        RAN.append(("long_task", "started"))
        await asyncio.sleep(5)
        RAN.append(("long_task", "returned"))
        return "done"

    agent = Agent(name="a", model=model([function_call("long_task", {}, call_id="c1")]), tools=[long_task])
    r = Runner.run_streamed(agent, "go")

    async def consume():
        async for _ in r.stream_events():
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.3)
    r.cancel()
    try:
        await task
    except Exception:
        pass
    recs = records(r)
    got = [(x.call_id, x.status) for x in recs]
    probs = [] if got == [("c1", "cancelled")] else [f"records {got}, expected [('c1', 'cancelled')]"]
    if ("long_task", "returned") in RAN:
        probs.append("tool reported returned")
    results.append(("stream cancelled while tool runs (streamed)", probs))

    for name, problems in results:
        print(("PASS " if not problems else "FAIL ") + name + ("" if not problems else ": " + "; ".join(problems)))
    passed = sum(1 for _, p in results if not p)
    print(f"\n{passed}/{len(results)} passed")


asyncio.run(main())
