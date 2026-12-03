"""Shared OpenTelemetry plumbing: one global provider with an in-memory
exporter, cleared per case. Only *ended* spans are exported, exactly as with
a real OTLP exporter."""

from __future__ import annotations

import os

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

_PROVIDER: TracerProvider | None = None
_EXPORTER: InMemorySpanExporter | None = None


def provider() -> tuple[TracerProvider, InMemorySpanExporter]:
    global _PROVIDER, _EXPORTER
    if _PROVIDER is None:
        _EXPORTER = InMemorySpanExporter()
        _PROVIDER = TracerProvider()
        # TRACEGAP_OTEL_PROCESSOR=batch uses the SDK's BatchSpanProcessor with its default schedule
        # (as most production deployments do); the default, simple, exports each span as it ends.
        if os.environ.get("TRACEGAP_OTEL_PROCESSOR", "simple") == "batch":
            _PROVIDER.add_span_processor(BatchSpanProcessor(_EXPORTER))
        else:
            _PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))
        trace.set_tracer_provider(_PROVIDER)
    return _PROVIDER, _EXPORTER  # type: ignore[return-value]


def flush() -> None:
    """Export any queued spans (a no-op for the simple processor)."""
    if _PROVIDER is not None:
        _PROVIDER.force_flush()


def status_of(span) -> str:
    from opentelemetry.trace import StatusCode

    return "error" if span.status.status_code == StatusCode.ERROR else "ok"
