"""OpenAI Agents SDK: a response that reuses a tool call ID fails the run with ModelBehaviorError,
but no span records an error. An unknown tool name, by contrast, is recorded on the turn span."""
import asyncio

from agents import Agent, Runner, function_tool, set_trace_processors
from agents.testing.model import ModelStep, ScriptedModel, assistant_message, function_call
from agents.tracing import TracingProcessor


class Log(TracingProcessor):
    def __init__(self): self.spans = []
    def on_trace_start(self, t): pass
    def on_trace_end(self, t): pass
    def on_span_start(self, s): pass
    def on_span_end(self, s): self.spans.append((type(s.span_data).__name__, s.error))
    def shutdown(self): pass
    def force_flush(self): pass


@function_tool
def echo(text: str) -> str:
    """Echo the text."""
    return text


async def run(label, calls):
    log = Log(); set_trace_processors([log])
    model = ScriptedModel([ModelStep.respond(lambda _: calls), ModelStep.respond(lambda _: [assistant_message("done")])])
    try:
        await Runner.run(Agent(name="a", model=model, tools=[echo]), "go")
        print(label, "run ok")
    except Exception as e:
        print(label, "run raised", type(e).__name__, "-", e)
    print("   spans with an error:", [s for s in log.spans if s[1]] or "none")


async def main():
    await run("unknown tool:   ", [function_call("no_such_tool", {}, call_id="c1")])
    await run("reused call id: ", [function_call("echo", {"text": "a"}, call_id="dup"),
                                   function_call("echo", {"text": "b"}, call_id="dup")])

asyncio.run(main())
