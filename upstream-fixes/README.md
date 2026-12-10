# Upstream fixes

Patches for defects TraceGap found. The first five are described just below; six more were added on 5 December 2026 (see the end of this file). Each was checked in two ways:

1. **The project's own tests.** The new regression test fails on current `main` and passes with the fix, and the surrounding suite shows no new failures.
2. **TraceGap.** The affected scenarios fail with the released version and pass with the patched version.

All five were prepared on 3–4 October 2026 against each project's `main`.

| Patch | Project (base) | Fixes | TraceGap scenarios fixed |
|---|---|---|---|
| `openai-agents-cancelled-tool-span.patch` | openai-agents-python `81f0ccf` (0.23.1) | A cancelled function tool closes its span with no error | S17 |
| `autogen-assistant-agent-tool-cancellation.patch` | autogen `027ecf0` (0.7.5) | (a) `run()` hangs after a `CancellationToken` cancel during a tool; (b) an in-flight tool keeps running after the run task is cancelled; (c) `trace_tool_span` leaves a cancelled tool span unset (successful-looking) | S17 (OTel); the orphaned tool no longer runs |
| `semantic-kernel-cancelled-function-span.patch` | semantic-kernel `36dae39` (rebased 5 Dec 2026; first written for `9974625`, 1.44.1) | `KernelFunction.invoke` / `invoke_stream` leave a cancelled function's span unset | S17 |
| `google-adk-cancelled-tool-span.patch` | adk-python `51dbf89` (2.11.0) | `record_tool_execution` leaves a cancelled tool's span unset, including siblings cancelled when one parallel call fails | S07, S17 |
| `smolagents-memory-failed-step-tool-calls.patch` | smolagents `c30b115` (1.27.0.dev0) | A step whose tool calls include one failure records no tool calls in memory, so successful calls vanish too | S05, S06, S07 |

Four of the five leave a cancelled tool's span without an error. In Semantic Kernel and Google ADK (and AutoGen once its hang is fixed) the cause is the same: OpenTelemetry's `use_span` deliberately records only `Exception`, and `asyncio.CancelledError` is a `BaseException`, so a span closed by cancellation keeps an unset status, the same status instrumentation uses for success. Frameworks that catch only `Exception` around their tool spans inherit this. The OpenAI Agents SDK reaches the same outcome through its own span manager, which ignores the exception type. `analysis/ailet/cancel_probe.py` shows that no exception event or parent span marks the cancellation; only a missing or placeholder result differs from a successful call. The fix in each case is to handle `CancelledError` explicitly and mark the span as an error.

## Test results

| Project | Suite run | With the patch | Same as on `main`? |
|---|---|---|---|
| openai-agents-python | full suite (realtime, voice and extensions excluded) | 8,286 passed. 14 failed and 38 errors, all from optional provider extras and docs tooling not installed. | Yes; the only change is the 2 new tests going from fail to pass. |
| autogen | autogen-agentchat suite | 376 passed, 2 failed (`test_declarative_groupchats_with_config`) | Yes, the 2 failures pre-exist |
| autogen | autogen-core suite | 221 passed, 6 failed (protobuf version conflict in the test environment) | Yes, the same 6 fail on `main` |
| semantic-kernel | `tests/unit/functions`, `kernel`, `telemetry` | 187, 102 and 5 passed | Yes; 2 new tests added |
| adk-python | `tests/unittests/telemetry` | 877 passed, 7 xfailed | Yes; 1 new test added |
| smolagents | `test_agents.py`, `test_memory.py`, `test_monitoring.py` | 117 passed, 1 failed (`test_transformers_toolcalling_agent`, which needs a local model) | Yes |

Linting: ruff (OpenAI, AutoGen, Semantic Kernel, smolagents) and pyink with isort (ADK) are clean on the changed lines. Formatting issues that already exist elsewhere in those files were left alone. Not run: each project's full CI wrapper, and type checkers (pyright, mypy). Run those before ticking the checkboxes.

## Added 5 December 2026

Each patch below was written against the project's `main` on 5 December 2026. Its new test fails without the fix and passes with it, and the surrounding suite shows the same results with and without the patch apart from the new tests.

| Patch | Project (base) | Fixes | Check |
|---|---|---|---|
| `google-adk-failed-tool-span-call-id.patch` | adk-python `b454d28` (2.16.0) | The `execute_tool` span of a tool that raises gets `gen_ai.tool.call.id = "<not specified>"`. The id now comes from `tool_context.function_call_id` when there is no response event. | `tests/unittests/telemetry` and `tests/unittests/flows`: all pass. `findings/google_adk_failed_tool_span_no_call_id.py` prints the real id. |
| `openai-agents-reused-call-id-span-error.patch` | openai-agents-python `f5b9a6e` (0.26.2) | A response that reuses a tool call ID fails the run, but no span records an error. The turn span now gets `SpanError("Invalid tool call")`, unless a more specific error (such as "Tool not found") is already there. | Full suite: 10,317 passed with the patch, 10,316 without; the same 65 failures and 135 errors (optional extras not installed) either way. |
| `langgraph-unknown-tool-callbacks.patch` | langgraph `1947e3b` (prebuilt) | `ToolNode` fires no tool callbacks for a call to an unknown tool. It now fires `on_tool_start` and `on_tool_error` (with `tool_call_id`), sync and async. | `libs/prebuilt/tests`: 248 passed with the patch, 246 without; the same 19 failures either way (installed langchain-core differs from the lockfile). |
| `semantic-kernel-rejected-function-call-span.patch` | semantic-kernel `36dae39` (1.47.0) | Calls to an unknown function, or with missing or malformed arguments, leave no span. They now get an error `execute_tool` span with `error.type` `function_not_found` or `invalid_arguments`. Applies together with the cancellation patch above. | `tests/unit/kernel`, `functions`, `telemetry`: 352 passed. `agents`, `processes`, `connectors/ai`: identical with and without (17 failed, 77 errors from optional connectors). TraceGap S08 and S10 now pass on `semantic-kernel/otel`. |
| `deepeval-tool-correctness-without-model.patch` | deepeval `65ccce3` (4.3.7) | `ToolCorrectnessMetric()` needs an OpenAI key although, without `available_tools`, its score is computed in code. It now skips model setup in that case, as `ConversationToolCorrectnessMetric` already does. | Tool-correctness, eval-mode and system-one tests: 263 passed. The new test passes with no key set. |
| `opentelemetry-python-use-span-cancellation-docs.patch` | opentelemetry-python `8a41740` | Documentation only: notes in `use_span` that `BaseException`s such as `asyncio.CancelledError` are not recorded, so a cancelled span ends `UNSET`. Related to the open issue #4484. | Docstring change; module parses. |
| `openai-agents-function-span-call-id.patch` | openai-agents-python `f5b9a6e` (0.26.2) | Feature: function spans carry no tool call ID, so two calls to the same tool in one turn can't be told apart or joined to the model's calls. Adds an optional `call_id` to `FunctionSpanData` and `function_span()`, set for function, MCP, computer, shell, custom and apply-patch tools, exported only when set, and left out of the hosted ingest payload. | Four new tests; 12 trace snapshots updated to include the ID. Full suite: 10,320 passed (the 4 new), the same 65 failures and 135 errors as without the patch. mypy and ruff clean. Applies together with the two other Agents SDK patches. |
| `google-adk-failed-function-call-metadata.patch` | adk-python `b454d28` (2.16.0) | Feature: when a tool raises and no `on_tool_error_callback` handles it, the session's error event has `error_code` and `error_message` but doesn't say which function call failed. The error event now carries `custom_metadata['adk:failed_function_call'] = {function_call_id, tool_name}` (key exported as `FAILED_FUNCTION_CALL_METADATA_KEY`). | Four new tests, including two calls in one response where the second fails. `tests/unittests/flows`, `workflow`, `telemetry`, `runners`, `agents`: 5,088 passed with the patch, 5,084 without. Applies to plain `main` and together with the call-id patch. |
| `openai-agents-tool-execution-records.patch` | openai-agents-python `0b61afb` (after 0.27.0; rebased 9 Dec 2026) | Feature (phase 1 of a larger proposal): `RunResult.tool_executions` and `RunErrorDetails.tool_executions` list a `ToolExecutionRecord` per function tool call outcome: `succeeded`, `failed`, `cancelled`, `rejected` (`unknown_tool`, `input_guardrail`, `approval`) or `awaiting_approval`, with `tool_body_started` saying whether the tool's own code ran. Records carry no arguments, outputs or error messages. Includes docs. | 13 new tests (success, raise, invalid arguments, two calls to one tool, unknown tool in both modes, input guardrail, approve and reject across resume, timeout, custom `FunctionTool`, cancelled streamed run, no arguments or outputs in records). On `0b61afb`: ruff, format and mypy clean; full suite has the same failures with and without the patch (optional extras not installed). |
| `openllmetry-openai-agents-tool-call-id.patch` | traceloop/openllmetry `b21f689` (opentelemetry-instrumentation-openai-agents 0.64.0) | `OpenTelemetryTracingProcessor` implements `on_function_tool_call_id`, so `execute_tool` spans carry `gen_ai.tool.call.id` with openai-agents 0.27.0 and later; older SDKs never call it. | Three unit tests, plus a check in the recorded parallel-tool-call tests that each tool span's ID matches a `tool_call` part (skipped when the SDK lacks the callback). With SDK 0.27.0: 462 passed (459 before). With the locked 0.14.2: 446 passed, the same 16 failures as without the patch. ruff clean. |

The earlier `smolagents-memory-failed-step-tool-calls.patch` still applies to smolagents `main` (`c2398dd`). With it, TraceGap S05, S06, S08, S09 and S10 pass on `smolagents/memory`: recording the calls before running them also keeps calls to unknown tools and calls with bad arguments in memory.

## Applying a patch

From the root of a checkout of the project at the base commit listed above, run `git apply <patch>`, then the project's own tests. These patches are offered as-is for anyone who wants to apply them. They are linked from issue reports; no pull requests have been opened.
