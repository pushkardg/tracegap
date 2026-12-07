"""Microsoft Agent Framework: a call to an unknown tool reaches no function middleware and gets
no execute_tool span; a call with bad arguments to a real tool reaches both."""
import asyncio
from collections.abc import MutableSequence
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)

from agent_framework import (
    Agent,
    BaseChatClient,
    ChatMiddlewareLayer,
    ChatResponse,
    Content,
    FunctionInvocationLayer,
    Message,
    function_middleware,
    tool,
)
from agent_framework.observability import ChatTelemetryLayer, enable_instrumentation

enable_instrumentation()


class Scripted(FunctionInvocationLayer, ChatMiddlewareLayer, ChatTelemetryLayer, BaseChatClient):
    def __init__(self, first_call: Content):
        super().__init__(middleware=[])
        self.turns = [first_call]

    def _inner_get_response(self, *, messages: MutableSequence[Message], stream: bool, options: dict[str, Any], **kwargs: Any):
        async def get() -> ChatResponse:
            if self.turns:
                return ChatResponse(messages=Message(role="assistant", contents=[self.turns.pop(0)]))
            return ChatResponse(messages=Message(role="assistant", contents=["done"]))
        return get()


@tool
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


seen: list[str] = []


@function_middleware
async def audit(context, call_next):
    seen.append(context.function.name)
    await call_next()


async def run(label: str, call: Content) -> None:
    seen.clear()
    exporter.clear()
    agent = Agent(client=Scripted(call), tools=[add], middleware=[audit])
    await agent.run("go")
    spans = [s.name for s in exporter.get_finished_spans() if s.name.startswith("execute_tool")]
    print(f"{label}: middleware saw {seen}; tool spans {spans}")


async def main() -> None:
    await run("valid   ", Content.from_function_call(call_id="c0", name="add", arguments='{"a": 1, "b": 2}'))
    await run("bad args", Content.from_function_call(call_id="c1", name="add", arguments='{"a": "x"}'))
    await run("unknown ", Content.from_function_call(call_id="c2", name="no_such_tool", arguments="{}"))


asyncio.run(main())
