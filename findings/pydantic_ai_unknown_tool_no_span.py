"""Pydantic AI: an unknown tool name gets no execute_tool span; a bad-argument call does."""
import asyncio, os
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.capabilities.instrumentation import Instrumentation

def add(a: int, b: int) -> int:
    return a + b

async def run(call):
    exp = InMemorySpanExporter(); tp = TracerProvider(); tp.add_span_processor(SimpleSpanProcessor(exp))
    n = 0
    async def model(messages, info):
        nonlocal n; n += 1
        return ModelResponse(parts=[call] if n == 1 else [TextPart("done")])
    agent = Agent(FunctionModel(model), tools=[add], capabilities=[Instrumentation(InstrumentationSettings(tracer_provider=tp))])
    await agent.run("go")
    return [s.name for s in exp.get_finished_spans()]

async def main():
    print("bad args :", await run(ToolCallPart("add", {"a": "x"}, tool_call_id="c1")))
    print("unknown  :", await run(ToolCallPart("no_such_tool", {}, tool_call_id="c2")))

asyncio.run(main())
