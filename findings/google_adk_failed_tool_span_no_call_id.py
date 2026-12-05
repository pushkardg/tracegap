"""Google ADK: the execute_tool span of a tool that raises has gen_ai.tool.call.id='<not specified>'."""
import asyncio

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types


async def ok(x: int) -> int:
    """Returns x."""
    return x


async def boom(reason: str) -> str:
    """Always fails."""
    raise RuntimeError(reason)


class Scripted(BaseLlm):
    turns: list = []

    async def generate_content_async(self, llm_request, stream=False):
        calls = self.turns.pop(0) if self.turns else []
        parts = [types.Part(function_call=types.FunctionCall(id=cid, name=n, args=a)) for cid, n, a in calls] \
            or [types.Part(text="done")]
        yield LlmResponse(content=types.Content(role="model", parts=parts), turn_complete=True)


async def main():
    turns = [[("call-ok", "ok", {"x": 1})], [("call-boom", "boom", {"reason": "disk full"})], []]
    agent = LlmAgent(name="a", model=Scripted(model="scripted", turns=turns), tools=[ok, boom])
    runner = InMemoryRunner(agent=agent, app_name="app")
    s = await runner.session_service.create_session(app_name="app", user_id="u")
    msg = types.Content(role="user", parts=[types.Part(text="go")])
    try:
        async for _ in runner.run_async(user_id="u", session_id=s.id, new_message=msg):
            pass
    except Exception as e:
        print("run raised:", type(e).__name__, e)
    for sp in exporter.get_finished_spans():
        if sp.name.startswith("execute_tool"):
            print(f"{sp.name}: status={sp.status.status_code.name} gen_ai.tool.call.id={sp.attributes.get('gen_ai.tool.call.id')!r}")


asyncio.run(main())
