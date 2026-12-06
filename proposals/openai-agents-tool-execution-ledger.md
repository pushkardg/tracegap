# Proposal: tool execution records and duplicate-safe tool calls for the OpenAI Agents SDK

Author: Pushkar Devanahalli Gopalakrishna (GitHub `pushkardg`)
Status: proposal. Phase 1 is implemented with tests; phases 2 and 3 are designs.
Date: 5 December 2026

## Problem

An application built on the Agents SDK can't answer two questions after a run:

1. **What happened to each tool call?** `new_items` contains tool call and output items, and traces contain function spans. Neither says, in one place, whether a call succeeded, failed, was cancelled, was refused by an approval decision or an input guardrail, or named a tool that doesn't exist. Failures that the tool's failure error function turns into model-visible output look like ordinary outputs.
2. **Did the tool's code actually run?** A call whose arguments failed validation and a call whose tool raised halfway through both end up as an error output. For tools with side effects (payments, emails, tickets) the difference matters: the first had no side effects, the second may have.

Separately, nothing in the SDK helps a tool avoid repeating a side effect. If a run is retried or resumed, or the model asks for the same action again after a slow first attempt, the tool has no stable value to pass to an external API's idempotency mechanism.

## Evidence

- TraceGap (https://github.com/pushkardg/tracegap) compares agent traces in nine frameworks with a log written by the tools themselves. In every framework it tested, at least one trace surface reports some failed or never-run calls in a way that can't be told apart from other outcomes. In one framework, the same call ran and failed in one release but was rejected without running in the next, with identical recorded output.
- A companion paper (P. D. Gopalakrishna, "Tool-Call Completeness Boundaries in LLM Agent Frameworks", IEEE SSCI 2027, to appear) formalizes what a framework can and can't guarantee about a tool call's effect under failures, and proposes an action ledger with explicit lifecycle states. This proposal applies that design to the Agents SDK.
- Users have asked for related pieces: the JS SDK's openai/openai-agents-js#100 asks for call IDs on tool lifecycle events, and duplicate tool execution comes up repeatedly on the OpenAI community forum.

## Phase 1: execution records (implemented)

Patch: `upstream-fixes/openai-agents-tool-execution-records.patch` (against `main` at `f5b9a6e`).

```python
@dataclass(frozen=True)
class ToolExecutionRecord:
    call_id: str
    tool_name: str
    status: Literal["succeeded", "failed", "cancelled", "rejected", "awaiting_approval"]
    tool_body_started: bool | None
    agent_name: str | None = None
    rejection_reason: Literal["unknown_tool", "input_guardrail", "approval"] | None = None
    error_type: str | None = None
```

- `RunResult.tool_executions` and `RunResultStreaming.tool_executions` list records in the order outcomes were reached. `RunErrorDetails.tool_executions` gives the same when a run fails (for example on an unknown tool name).
- `tool_body_started` is `True` once a `@function_tool`'s own function is called, `False` when the call ended before that (argument validation, rejection), and `None` when the SDK can't tell (custom `on_invoke_tool`, agents used as tools).
- An approval-gated call gets `awaiting_approval`, then its outcome after the run is resumed.
- Records contain no arguments, outputs or error messages, only the exception type name, so they're safe to log whatever `trace_include_sensitive_data` is set to.
- Scope: function tools (including MCP tools exposed as function tools). Hosted tools, computer, shell and apply-patch actions can be added the same way.
- Not serialized with `RunState` in phase 1. That needs a schema version bump, which the maintainers may prefer to do together with phase 3.

Tests: 13 new tests covering success, a raising tool, invalid arguments, two calls to the same tool, an unknown tool (returned to the model and raised), an input guardrail rejection, approval and rejection across resume, a timeout, a custom `FunctionTool`, and a cancelled streamed run. The full suite otherwise passes unchanged.

## Phase 2: idempotency key on ToolContext (design)

- `ToolContext.idempotency_key: str`, derived from a run identifier and the tool call ID, for example `f"{run_id}:{call_id}"`.
- The run identifier is persisted in `RunState`, so a run resumed from a saved state gives the same call the same key. A new run gives new keys.
- Tools pass it to external APIs that support idempotency keys. The SDK doesn't interpret it.
- Open question: whether the run identifier should be a new field or reuse an existing one (the trace ID isn't stable when tracing is disabled).

## Phase 3: durable execution store and resume policy (design)

- An optional `ToolExecutionStore` protocol, in the style of `Session`: `record_started(key, call)`, `record_finished(key, outcome)`, `get(key)`. Built-in in-memory and SQLite versions.
- When a store is configured, the runner writes `started` before invoking a tool and `finished` after.
- On resume, retry or a repeated call with the same key, a call that has `started` but no `finished` (its effect is unknown) is handled by `RunConfig.uncertain_tool_call_policy`:
  - `"rerun"` (today's behavior),
  - `"skip_with_error"` (return an error output to the model, don't run the tool),
  - `"ask"` (raise an approval interruption using the existing human-in-the-loop flow).
- With this, phase 1's records can be serialized through the store rather than through `RunState`.

## Compatibility

All three phases are additive. Phase 1 adds one public module, two properties and one private context field, and changes no existing output.

## Offer

The phase 1 patch can be applied as-is or adapted. I can't sign a CLA at present, so I can't open the PR myself. I'm happy to revise the patch in response to review and to write phases 2 and 3 if you want them.
