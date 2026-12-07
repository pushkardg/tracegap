# Proposal: make rejected function calls visible to middleware and telemetry in Microsoft Agent Framework

Author: Pushkar Devanahalli Gopalakrishna (GitHub `pushkardg`)
Status: design proposal, not yet discussed with maintainers
Date: 7 December 2026
Applies to: microsoft/agent-framework, Python package `agent-framework-core`

## Problem

A function call the model requests can end before the function runs: the name may not match any tool, or the arguments may fail validation. Agent Framework handles both by sending an error result back to the model. But the two places teams use to observe and govern tool use, **function middleware** and **OpenTelemetry `execute_tool` spans**, see these calls inconsistently:

| Call | Function middleware | `execute_tool` span |
|---|---|---|
| valid call | ✅ | ✅ |
| real tool, invalid arguments | ✅ | ❌ |
| unknown tool name | ❌ | ❌ |

- An unknown name is answered in `_auto_invoke_function` before any middleware runs, because `FunctionInvocationContext` needs a `function`, and there isn't one.
- For invalid arguments, `FunctionTool.invoke` validates them before it opens its span, so the call reaches middleware but leaves no span.

That matters because function middleware is where teams put audit logging and policy checks. A hallucinated or malformed call that never reaches either middleware or traces can't be counted, alerted on or audited.

## Reproduction

`findings/microsoft_agent_framework_rejected_calls.py` (no API key needed; scripted chat client, in-memory span exporter, one function middleware):

```
valid   : middleware saw ['add']; tool spans ['execute_tool add']
bad args: middleware saw ['add']; tool spans []
unknown : middleware saw []; tool spans []
```

agent-framework-core 1.26.0 (current release); the same code paths are on `main` at `05e5fe8`.

## Proposed design

### 1. Spans for every requested call

- **Invalid arguments:** open the `execute_tool` span before argument validation in `FunctionTool.invoke`, so a validation failure ends the span with status ERROR and `error.type` set to the validation error type. Attributes are unchanged: `gen_ai.tool.name`, `gen_ai.tool.call.id`, and so on.
- **Unknown tool:** when `_auto_invoke_function` builds the "not found" result, emit a zero-length `execute_tool {name}` span with `gen_ai.tool.name` set to the requested name, `gen_ai.tool.call.id`, status ERROR and `error.type = "function_not_found"`. It's only emitted when instrumentation is enabled, like other spans.

### 2. Middleware visibility for unknown tools (opt-in)

Function middleware has a real `function` to work with, and changing that contract would break existing middleware. So instead of passing unknown calls through function middleware, add an explicit, opt-in hook:

```python
@rejected_function_call_middleware
async def audit_rejections(context: RejectedFunctionCallContext, call_next):
    log.warning("model requested %s (%s)", context.function_call.name, context.reason)
    await call_next()  # proceeds with the default error result
```

```python
class RejectedFunctionCallContext:
    function_call: Content               # the requested call (name, call_id, arguments)
    reason: Literal["function_not_found"]
    result: Content                      # the error result that will be sent; middleware may replace it
    session: AgentSession | None
    metadata: dict[str, Any]
```

- Middleware can observe, replace the result (for example, with a more helpful message listing valid tools), or raise `MiddlewareTermination` to stop the loop. That's the same control surface function middleware has.
- `terminate_on_unknown_calls=True` keeps working exactly as today and runs after this middleware.
- Invalid-argument calls already reach function middleware, so this hook only covers unknown names. If maintainers prefer, `reason` can later grow to cover other pre-execution rejections.

### Why not reuse `FunctionInvocationContext` with `function=None`?

Every existing function middleware assumes `context.function` is a tool. Passing `None` would break them at runtime. A separate, opt-in hook keeps existing middleware safe.

## Compatibility

- Spans: new spans for calls that previously had none. Existing spans are unchanged, except that for invalid arguments the span now starts slightly earlier and ends with ERROR instead of not existing.
- Middleware: entirely opt-in. Without a rejected-call middleware, behavior is identical to today.

## Tests

1. Unknown tool: one ERROR `execute_tool` span with `error.type="function_not_found"` and the call ID; the model still receives the same error result.
2. Invalid arguments: one ERROR `execute_tool` span with the validation error type; function middleware still runs.
3. Valid call: span unchanged.
4. A rejected-call middleware sees unknown calls, can replace the result, and can terminate the loop.
5. With no rejected-call middleware registered, results and messages are byte-for-byte unchanged.
6. `terminate_on_unknown_calls=True` still raises, and the middleware runs first.
7. Streaming and non-streaming both covered.

## Background

This comes from TraceGap (https://github.com/pushkardg/tracegap), which compares agent traces in nine frameworks with what tools actually did. Rejected calls were the most common reason a trace was incomplete. In Semantic Kernel, the predecessor of this framework, unknown-function and missing-argument calls also reach neither filters nor spans. A patch for Semantic Kernel's spans is in `upstream-fixes/semantic-kernel-rejected-function-call-span.patch`.

I can't sign a CLA at the moment, so I can't open a PR myself, but I'm happy to write the implementation and tests as a patch you can apply or adapt.
