"""A span ended by asyncio cancellation keeps status UNSET and records no event."""
import asyncio
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exp = InMemorySpanExporter()
tp = TracerProvider(); tp.add_span_processor(SimpleSpanProcessor(exp))
tracer = tp.get_tracer("demo")

async def tool():
    with tracer.start_as_current_span("execute_tool slow"):
        await asyncio.sleep(2)

async def main():
    t = asyncio.create_task(tool())
    await asyncio.sleep(0.1); t.cancel()
    try: await t
    except asyncio.CancelledError: pass
    s = exp.get_finished_spans()[0]
    print(s.name, "status:", s.status.status_code.name, "events:", [e.name for e in s.events])

asyncio.run(main())
