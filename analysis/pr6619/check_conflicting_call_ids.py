"""Check for openai/openai-agents-python#6619 (issue #6617): a response that reuses a tool call ID
for a different call should end the run with ModelBehaviorError and mark the turn span
"Invalid tool call", without leaking call IDs or arguments into span error data.

Run against a checkout:  PYTHONPATH=<checkout>/src python check_conflicting_call_ids.py
Each scenario runs non-streamed and streamed. Prints PASS/FAIL per case and a summary.
"""
import asyncio
import json

from agents import Agent, Runner, function_tool, set_trace_processors, set_tracing_disabled
from agents.exceptions import ModelBehaviorError
from agents.testing.model import ModelStep, ScriptedModel, assistant_message, function_call
from agents.tracing import TracingProcessor


class Log(TracingProcessor):
    def __init__(self):
        self.spans = []

    def on_trace_start(self, t): pass
    def on_trace_end(self, t): pass
    def on_span_start(self, s): pass

    def on_span_end(self, s):
        self.spans.append((type(s.span_data).__name__, s.error))

    def shutdown(self): pass
    def force_flush(self): pass


class Broken(TracingProcessor):
    """A processor that raises on every callback, to check tracing can't mask the run error."""

    def _boom(self, *a):
        raise RuntimeError("processor failure")

    on_trace_start = on_trace_end = on_span_start = on_span_end = _boom

    def shutdown(self): pass
    def force_flush(self): pass


CALLS = []


@function_tool
def echo(text: str) -> str:
    """Echo the text."""
    CALLS.append(text)
    return text


def steps(*turns):
    return ScriptedModel([ModelStep.respond(lambda _, t=t: t) for t in turns])


DONE = [assistant_message("done")]
SECRET = "secret-arg-123"

SCENARIOS = {
    # name: (model turns, expected exception, expected turn-span error message, expected echo calls)
    "conflict in one response": (
        [[function_call("echo", {"text": "a"}, call_id="dup"),
          function_call("echo", {"text": SECRET}, call_id="dup")], DONE],
        ModelBehaviorError, "Invalid tool call", 0),
    "identical calls, same id": (
        [[function_call("echo", {"text": "a"}, call_id="dup"),
          function_call("echo", {"text": "a"}, call_id="dup")], DONE],
        None, None, 1),
    "conflict across turns": (
        [[function_call("echo", {"text": "a"}, call_id="dup")],
         [function_call("echo", {"text": SECRET}, call_id="dup")], DONE],
        ModelBehaviorError, "Invalid tool call", 1),
    "unknown tool keeps its error": (
        [[function_call("no_such_tool", {}, call_id="c1")], DONE],
        ModelBehaviorError, "Tool not found", 0),
    "normal call": (
        [[function_call("echo", {"text": "a"}, call_id="c1")], DONE],
        None, None, 1),
}


async def run_once(turns, streamed, processors, disabled=False):
    CALLS.clear()
    set_tracing_disabled(disabled)
    set_trace_processors(processors)
    agent = Agent(name="a", model=steps(*turns), tools=[echo])
    try:
        if streamed:
            r = Runner.run_streamed(agent, "go")
            async for _ in r.stream_events():
                pass
        else:
            await Runner.run(agent, "go")
        return None
    except Exception as e:  # noqa: BLE001
        return e


async def main():
    results = []
    for name, (turns, exc, msg, n_calls) in SCENARIOS.items():
        for streamed in (False, True):
            log = Log()
            err = await run_once(turns, streamed, [log])
            turn_errors = [e for t, e in log.spans if t == "TurnSpanData" and e]
            other_errors = [(t, e) for t, e in log.spans if t != "TurnSpanData" and e]
            dumped = json.dumps([e for _, e in log.spans if e], default=str)
            problems = []
            if exc is None and err is not None:
                problems.append(f"unexpected {type(err).__name__}: {err}")
            if exc is not None and not isinstance(err, exc):
                problems.append(f"expected {exc.__name__}, got {err!r}")
            if msg is None and turn_errors:
                problems.append(f"unexpected turn error {turn_errors}")
            if msg is not None and [e["message"] for e in turn_errors] != [msg]:
                problems.append(f"turn errors {turn_errors}, expected one '{msg}'")
            if msg == "Invalid tool call" and turn_errors and turn_errors[0].get("data"):
                problems.append(f"error data not empty: {turn_errors[0]['data']}")
            if "dup" in dumped or SECRET in dumped:
                problems.append("call ID or argument leaked into span errors")
            if exc is not None and other_errors:
                problems.append(f"errors on other spans: {other_errors}")
            if len(CALLS) != n_calls:
                problems.append(f"echo ran {len(CALLS)}x, expected {n_calls}")
            mode = "streamed" if streamed else "non-streamed"
            results.append((f"{name} ({mode})", problems))

    # Tracing must not replace the run's own error.
    conflict = SCENARIOS["conflict in one response"][0]
    for streamed in (False, True):
        mode = "streamed" if streamed else "non-streamed"
        err = await run_once(conflict, streamed, [], disabled=True)
        results.append((f"tracing disabled ({mode})",
                        [] if isinstance(err, ModelBehaviorError) else [f"got {err!r}"]))
        err = await run_once(conflict, streamed, [Broken()])
        results.append((f"failing processor ({mode})",
                        [] if isinstance(err, ModelBehaviorError) else [f"got {err!r}"]))
    set_tracing_disabled(False)

    for name, problems in results:
        print(("PASS " if not problems else "FAIL ") + name + ("" if not problems else ": " + "; ".join(problems)))
    passed = sum(1 for _, p in results if not p)
    print(f"\n{passed}/{len(results)} passed")


asyncio.run(main())
