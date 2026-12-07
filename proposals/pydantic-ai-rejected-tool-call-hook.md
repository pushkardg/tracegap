# Proposal: a capability hook for tool calls rejected before validation (unknown or unavailable tools)

Author: Pushkar Devanahalli Gopalakrishna (GitHub `pushkardg`)
Status: design proposal, not yet discussed with maintainers
Date: 7 December 2026
Applies to: pydantic/pydantic-ai, `pydantic_ai_slim` capabilities and the built-in `Instrumentation` capability

## Problem

When the model calls a tool name that doesn't exist (`cause='unknown_tool'`), or a tool that exists but can't be called at this step (`cause='unavailable_tool'`), Pydantic AI retries the model with an explanation. The message history records it: the retried `ToolReturnPart` carries `RetryInfo(cause=...)`. But no capability hook fires for these calls, because `_resolve_tool` raises `_UnknownTool` or `_ToolUnavailable` before validation starts, and every tool hook takes a `tool_def`, which these calls don't have.

As a result:

- **No span.** The built-in `Instrumentation` capability emits an `execute_tool` span for a call whose arguments fail validation (through `on_tool_validate_error`), but nothing for an unknown or unavailable tool. In OpenTelemetry backends, hallucinated tool names are invisible.
- **No extension point.** A capability that wants to count, log, alert on or rewrite the response to these calls has to post-process message history instead of reacting when it happens.

## Reproduction

`findings/pydantic_ai_unknown_tool_no_span.py` (no API key needed) prints the span names for one bad-argument call and one unknown-tool call:

```
bad args : ['chat function:model:', 'execute_tool add', 'chat function:model:', 'invoke_agent agent']
unknown  : ['chat function:model:', 'chat function:model:', 'invoke_agent agent']
```

The result is the same on pydantic-ai-slim 2.54.0, on 2.79.0 and on `main` at `5cdc8fa`.

## Proposed design

### New hook on `AbstractCapability`

```python
async def on_tool_call_rejected(
    self,
    ctx: RunContext[AgentDepsT],
    *,
    call: ToolCallPart,
    cause: Literal['unknown_tool', 'unavailable_tool'],
    error: ModelRetry,
) -> None:
    """Called when a tool call is refused before validation because the tool
    doesn't exist or isn't available at this step.

    The call is retried as today; this hook observes it. Raise to abort the run.
    """
    return None
```

- It reuses the existing `ToolRetryCause` values, so its name and arguments match what message history already records.
- It's observational in this first version: the retry happens exactly as today. If maintainers want to let a capability replace the retry message, a later version could return an optional string, but that isn't needed for observability.
- It fires once per rejected call, before the retried `ToolReturnPart` is built.

### Plumbing

- `capabilities/abstract.py`: the hook, with a no-op default.
- `capabilities/combined.py` / `wrapper.py`: dispatch, following how `on_tool_validate_error` is dispatched.
- `capabilities/hooks.py`: the function-based `Hooks` equivalent.
- `tool_manager.py`: in the path that catches `_UnknownTool` / `_ToolUnavailable` (where `cause` is already computed in `_wrap_error_as_retry`), call the hook before returning the retry.

### Instrumentation uses it

`Instrumentation.on_tool_call_rejected` emits the same zero-length error span it already emits for validation failures:

- span name `execute_tool {call.tool_name}`,
- `gen_ai.tool.name`, `gen_ai.tool.call.id`,
- `pydantic_ai.tool.failure_stage = 'unknown_tool'` or `'unavailable_tool'`,
- status ERROR, with `error.type` set to the cause.

## Alternatives considered

- **Call `on_tool_validate_error` with a placeholder `ToolDefinition(name=call.tool_name)`.** Smaller, but it changes what that hook promises (a real tool definition), and its return value (recovered args) has no meaning for a tool that doesn't exist.
- **Emit the span directly from `tool_manager.py`.** That couples the tool manager to instrumentation and gives other capabilities nothing.
- **Leave it to message-history post-processing.** That works for offline analysis, but not for spans or real-time alerts.

## Compatibility

Purely additive: a new hook with a no-op default. Existing capabilities, hooks and message history are unchanged. The only visible difference is new spans for calls that previously had none.

## Tests

1. An unknown tool name fires `on_tool_call_rejected` once with `cause='unknown_tool'` and the call's `tool_call_id`.
2. An unavailable tool (for example, not yet revealed by tool search) fires it with `cause='unavailable_tool'`.
3. A bad-argument call does **not** fire it: that still goes through `on_tool_validate_error`.
4. With `Instrumentation`, an unknown-tool call produces one error `execute_tool` span with the attributes above.
5. Raising from the hook aborts the run with that exception.
6. The function-based `Hooks` API receives the same call.

## Why it matters

TraceGap (https://github.com/pushkardg/tracegap), which compares agent traces in nine frameworks with what tools actually did, found rejected calls to be the most common reason a trace was incomplete. Several frameworks miss unknown-tool calls in their traces specifically. Pydantic AI already records the cause precisely in message history, so the information exists; this proposal just makes it reach capabilities and spans.

I'd like to champion this: I can help shape the plan, write the implementation and tests once a maintainer agrees on the approach, and validate the result against TraceGap's scenarios.
