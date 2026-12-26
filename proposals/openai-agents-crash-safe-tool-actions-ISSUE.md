<!-- Ready-to-file text for openai/openai-agents-python. File after #6751 merges. -->

**Title:** Follow-up to #6751: report external effects of side-effecting tools (unknown outcomes, re-issue guard, crash-safe resume)

### Problem

#6751 records what the runner observed for each function call. As its docstring says, a record can't tell whether a tool changed external data. For tools that charge cards, send messages or change infrastructure, that's the question an app has after a timeout, a cancellation or a crash. Against #6751 (`ce758c7`), with a fake payment provider and a scripted model:

| Scenario | Records | Provider |
|---|---|---|
| Provider accepts, acknowledgement times out | `failed` | 1 charge |
| Same, then the model calls the tool again with identical arguments (new call ID) | `failed`, `failed` | **2 charges** |
| Provider accepts, the tool raises while parsing the reply | `failed` | 1 charge |
| Provider accepts, the streamed run is cancelled while the tool waits | `cancelled` | 1 charge |

These aren't bugs in #6751, since each record is accurate for the runner. But an app, or the model itself, that reads `failed` as "nothing happened" will retry. The second row is a double charge inside one run where both records say failed.

Repro (no API key): https://github.com/pushkardg/tracegap/blob/main/findings/openai_agents_side_effect_gaps.py

### Proposal (phase 1, in-process, opt-in)

- `function_tool(side_effect="none" | "idempotent" | "non_idempotent", delivery="at_most_once" | "at_least_once")`. Undeclared tools are unchanged.
- `ctx.action.id`: a runner-assigned ID, stable across retries, usable as a provider idempotency key. `ctx.action.dispatching()` marks the point after which the provider may have the request. `ctx.action.record_receipt(ref)` records provider evidence.
- `get_tool_actions(result)`: one record per action with `effect` = `applied` / `not_applied` / `unknown`, a cause, the delivery policy and the attempt count. #6751's records stay as they are.
- After dispatch, a timeout, an error or a cancellation is `unknown`, never `not_applied`. An output guardrail rejection after the tool ran is still `applied`.
- Re-issue guard: a new call with the same tool and argument fingerprint as an `unknown` or `applied` action in this run is blocked (non-idempotent tools) or reuses the same action ID (idempotent tools). The policy is configurable.
- The model is told "outcome unknown, do not retry" instead of an error-shaped message.

### Phase 2 (separate PR)

A pluggable `ActionStore` (atomic claim before dispatch; in-memory and SQLite references), read-only lookups with typed results (found / confirmed absence / incomplete / unavailable), receipt binding to the fingerprint, reconciliation on resume ("retry the lookup, not the write"), approvals bound to the action, and nested-agent linking. An empty lookup leaves the outcome unknown unless the provider rules out late effects from all dispatched attempts and the read covers that decision.

Full design with the edge-case table, crash-point test matrix and open questions:
https://github.com/pushkardg/tracegap/blob/main/proposals/openai-agents-crash-safe-tool-actions.md

This builds on the discussion in #6735. Thanks @gioherazo, @VoiceScapee and @rikkoradcliff for the nested-agent case, the lookup and delivery-policy split, and the write-ahead prototype. I'm happy to send a phase 1 patch with TraceGap tests, as with #6751.
