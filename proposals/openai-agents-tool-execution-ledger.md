# Proposal: tool execution records for the OpenAI Agents SDK

Author: Pushkar Devanahalli Gopalakrishna (GitHub `pushkardg`)
Status: proposal. Phase 1 is implemented with tests against `main` at `0b61afb`; phases 2 and 3 are future direction.
Date: 9 December 2026 (first draft 5 December 2026)

## Problem

An application built on the Agents SDK can't answer two questions after a run:

1. **What happened to each tool call?** `new_items` contains tool call and output items, and traces contain function spans. Neither says, in one place, whether a call succeeded, failed, was cancelled, was refused by an approval decision or an input guardrail, or named a tool that doesn't exist. Failures that the tool's failure error function turns into model-visible output look like ordinary outputs.
2. **Did the tool's code actually run?** A call whose arguments failed validation and a call whose tool raised halfway through both end up as an error output. For tools with side effects (payments, emails, tickets) the difference matters: the first had no side effects, the second may have.

The second question came up directly when #6415 was closed: a cancelled function tool may still finish, so the outcome should be checked before retrying. Today an application has no SDK-level record to check. Related work this week points the same way: #6526 lets tracing processors receive call IDs, #6536 records cancellation on other tool spans, and #6616 lets apps identify pending approvals that can't run again.

## Evidence

- TraceGap (https://github.com/pushkardg/tracegap) compares agent traces in nine frameworks with a log written by the tools themselves. In every framework it tested, at least one trace surface reports some failed or never-run calls in a way that can't be told apart from other outcomes. In one framework, the same call ran and failed in one release but was rejected without running in the next, with identical recorded output.
- A companion paper (P. D. Gopalakrishna, "Tool-Call Completeness Boundaries in LLM Agent Frameworks", IEEE SSCI 2027, to appear) formalizes what a framework can and can't guarantee about a tool call's effect under failures, and proposes an action ledger with explicit lifecycle states. This proposal applies that design to the Agents SDK.
- Users have asked for related pieces: #1305 asks how to see which tools a run used and their outputs without external tracing, and openai/openai-agents-js#100 asks how to track individual tool calls across their lifecycle.

## Phase 1: execution records (implemented)

Patch: `upstream-fixes/openai-agents-tool-execution-records.patch` (12 files, 610 lines added, against `main` at `0b61afb`).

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
- Not serialized with `RunState` in phase 1. That needs a schema version bump, which the maintainers may prefer to do separately.
- The patch includes docs (`docs/results.md`, an API reference page). Per the repository's guidance on unreleased behavior, those can be held back until the feature ships.

Example (scripted model, no API key):

```
call_1 charge      succeeded  body_started=True
call_2 charge      failed     body_started=False  ModelBehaviorError   # arguments failed validation
call_3 send_email  failed     body_started=True   RuntimeError         # tool raised partway through
```

Tests: 13 new tests covering success, a raising tool, invalid arguments, two calls to the same tool, an unknown tool (returned to the model and raised), an input guardrail rejection, approval and rejection across resume, a timeout, a custom `FunctionTool`, a cancelled streamed run, and a check that records carry no arguments or outputs. On `0b61afb` the new tests pass, ruff, format and mypy are clean, and the full suite has exactly the same failures with and without the patch (all from optional dependencies missing in my environment).

## Future direction (not part of this proposal)

These are recorded for context only, to show where phase 1 could lead.

- **Idempotency key on `ToolContext`.** A stable key derived from a run identifier and the call ID, persisted in `RunState`, so a resumed run gives the same call the same key. Tools pass it to external APIs that support idempotency keys; the SDK doesn't interpret it.
- **Durable execution store and resume policy.** An optional store, in the style of `Session`, that records `started` before a tool runs and `finished` after. On resume or retry, a call with `started` but no `finished` (outcome unknown) would follow a configurable policy: rerun (today's behavior), return an error to the model, or raise an approval interruption.

## Compatibility

Phase 1 is additive: one public module, a `tool_executions` property on run results and on `RunErrorDetails`, and one private context field. No existing output changes.

## Offer

The repository accepts pull requests only from collaborators, so the phase 1 patch is provided as a starting point to apply as-is or adapt. I'm happy to revise it in response to review and to test any implementation with TraceGap.
