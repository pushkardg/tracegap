# Findings: standalone reproductions

Each script depends only on the framework itself, not on TraceGap, so it can be run on its own. All three were confirmed on 3 October 2026 with the pinned versions in `../envs/` (`core.txt` for the OpenAI Agents SDK and AutoGen).

| Script | Framework | Behaviour |
|---|---|---|
| `openai_agents_cancelled_tool_reported_ok.py` | OpenAI Agents SDK 0.23.1 | A tool interrupted by run cancellation ends its function span with no error and no output, so it is indistinguishable from success. |
| `autogen_task_cancel_orphaned_tool.py` | AutoGen 0.7.5 | Cancelling the task running `AssistantAgent.run()` does not stop an in-flight tool. The tool finishes later and keeps its side effects. |
| `autogen_token_cancel_deadlock.py` | AutoGen 0.7.5 | Cancelling through `CancellationToken` during a tool call stops the tool, but `run()` never returns. |

## Root causes (from reading the source)

- **OpenAI Agents SDK.** `SpanImpl.__exit__` in `agents/tracing/spans.py` ignores `exc_type`. The function-tool executor in `agents/run_internal/tool_execution.py` attaches span errors in an `except Exception` block, which does not catch `asyncio.CancelledError` (a `BaseException`). The span therefore closes as if the call succeeded.
- **AutoGen token deadlock.** In `AssistantAgent._process_model_result`, the inner `_execute_tool_calls` coroutine awaits `asyncio.gather(...)` and then calls `stream_queue.put_nowait(None)`. If a tool is cancelled, `gather` raises `CancelledError`, the sentinel is never queued, and the consumer loop `while True: await stream.get()` waits forever. Wrapping the gather in `try/finally` so the sentinel is always queued is a likely fix.

## Found during development (v0.2; fixes in `../upstream-fixes/`)

| Framework | Behaviour | How to see it |
|---|---|---|
| Semantic Kernel 1.44.1 | A cancelled kernel function's `execute_tool` span has an unset (successful-looking) status | TraceGap S17, `semantic-kernel/otel`; regression test in the patch |
| Google ADK 2.11.0 | A cancelled tool's `execute_tool` span is unset, including siblings ADK cancels after one parallel call fails | TraceGap S07 and S17, `google-adk/otel` |
| AutoGen 0.7.5 | Once the orphaned-tool bug is fixed, the cancelled tool's span is unset (`trace_tool_span` handles only `Exception`) | regression test in the patch |
| smolagents 1.26.0 | A step's memory records no tool calls when any call in it fails; calls with duplicate ids are silently dropped | TraceGap S05–S07 and S11, `smolagents/memory` |

The common cause of the cancellation spans: OpenTelemetry's `use_span` records only `Exception`, and `asyncio.CancelledError` is a `BaseException`.

## Before filing upstream

Quick searches on 3–4 October 2026 found no existing report of these defects. One related decision exists: openai-agents-python #4073/#4191 deliberately keep `CancelledError` from marking the *agent* span. The OpenAI issue and PR texts address that directly. Search each project's issue tracker for "cancel" and "span" (or "CancellationToken") before filing, and link any existing issue instead of opening a duplicate. When filing, include the script, the version, and a link to the TraceGap scenario that found it (S17).

## Found on current releases (5 December 2026)

Each script runs on its own against the release named. TraceGap's Stable suite was rerun on the latest release of each framework the same day.

| Script | Framework | Behaviour |
|---|---|---|
| `google_adk_failed_tool_span_no_call_id.py` | Google ADK 2.16.0 | The `execute_tool` span of a tool that raises has `gen_ai.tool.call.id = '<not specified>'`; a successful call carries the real id. `trace_tool_call` takes the id only from the response event, which is absent on error. |
| `openai_agents_reused_call_id_no_span_error.py` | OpenAI Agents SDK 0.26.2 | A response that reuses a call id fails the run with `ModelBehaviorError`, but no span records an error. An unknown tool name is recorded on the turn span. |
| `langgraph_unknown_tool_no_callbacks.py` | LangGraph 1.2.25 | `ToolNode` answers a call to an unknown tool with an error `ToolMessage` but fires no tool callback; a bad-argument call fires `on_tool_start` and `on_tool_error`. |
| `pydantic_ai_unknown_tool_no_span.py` | Pydantic AI 2.54.0 and 2.79.0 | An unknown tool name produces no `execute_tool` span; a bad-argument call does. |
| `otel_cancelled_span_status.py` | OpenTelemetry Python 1.46 | A span closed by `asyncio.CancelledError` ends with status UNSET and no event (by design: `use_span` handles only `Exception`). |
| `deepeval_tool_correctness_needs_key.py` | DeepEval 4.3.7 | `ToolCorrectnessMetric()` fails without an OpenAI key, although its tool-call score is deterministic. |
| `semantic_kernel_cancelled_function_span.py` | Semantic Kernel 1.47.0 | A kernel function cancelled mid-call leaves an `execute_tool` span with status UNSET and no event, the same as a call that succeeded. |
| `smolagents_memory_drops_tool_calls.py` | smolagents 1.26.0 | A step's `tool_calls` is `None` in memory when any call in the step fails, names an unknown tool or misses an argument; two calls that share an id in one response leave only one call, run and recorded, with no error. |
| `google_adk_resume_replays_started_tool.py` | Google ADK 2.16.0 and `main` (70ea649) | Resuming an invocation whose process died inside a tool replays the tool, so its side effect happens twice. ADK can't tell a call that never started from one that started but wasn't recorded (documented as at-least-once). |
| `microsoft_agent_framework_rejected_calls.py` | Microsoft Agent Framework 1.26.0 | A call to an unknown tool reaches no function middleware and gets no `execute_tool` span; a call with invalid arguments reaches middleware but gets no span. |
| `openllmetry_openai_agents_no_tool_call_id.py` | OpenLLMetry `opentelemetry-instrumentation-openai-agents` 0.64.0 with OpenAI Agents SDK 0.27.0 | `execute_tool` spans never carry `gen_ai.tool.call.id`: the processor doesn't implement `TracingProcessor.on_function_tool_call_id`, added in SDK 0.27.0, so two calls to the same tool give two identical spans. |
