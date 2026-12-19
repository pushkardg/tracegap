"""TraceGap finding: tool execution records vs. external side effects (openai-agents-python).

Context: openai/openai-agents-python#6735 and PR #6751 (tool execution records).
#6751 reports what the runner observed for each function call. Its docstring says a
record cannot tell whether a tool changed external data. This script shows the concrete
cases behind that sentence, as input for the follow-up design in
proposals/openai-agents-crash-safe-tool-actions.md.

Each scenario uses a fake payment provider that keeps its own ledger (the ground truth)
and a scripted model, so no API key or network is needed.

  S1  timeout after the provider accepted the charge  -> record "failed", 1 charge
  S2  the model re-issues the same charge under a new call ID after that timeout
                                                      -> 2 charges, nothing links c1 and c2
  S3  handled exception after the provider accepted   -> record "failed", 1 charge
  S4  streamed run cancelled after the provider accepted -> record vs ledger

Run against a checkout of PR #6751:
    PYTHONPATH=<openai-agents-python>/src python findings/openai_agents_side_effect_gaps.py
"""

from __future__ import annotations

import asyncio
from typing import Any

from agents import Agent, Runner, function_tool
from agents.testing.model import ModelStep, ScriptedModel, assistant_message, function_call

try:
    from agents import get_tool_executions as records
except ImportError:  # pragma: no cover - earlier revisions of #6751
    def records(result):
        return result.tool_executions

PROVIDER: list[dict[str, Any]] = []  # the provider's own ledger: what actually happened


def provider_charge(amount: int, to: str) -> None:
    PROVIDER.append({"amount": amount, "to": to})


def model(*turns: list[Any]) -> ScriptedModel:
    steps = [ModelStep.respond(lambda _, t=t: t) for t in turns]
    steps.append(ModelStep.respond(lambda _: [assistant_message("done")]))
    return ScriptedModel(steps)


@function_tool(timeout=0.05, timeout_error_function=lambda ctx, err: "charge timed out")
async def charge_slow_ack(amount: int, to: str) -> str:
    """Charge; the provider accepts at once but the acknowledgement is slow."""
    provider_charge(amount, to)
    await asyncio.sleep(5)  # acknowledgement never arrives in time
    return "charged"


@function_tool(failure_error_function=lambda ctx, err: "charge failed")
def charge_bad_reply(amount: int, to: str) -> str:
    """Charge; the provider accepts but its reply cannot be parsed."""
    provider_charge(amount, to)
    raise ValueError("could not parse provider reply")


@function_tool
async def charge_then_wait(amount: int, to: str) -> str:
    """Charge, then wait for a confirmation webhook."""
    provider_charge(amount, to)
    await asyncio.sleep(5)
    return "charged"


def show(name: str, recs, extra: str = "") -> None:
    got = [(r.call_id, r.tool_name, r.status) for r in recs]
    print(f"{name}\n  records : {got}\n  provider: {len(PROVIDER)} charge(s) {PROVIDER}{extra}\n")


async def main() -> None:
    args = {"amount": 50, "to": "acct_123"}

    PROVIDER.clear()
    a = Agent(name="a", model=model([function_call("charge_slow_ack", args, call_id="c1")]),
              tools=[charge_slow_ack])
    show("S1 timeout after the provider accepted", records(await Runner.run(a, "pay")))

    PROVIDER.clear()
    a = Agent(name="a", model=model([function_call("charge_slow_ack", args, call_id="c1")],
                                    [function_call("charge_slow_ack", args, call_id="c2")]),
              tools=[charge_slow_ack])
    show("S2 model re-issues the charge under a new call ID", records(await Runner.run(a, "pay")),
         "\n  note    : c1 and c2 have identical arguments; nothing in the records links them")

    PROVIDER.clear()
    a = Agent(name="a", model=model([function_call("charge_bad_reply", args, call_id="c1")]),
              tools=[charge_bad_reply])
    show("S3 handled exception after the provider accepted", records(await Runner.run(a, "pay")))

    PROVIDER.clear()
    a = Agent(name="a", model=model([function_call("charge_then_wait", args, call_id="c1")]),
              tools=[charge_then_wait])
    r = Runner.run_streamed(a, "pay")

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
    show("S4 streamed run cancelled after the provider accepted", records(r))


if __name__ == "__main__":
    asyncio.run(main())
