"""OpenLLMetry's OpenAI Agents instrumentation leaves gen_ai.tool.call.id off execute_tool spans.

openai-agents 0.27.0 added TracingProcessor.on_function_tool_call_id(span, call_id)
(openai/openai-agents-python#6526) so processors can link a function span to the model's
tool call. OpenTelemetryTracingProcessor doesn't implement it, so two calls to the same tool
in one turn produce two identical "<tool>.tool" spans with no way to tell which call each was.

Needs: openai-agents>=0.27.0, opentelemetry-instrumentation-openai-agents, opentelemetry-sdk.
No API key or network: the model is scripted.
"""
import asyncio

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.instrumentation.openai_agents import OpenAIAgentsInstrumentor

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
OpenAIAgentsInstrumentor().instrument(tracer_provider=provider)

from agents import Agent, Runner, function_tool  # noqa: E402
from agents.testing.model import ModelStep, ScriptedModel, assistant_message, function_call  # noqa: E402


@function_tool
def lookup(q: str) -> str:
    """Look something up."""
    return q.upper()


async def main():
    model = ScriptedModel([
        ModelStep.respond(lambda _: [
            function_call("lookup", {"q": "a"}, call_id="call_A"),
            function_call("lookup", {"q": "b"}, call_id="call_B"),
        ]),
        ModelStep.respond(lambda _: [assistant_message("done")]),
    ])
    await Runner.run(Agent(name="a", model=model, tools=[lookup]), "go")
    for s in exporter.get_finished_spans():
        if s.attributes.get("gen_ai.operation.name") == "execute_tool":
            print(f"{s.name}: gen_ai.tool.call.id = {s.attributes.get('gen_ai.tool.call.id')}")


asyncio.run(main())
