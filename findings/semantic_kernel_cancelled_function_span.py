"""Semantic Kernel: a kernel function cancelled mid-call leaves an UNSET execute_tool span."""
import asyncio

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)

from semantic_kernel import Kernel
from semantic_kernel.functions import kernel_function


class Tools:
    @kernel_function
    async def slow(self) -> str:
        await asyncio.sleep(5)
        return "done"

    @kernel_function
    async def fast(self) -> str:
        return "done"


async def run(kernel: Kernel, name: str, cancel_after: float | None) -> None:
    task = asyncio.create_task(kernel.invoke(plugin_name="tools", function_name=name))
    if cancel_after is not None:
        await asyncio.sleep(cancel_after)
        task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def main() -> None:
    kernel = Kernel()
    kernel.add_plugin(Tools(), "tools")
    await run(kernel, "fast", None)
    await run(kernel, "slow", 0.2)
    for span in exporter.get_finished_spans():
        if span.name.startswith("execute_tool"):
            print(f"{span.name}: status={span.status.status_code.name} events={[e.name for e in span.events]}")


asyncio.run(main())
