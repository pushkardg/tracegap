# Upstream issue texts

**Why file these.** Every defect in the letter is called a *candidate* because only TraceGap's adapters say so. A maintainer's reply ("confirmed", "fixed in X", even "by design") is independent evidence, and each reply goes into the paper's status column. Each issue also asks the maintainers to check the TraceGap adapter for their surface, which addresses the remaining "our adapters may still err" caveat.

**Where.** One issue on each framework's GitHub repository (five projects, six issues), plus two issues on `open-telemetry/semantic-conventions` for the GenAI conventions (the last section). Filing an issue needs no CLA; only a pull request does (Google for ADK, Microsoft for AutoGen and Semantic Kernel). The plan is issues only: each one links a suggested patch with tests from `upstream-fixes/`, which maintainers are free to use or ignore.

**Before filing.** Search each tracker first (try "cancel span", "CancelledError", "memory tool_calls") and comment on an existing issue instead of duplicating it. Check that the latest release still shows the behavior; the patches were prepared against `main` on 3–4 October 2026. Replace `<link>` with the public TraceGap repository URL (not the anonymous review link).

**After filing.** Record each issue URL and every response with its date in `launch/issue_status.md`. Re-check after one and two weeks.

Every issue below has a minimal reproduction in `../findings/` or as a regression test in the matching patch.

---

## openai/openai-agents-python

**Title:** Function span reports success when a tool is interrupted by run cancellation

```markdown
**Describe the bug**
If a run is cancelled while a function tool is executing, the tool's `FunctionSpanData` span ends with `error=None` and `output=None`. Trace processors and exporters receive a span that, apart from the missing output, matches a successful call: neither it nor its parent agent and task spans carry an error, although the tool never finished.

**Debug information**
- Agents SDK version: 0.23.1 (also on `main` at 81f0ccf)
- Python version: 3.13

**Repro steps**
Minimal script: <link>/findings/openai_agents_cancelled_tool_reported_ok.py
1. A function tool that sleeps for 2 s.
2. Start `Runner.run(...)` in a task and cancel it after 0.3 s.
3. A custom `TracingProcessor` sees the function span end with `span.error is None`.

**Expected behavior**
The span carries an error (for example "Tool execution cancelled"), as it already does when a tool-local cancellation is converted by the failure handler.

**Cause**
`SpanImpl.__exit__` ignores `exc_type`, and the executor's `except Exception` does not catch `asyncio.CancelledError` (a `BaseException`).

I'm aware of #4073/#4191, which keep cancellation from marking the *agent* span. This issue is only about the *function* span of the interrupted tool call. That span currently looks like a completed call that returned `None`. Whether to record it as a `SpanError` (as tool-local cancellation already is) or with a separate non-error marker is your call. A suggested patch with tests for the first option is at <link>/upstream-fixes/openai-agents-cancelled-tool-span.patch; please use it if it helps.

Could you also check that TraceGap reads your tracing processors the way you intend? The adapter is about 165 lines: <link>/tracegap/adapters/openai_agents_tracing.py. If it misreads something, the finding above may be ours, not yours, and I'd like to know.

Found with TraceGap, a benchmark for tool-call trace completeness (scenario S17): <link>
```

---

## microsoft/autogen

**Title:** AssistantAgent.run() hangs after CancellationToken is cancelled during a tool call; asyncio cancellation leaves the tool running

```markdown
**What happened?**
1. Cancelling a `CancellationToken` while `AssistantAgent` is executing a tool cancels the tool, but `agent.run(...)` never returns. In `_process_model_result`, `_execute_tool_calls` exits with `CancelledError` before `stream_queue.put_nowait(None)` runs, so `while True: await stream.get()` waits forever.
2. Cancelling the asyncio task that runs `agent.run(...)` (for example with `asyncio.wait_for`) does not cancel the tool. It finishes later and its side effects happen after the caller saw the run cancelled.
3. Once the tool is properly cancelled, its `execute_tool` OpenTelemetry span has an unset (successful-looking) status, because `trace_tool_span` handles only `Exception`.

**What did you expect to happen?**
`run()` ends promptly when cancelled by either mechanism, the in-flight tool is cancelled, and its span is marked as an error.

**How can we reproduce it?**
- <link>/findings/autogen_token_cancel_deadlock.py
- <link>/findings/autogen_task_cancel_orphaned_tool.py

**AutoGen version:** 0.7.5 (also on `main` at 027ecf0)
**Which package?** autogen-agentchat, autogen-core
**Python version:** 3.13

A suggested patch with tests for all three is at <link>/upstream-fixes/autogen-assistant-agent-tool-cancellation.patch; please use it if it helps.

Could you also check that TraceGap reads your message history and OpenTelemetry spans the way you intend? The adapter is about 148 lines: <link>/tracegap/adapters/autogen_adapters.py. If it misreads something, the finding above may be ours, not yours, and I'd like to know.

Found with TraceGap, a benchmark for tool-call trace completeness (scenario S17): <link>
```

---

## microsoft/semantic-kernel

**Title:** Python: execute_tool span shows success when a kernel function is cancelled

```markdown
**Describe the bug**
With OTel diagnostics enabled, cancelling a kernel function invocation (for example when the agent run is cancelled while a tool is running) ends its `execute_tool` span with an unset status, no exception event and no error on the parent `invoke_agent` span. By status it is indistinguishable from a successful call; the only difference is the missing `gen_ai.tool.call.result` attribute.

**To Reproduce**
Invoke a `KernelFunctionFromMethod` whose method awaits a long sleep, cancel the task, then inspect the exported span: `status_code == UNSET`.

**Expected behavior**
Status ERROR with `error.type = CancelledError`.

**Cause**
`KernelFunction.invoke` and `invoke_stream` handle `except Exception`. `asyncio.CancelledError` is a `BaseException`, and OpenTelemetry's span context manager does not record it either.

**Platform**
- Language: Python
- Source: semantic-kernel 1.44.1 (also on `main` at 9974625)

A suggested patch with tests is at <link>/upstream-fixes/semantic-kernel-cancelled-function-span.patch; please use it if it helps.

Could you also check that TraceGap reads your function-invocation filters and OpenTelemetry spans the way you intend? The adapter is about 173 lines: <link>/tracegap/adapters/semantic_kernel_adapters.py. If it misreads something, the finding above may be ours, not yours, and I'd like to know.

Found with TraceGap, a benchmark for tool-call trace completeness (scenario S17): <link>
```

---

## google/adk-python

**Title:** execute_tool span is not marked as an error when a tool call is cancelled

```markdown
**Describe the bug**
When a tool call is cancelled, its `execute_tool` span ends with an unset status, so trace UIs show it as successful. This covers both a cancelled run and parallel siblings that ADK cancels after one tool raises.

**To Reproduce**
Run an `LlmAgent` with two parallel tool calls where one raises: the sibling is cancelled and its span ends with an unset status, like a successful call (its `tool_response` is `{"result": "<not specified>"}`, and no parent span records an error). The same happens when the run is cancelled during a tool.

**Expected behavior**
The span is marked ERROR with `error.type = CancelledError`.

**Cause**
`record_tool_execution` (`telemetry/_instrumentation.py`) catches only `Exception`. `asyncio.CancelledError` is a `BaseException`, which OpenTelemetry's span context manager does not record either.

**Desktop**
- ADK version: 2.11.0 (also on `main` at 51dbf89)
- Python: 3.13

A suggested patch with a unit test is at <link>/upstream-fixes/google-adk-cancelled-tool-span.patch; please use it if it helps.

Could you also check that TraceGap reads your events and OpenTelemetry spans the way you intend? The adapter is about 166 lines: <link>/tracegap/adapters/adk_adapters.py. If it misreads something, the finding above may be ours, not yours, and I'd like to know.

Found with TraceGap, a benchmark for tool-call trace completeness (scenarios S07, S17): <link>
```

---

## huggingface/smolagents (two issues)

**Title 1:** ToolCallingAgent memory drops all tool calls of a step when one parallel call fails

```markdown
**Describe the bug**
In `process_tool_calls`, `memory_step.tool_calls` is assigned only after every tool call returns. If any call raises, the step is recorded with `tool_calls=None`, so calls that succeeded in the same step are missing from `agent.memory` (and from replay and callbacks built on it).

**Code to reproduce the error**
A model that returns two tool calls in one step, one to a tool that raises, then a `final_answer`. After `agent.run(...)`, `agent.memory.steps[1].tool_calls is None`.

**Expected behavior**
The step lists both calls; the error is recorded on the step as today.

**Package versions:** smolagents 1.26.0 (also on `main` at c30b115)

A suggested patch with a test is at <link>/upstream-fixes/smolagents-memory-failed-step-tool-calls.patch; please use it if it helps.

Could you also check that TraceGap reads your agent memory and OpenInference spans the way you intend? The adapter is about 184 lines: <link>/tracegap/adapters/smolagents_adapters.py. If it misreads something, the finding above may be ours, not yours, and I'd like to know.

Found with TraceGap, a benchmark for tool-call trace completeness (scenarios S05, S06): <link>
```

**Title 2:** Tool calls with duplicate ids in one response are silently dropped

```markdown
**Describe the bug**
`process_tool_calls` collects calls in a dict keyed by call id. If a provider returns two different calls with the same id (it happens with some providers and proxies), the first call is silently overwritten. It is neither executed nor recorded, and no warning is logged.

**Expected behavior**
Either execute both calls, or reject the response with an error the agent can see. A silent drop is the one outcome a trace cannot reveal.

**Package versions:** smolagents 1.26.0

Found with TraceGap (scenario S11): <link>
```

---

## open-telemetry/semantic-conventions (two issues, GenAI area)

File these on https://github.com/open-telemetry/semantic-conventions/issues with the `area:gen-ai` label (use the "Proposal" template if offered). They are about the specification, not a bug in any SDK: `use_span` recording only `Exception` is deliberate.

**Title 1:** GenAI: specify how a cancelled tool call is recorded on `execute_tool` spans

```markdown
**What are you trying to achieve?**
Consistent recording of tool calls interrupted by cancellation. Today a tool span closed by `asyncio.CancelledError` keeps status UNSET in several instrumentations, because OpenTelemetry Python's `use_span` records only `Exception` and `CancelledError` is a `BaseException`. Since instrumentation leaves successful spans UNSET, a cancelled call and a successful one carry the same status; the only difference is a missing result attribute.

**Evidence**
TraceGap (<link>) compares agent framework traces with an independent log written by the tools themselves. In Semantic Kernel 1.44.1, Google ADK 2.11.0 and the OpenAI Agents SDK 0.23.1 (its own tracing), the span of a tool cancelled mid-execution has no error status, no exception event, and no parent span records an error. The result is the same whether the run is cancelled with `task.cancel()`, `asyncio.wait_for`, `asyncio.timeout` or by a failing sibling in a `TaskGroup`. Pydantic AI records cancellation explicitly. Mechanism write-up: <link>/findings/README.md

**Proposal**
State in the GenAI conventions that an `execute_tool` span ended by cancellation MUST NOT be left UNSET, for example: status ERROR with `error.type` set to the cancellation exception type (`CancelledError`), or a dedicated `error.type` value such as `cancelled`. Either choice works for consumers as long as it is specified.
```

**Title 2:** GenAI: distinguish tool calls rejected before execution from calls that failed while running

```markdown
**What are you trying to achieve?**
Let a trace consumer tell whether a tool actually started. When a model requests a call that the framework rejects (unknown tool, invalid arguments), some instrumentations record nothing and others record an error that looks exactly like a tool that ran and failed. For side-effecting tools the difference matters: an auditor cannot tell from the trace whether the action happened.

**Evidence**
In TraceGap (<link>), across nine frameworks and fifteen trace surfaces, rejected calls are the most common reason a trace is incomplete, and an error record never says whether the tool ran. In one framework the same call ran and failed in one release but was rejected unexecuted in the next, with identical recorded output, so no validator can recover execution from the trace alone.

**Proposal**
Record every requested tool call, and mark whether the tool body started: for example an `execute_tool` span (or event) for rejected calls with `error.type` = `rejected` (or a dedicated attribute such as `gen_ai.tool.call.started=false`), distinct from errors raised by the tool itself.
```
