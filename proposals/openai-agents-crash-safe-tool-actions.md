# Crash-safe tool actions for the OpenAI Agents SDK

*Follow-up design to [openai/openai-agents-python#6735](https://github.com/openai/openai-agents-python/issues/6735) and PR [#6751](https://github.com/openai/openai-agents-python/pull/6751) (tool execution records)*

| | |
|---|---|
| Author | Pushkar Devanahalli Gopalakrishna ([@pushkardg](https://github.com/pushkardg)) |
| Status | Draft for discussion. To be opened as a follow-up issue once #6751 lands |
| Date | 2026-12-19 |
| Evidence | [`findings/openai_agents_side_effect_gaps.py`](../findings/openai_agents_side_effect_gaps.py), run against #6751 at `ce758c7` |
| Related | [`proposals/openai-agents-tool-execution-ledger.md`](openai-agents-tool-execution-ledger.md), the original #6735 proposal |

---

## 1. Summary

#6751 gives every function call in a run one record of what the runner observed: succeeded, failed, cancelled, rejected or awaiting approval. Its docstring is explicit that a record "cannot tell you whether a tool changed external data." For tools that move money, send messages or change infrastructure, that is exactly the question an application has after a timeout, a cancellation or a crash.

This proposal adds a second, separate layer: **actions**. An action is one intended external effect. It gets an ID and a request fingerprint before dispatch. It carries a declared delivery policy and ends in an explicit effect state: `applied`, `not_applied` or `unknown`. #6751's records are unchanged. Actions sit beside them and answer a different question.

The work splits in two:

- **Phase 1** is in-process and needs no storage. It adds side-effect declarations on tools, an action ID passed to the tool (usable as a provider idempotency key), effect states, the dispatch boundary, honest model-facing messages, and a guard against the model re-issuing an effect whose outcome is unknown. It is small enough to review in one PR.
- **Phase 2** adds durability. It adds a pluggable `ActionStore` with an atomic claim, write-ahead before dispatch, read-only lookups with typed results, receipt binding, and reconciliation on resume. It covers crashes and multiple workers.

## 2. Evidence: what happens today

The [repro](../findings/openai_agents_side_effect_gaps.py) uses a fake payment provider that keeps its own ledger and a scripted model, so it needs no network or API key. Results on #6751 at `ce758c7`:

| # | Scenario | #6751 records | Provider ledger |
|---|---|---|---|
| S1 | Provider accepts; the acknowledgement times out | `c1 failed` | **1 charge** |
| S2 | As S1, then the model calls the same tool again with identical arguments under a new call ID (scripted here; models often retry after an error-shaped tool result) | `c1 failed`, `c2 failed` | **2 charges** |
| S3 | Provider accepts; the tool raises while parsing the reply (handled) | `c1 failed` | **1 charge** |
| S4 | Provider accepts; the streamed run is cancelled while the tool waits for confirmation | `c1 cancelled` | **1 charge** |

None of these is a bug in #6751. Each record correctly reports what the runner saw. But an application that reads `failed` or `cancelled` as "nothing happened" will retry. In S2 the model does that by itself within the same run: the customer is charged twice, and both records say the charge failed.

Two further cases cannot be shown in-process and come from the #6735 discussion:

- **Worker killed between dispatch and record.** No record exists at all. @gioherazo raised the need for a pre-dispatch marker for this case.
- **Retry after a crash, with and without a saved lookup key.** @rikkoradcliff's SQLite prototype reported two delivered copies when the worker retried without a saved key. With the key saved before dispatch, the next worker made one lookup and no second write.

The same docstring notes two more cases where the runner's view and the external effect can diverge:

- An **output guardrail** can reject a result after the tool already ran, so the record says `rejected` while the effect is applied.
- A **wrapper around `on_invoke_tool`** that returns a fallback can report `succeeded` when the inner tool never ran.

## 3. Goals and non-goals

**Goals**

- G1. After any run, applications can tell for every side-effecting call whether the effect is known applied, known not applied, or unknown.
- G2. The SDK never turns "unknown" into "failed" or "cancelled" for a side-effecting tool after dispatch, either in the API or in what the model is told.
- G3. A model re-issuing an effect whose outcome is unknown or applied is caught by default for non-idempotent tools.
- G4. Tools can use a stable action ID as a provider idempotency key.
- G5. (Phase 2) A crash at any point between intent and record leaves a durable trace that a later worker reconciles without blindly re-sending.
- G6. Fully opt-in. Tools that don't declare side effects behave exactly as today.

**Non-goals**

- No exactly-once guarantee. The SDK cannot provide one for arbitrary providers. It can make the delivery policy explicit and keep `unknown` honest.
- No database owned by the SDK. Storage is a protocol, with in-memory and SQLite reference implementations.
- No change to #6751's statuses or meaning.
- No provider-specific code (Stripe, SMTP and so on). Providers plug in through the tool's own lookup.
- Hosted tools that OpenAI runs server-side are out of scope. So are realtime sessions for now: they currently produce no SDK trace for locally run tools, which is a separate gap.

## 4. Concepts

| Term | Meaning |
|---|---|
| **Call** | One function call the model emitted, identified by the model's call ID. This is what #6751 records. |
| **Action** | One intended external effect. A call to a side-effecting tool creates one action. Retries of the *same* action reuse its ID. A *new* intended effect gets a new ID. |
| **Attempt** | One dispatch of an action to the provider. An action can have several attempts under at-least-once delivery. |
| **Action ID** | Assigned by the runner before the tool is invoked. It is opaque and unique, and stable across retries and resume. It is not the model's call ID: the model can re-issue an effect under a new call ID, and call IDs are untrusted input. |
| **Fingerprint** | A keyed hash of the tool's identity and its canonicalized, validated arguments (see §8). It is used to detect re-issues and to bind receipts. It is never the raw arguments. |
| **Side-effect class** | Declared per tool: `none` (read-only), `idempotent` (the provider dedups by key), `non_idempotent`. |
| **Delivery policy** | Declared per tool, or per action by the app: `at_most_once` or `at_least_once`. The record states which policy the action ran under, because `unknown` means different things under each. |
| **Dispatch boundary** | The point after which the provider may have received the request. Before it, a failure is `not_applied`. After it, the effect stays `unknown` until a matching receipt or confirmed absence (§6.3). |
| **Receipt** | Provider evidence that the effect happened, such as a charge ID or a message ID. |

### Effect states

```
                 ┌─────────────┐
 intent ──────▶  │  prepared   │──(failure before dispatch)──▶ not_applied
                 └──────┬──────┘
                        │ dispatch boundary
                 ┌──────▼──────┐
                 │ dispatched  │──(matching receipt)────────▶ applied
                 └──────┬──────┘
                        │ timeout / error / cancel / crash / no receipt
                 ┌──────▼──────┐
                 │   unknown   │──(lookup: receipt found & bound)────▶ applied
                 └─────────────┘──(lookup: confirmed final absence)──▶ not_applied
                                 ──(lookup unavailable / incomplete)──▶ stays unknown
```

`applied`, `not_applied` and `unknown` are the only terminal states an application sees. `prepared` and `dispatched` are internal, and are visible only in phase 2's store.

## 5. Phase 1 API (in-process)

### 5.1 Declaring side effects

```python
@function_tool(
    side_effect="non_idempotent",        # "none" | "idempotent" | "non_idempotent"; default None = undeclared
    delivery="at_most_once",              # "at_most_once" | "at_least_once"; default depends on side_effect
)
async def send_payment(ctx: ToolContext, amount: int, to: str) -> str: ...
```

- **Undeclared (default):** no action is created. Behavior is identical to today (G6).
- **Defaults:** `idempotent` defaults to `at_least_once` delivery. `non_idempotent` defaults to `at_most_once`. Declaring `non_idempotent` with `at_least_once` is allowed but emits a warning, because it can duplicate effects.
- **MCP and other tool types:** the same fields could be accepted where the SDK builds `FunctionTool`s for them, since MCP tools can have side effects. Phase 1 covers local function tools.

### 5.2 Action ID and dispatch boundary on `ToolContext`

```python
async def send_payment(ctx: ToolContext, amount: int, to: str) -> str:
    validate(amount, to)                          # still before dispatch
    async with ctx.action.dispatching():          # marks the dispatch boundary
        resp = await stripe.charges.create(
            amount=amount, destination=to,
            idempotency_key=ctx.action.id,        # stable across retries of this action
        )
    ctx.action.record_receipt(resp.id)            # evidence → applied
    return "paid"
```

- `ctx.action` is `None` for undeclared tools.
- If the tool never calls `dispatching()`, the runner conservatively treats the moment of invocation as the dispatch boundary. A failure is then `unknown`, never `not_applied`. Tools that validate first can opt into the more precise boundary.
- If the tool returns normally without `record_receipt`, the effect is `applied` with no receipt, and the record says so. This keeps today's success semantics while staying honest about the evidence.
- `record_receipt` takes an opaque provider reference. Phase 2 also checks it against the fingerprint (§6.5).

### 5.3 Effect reporting

Actions are read through a separate accessor that mirrors #6751's `get_tool_executions`:

```python
actions = get_tool_actions(result)   # tuple[ToolActionRecord, ...]

@dataclass(frozen=True)
class ToolActionRecord:
    action_id: str
    call_ids: tuple[str, ...]        # every model call that mapped to this action (see §5.5)
    tool_name: str
    side_effect: Literal["idempotent", "non_idempotent"]
    delivery: Literal["at_most_once", "at_least_once"]
    effect: Literal["applied", "not_applied", "unknown"]
    cause: Literal["completed", "receipt", "failed_before_dispatch", "timeout", "error_after_dispatch",
                   "cancelled_after_dispatch", "duplicate_blocked", "output_rejected_after_effect", ...]
    has_receipt: bool
    attempts: int
    parent_action_id: str | None     # nested agent tools, §7
```

- The record carries no arguments, outputs, error text or receipt values, consistent with #6751. Receipts live in the tool's own storage, or in phase 2's store.
- A separate accessor keeps the layers clean: #6751 says what the runner observed, and this says what happened in the world. An application can join the two on call ID.

### 5.4 Status mapping

For declared tools, #6751's status stays as it is. The action's effect is set independently:

| Situation | #6751 status | Action effect | Cause |
|---|---|---|---|
| Tool returned, receipt recorded | succeeded | applied | receipt |
| Tool returned, no receipt | succeeded | applied | completed |
| Exception before `dispatching()` | failed | not_applied | failed_before_dispatch |
| Exception inside or after `dispatching()` | failed | **unknown** | error_after_dispatch |
| Timeout after dispatch (S1) | failed | **unknown** | timeout |
| Cancelled before invocation | cancelled | not_applied | failed_before_dispatch |
| Cancelled after dispatch (S4) | cancelled | **unknown** | cancelled_after_dispatch |
| Input guardrail or approval rejection | rejected | not_applied | (no dispatch) |
| Output guardrail rejects after the tool returned | rejected | **applied** | output_rejected_after_effect |
| Awaiting approval | awaiting_approval | (no action yet; created on approval) | |
| Re-issue blocked by the guard (§5.5) | rejected (new reason `duplicate_action`) | the original action's state | duplicate_blocked |

The output-guardrail row matters most: today a `rejected` record can describe an effect that did happen.

### 5.5 Re-issue guard (S2)

When a new call arrives for a declared tool, the runner computes its fingerprint. If an action with the same tool and fingerprint already exists **in this run** with effect `unknown` or `applied`, the runner applies the tool's `on_reissue` policy:

| Policy | Behavior | Default for |
|---|---|---|
| `"block"` | Don't invoke. Add the call ID to the existing action's `call_ids`. Return a model-visible message (§5.6). Record the call as `rejected` / `duplicate_action`. | `non_idempotent` |
| `"reuse"` | Invoke with the **same** action ID, so the provider's idempotency key dedups. | `idempotent` |
| `"approve"` | Interrupt for human approval, as `needs_approval` does, showing the prior action's state. | |
| `"allow"` | Treat it as a new, intended action with a new ID. | |
| callable | `(ctx, prior: ToolActionRecord) -> policy`, for app logic. | |

**Intended repeats.** Two identical $50 charges might be deliberate. The guard only fires while the earlier action is `unknown` or `applied` within the same run, and apps with legitimate repeats set `"allow"` or a callable. A second action with an identical fingerprint created under `"allow"` is still recorded with its own ID. Summaries count actions, so the repeat stays visible.

**Scope.** Phase 1 dedups within one run, including in-memory resume. Across runs and sessions, dedup needs the store (§6.8).

### 5.6 What the model is told

For a declared tool, when the effect is `unknown`, the runner replaces the generic timeout or error string with a message that discourages retrying. It can be overridden with `unknown_outcome_message=`. The default is:

> The outcome of this action is unknown: the request may have been applied. Do not retry it. Tell the user it is being verified.

When the guard blocks a re-issue:

> This action was already submitted (outcome: unknown|applied). It was not sent again.

Retrying after an error-shaped result is the likely path to S2 with a real model. An error-shaped message invites the retry. An honest "unknown" message discourages it, and the guard catches whatever retries remain.

`timeout_behavior="raise_exception"` is unaffected. The exception carries the action ID, so the app can reconcile.

### 5.7 Tracing and streaming

- Tool spans get these attributes: `action.id`, `action.side_effect`, `action.delivery`, `action.effect`, `action.cause` and `action.attempts`. They are linked to the call through the call ID that #6526 exposes, so the OTel `gen_ai.tool.call.id` stays the join key.
- A streamed run emits an `action_updated` event on every effect transition. A UI can then show "verifying payment…" instead of "failed."

## 6. Phase 2: durability and reconciliation

### 6.1 `ActionStore` protocol

```python
class ActionStore(Protocol):
    async def claim(self, intent: ActionIntent) -> Claimed | Existing: ...
    async def mark_dispatching(self, action_id: str, lease: Lease) -> None: ...
    async def record_attempt(self, action_id: str, lease: Lease) -> int: ...
    async def record_receipt(self, action_id: str, receipt: Receipt, lease: Lease) -> None: ...
    async def finalize(self, action_id: str, effect: Effect, cause: str, lease: Lease) -> None: ...
    async def get(self, action_id: str) -> StoredAction | None: ...
    async def find_by_fingerprint(self, scope: str, fingerprint: str) -> list[StoredAction]: ...
    async def list_unresolved(self, scope: str) -> list[StoredAction]: ...
```

- `claim` is an atomic insert-if-absent keyed on action ID. Only the worker holding the claim's lease may dispatch. This is the rule from @rikkoradcliff's prototype that "only the inserting worker may send."
- Leases have an expiry and a fencing token. A worker whose lease expired cannot finalize: the store rejects stale tokens. A worker that takes over an action whose lease expired **never re-sends**. It starts at reconciliation (§6.4).
- Reference implementations: `InMemoryActionStore` for tests and `SQLiteActionStore`, with the claim in a single transaction. The pattern follows the SDK's existing `Session` protocol.
- Configured per run, e.g. `RunConfig(action_store=...)`, or per agent.

### 6.2 Write-ahead ordering

1. **Claim.** Persist the action ID, tool, fingerprint, delivery policy, lookup key, scope (run / session / trace), `prepared` state, and the approval reference if any. This happens **before** the tool's network call.
2. **`dispatching()`.** Persist `dispatched`, the attempt number and the dispatch timestamp.
3. **Send.**
4. **Receipt.** Persist the receipt and the binding check result.
5. **Finalize.** Persist the terminal effect and its cause.

A crash leaves the action in exactly one of these persisted states. §10 gives the expected recovery for each.

### 6.3 Lookups

A tool may declare a **read-only** lookup that asks the provider whether the action happened:

```python
@send_payment.lookup
async def find_payment(ctx: LookupContext, action: StoredAction) -> LookupResult:
    ...
```

`LookupResult` is one of four types. This is @VoiceScapee's split of "empty lookup" into distinct cases:

| Result | Meaning | Effect |
|---|---|---|
| `Found(receipt)` | The provider has a matching record | `applied` if bound (§6.5), otherwise `binding_failure` |
| `Absent(covered_until)` | The provider confirms that no dispatched attempt of this action can still take effect. A complete search through that point found no match. | `not_applied` **only if** `covered_until ≥ dispatched_at + skew_margin` for every attempt. Otherwise `unknown`. |
| `Incomplete(covered_until)` | A prior attempt could still take effect, or the search does not cover all possible commits yet | stays `unknown`; retry the lookup later |
| `Unavailable(reason)` | The lookup itself failed (network, auth, rate limit) | stays `unknown`; retry the lookup later |

- **Ordering matters.** A request can commit after an empty search but before the provider closes the action to further writes. The provider can establish absence and closure together, or a later search can cover the point of closure. Until then, an empty result is `Incomplete`. A read-only lookup observes closure. It never closes or cancels the action.
- **Clock skew.** `dispatched_at` comes from the worker's clock, while `covered_until` comes from the provider's. The comparison needs a configurable `skew_margin`. Where the provider issues its own timestamps, those should be preferred. If the worker clock lags by 5 s, dispatch at provider time 100 reads as 95 on the worker. Coverage through 97 would pass without the margin. A margin of 5 s rules out that error but cannot rule out a late commit.
- **Read-only is a contract the SDK cannot enforce.** It is documented as a requirement, and the runner never invokes a lookup with the tool's write path.
- Lookups get a retry budget with backoff. When the budget is exhausted, the action stays `unknown` and the run surfaces a `reconcile_required` interruption, shaped like an approval interruption, so a human or the app decides.

### 6.4 Reconciliation on resume

When a run resumes, whether from in-memory state, a JSON `RunState` or a new worker, the runner calls `list_unresolved(scope)` **before the model's next turn**, and for each action:

| Stored state | at_most_once | at_least_once (idempotent tool) |
|---|---|---|
| `prepared` (claimed, never dispatched) | `not_applied`. Safe to dispatch once, under the original approval, if it hasn't expired. | Dispatch with the same action ID. |
| `dispatched` / `unknown` | Lookup only. Never re-send. | Lookup. If still unknown, re-send with the **same** idempotency key. |
| Receipt recorded, not finalized | Finalize as `applied`. | Same. |

The rule from @rikkoradcliff's test is to **retry the lookup, not the write**. Under at-most-once, a fresh send after an unknown outcome is a **new action**: new ID, new approval, and a record that links it to the unresolved one.

The model sees the reconciled state in the next turn's tool output, not the stale one.

### 6.5 Receipt binding

A receipt is accepted only if it matches **both** the lookup key **and** the fingerprint. The tool's lookup returns the provider's view of the request (amount, destination and so on), and the runner fingerprints it the same way. A mismatch is a `binding_failure`. It is not a confirmation: the provider found *something* under that key, but not this request. The action stays `unknown` with cause `binding_failure`, and the run raises `reconcile_required`. This guards against key reuse, collisions, and a lookup that matches too loosely.

### 6.6 Approvals

- An approval is bound to one action ID and fingerprint. Changing the arguments after approval, for example through a model re-issue with different amounts, is a different fingerprint, so it needs a new approval.
- Approvals can carry an expiry, `approval_ttl`. Resuming after the expiry re-asks rather than dispatching on a stale approval.
- Rejected approvals create no action. That matches #6751, where the call is `rejected` / `approval`.

### 6.7 JSON `RunState`

#6751 leaves records out of JSON checkpoints. With a store, `RunState` serializes only the **action IDs** in flight. The store is the source of truth, and restoring re-reads the actions from it. This closes the JSON-checkpoint gap for declared tools without putting arguments into the checkpoint.

### 6.8 Dedup across runs

With a store, the re-issue guard (§5.5) can look up fingerprints within a configurable scope: run (the default), session or trace group, with a time window. This catches a user asking again in a new run after a timeout. A wider scope needs care: some identical repeats are intended, hence the window and the per-tool policy.

## 7. Nested agents and handoffs

@gioherazo raised this blind spot on #6735. With #6751, a child agent's calls are visible only on the child's result. A parent-only view can show the agent-as-tool call `succeeded` while a child payment's effect is `unknown`.

- Child actions carry `parent_action_id`, pointing to the parent's agent-as-tool action, so `get_tool_actions(parent_result, include_nested=True)` returns the full tree.
- The parent agent-as-tool action's effect is **aggregated**:
  - `unknown` if any child action is `unknown`;
  - `applied` if any child action is `applied`;
  - otherwise `not_applied`.

  "Applied" here means "something external happened under this call," which is what an app deciding whether to retry the parent needs to know.
- Cancelling the parent while a child is past dispatch leaves the child `unknown`, and therefore the parent too. Recent revisions of #6751 already keep child tool outcomes when cancellation interrupts a later turn, so this builds on that.
- Handoffs transfer control rather than nesting it. Actions keep their own IDs, and the run's action list includes actions from every agent that ran.

## 8. Fingerprints

- **Input:** tool name and namespace, plus the arguments **after** schema validation and input guardrails. That means what the tool will actually be invoked with, not the model's raw JSON.
- **Canonical form:**
  - JSON with sorted keys and no insignificant whitespace;
  - Unicode NFC;
  - numbers in a canonical decimal form, so `50`, `50.0` and `5e1` match when the schema type is a number;
  - `None` and missing optional fields treated the same.

  @VoiceScapee raised the need for a canonical form on #6735.
- **Excluded fields:** `fingerprint_exclude=["note", "request_time"]` for arguments that vary without changing the effect.
- **Keyed:** HMAC-SHA256 with an app-provided key (`RunConfig(action_fingerprint_key=...)`), falling back to a per-process random key, which is valid only in-process. A plain hash of short arguments like amounts and account IDs can be brute-forced, so the key keeps fingerprints from leaking arguments through traces or the store. TraceGap's C3 check ("no secret argument leaked") is extended to fingerprints.

## 9. Parallel tool calls

- Every call in a parallel batch gets its own action and its own claim. There is no batch-level transaction, because external effects can't be rolled back as a group.
- A crash mid-batch leaves some actions `prepared`, some `dispatched` and some finalized. Reconciliation handles each one independently (§6.4).
- Two calls in the **same batch** with the same fingerprint go through the re-issue guard in model order. The first creates the action, and the second is handled by policy. (Today both would run.)
- Summaries report per action, so a partial batch reads as "2 applied, 1 unknown," not as one failure.

## 10. Edge cases

| # | Edge | Expected behavior |
|---|---|---|
| E1 | Timeout after the provider accepted (S1) | `unknown` / timeout; the model is told it's unknown |
| E2 | Model re-issues under a new call ID (S2) | Guard blocks or reuses per policy; one charge |
| E3 | Handled exception after dispatch (S3) | `unknown` / error_after_dispatch |
| E4 | Handled exception before dispatch | `not_applied` / failed_before_dispatch (needs `dispatching()`) |
| E5 | Cancel after dispatch (S4) | `unknown` / cancelled_after_dispatch |
| E6 | Cancel before invocation | `not_applied` |
| E7 | Tool keeps running after cancellation and finishes | Late receipt is recorded; effect becomes `applied`; `action_updated` emitted if still streaming |
| E8 | Output guardrail rejects after the effect | #6751 says `rejected`; action says `applied` |
| E9 | `on_invoke_tool` wrapper returns a fallback without calling the inner tool | No `dispatching()` call, so `not_applied`; documented |
| E10 | Wrapper swallows an exception raised after dispatch | Inner `dispatching()` was called, so `unknown`, even though #6751 says `succeeded` |
| E11 | Worker crash after claim, before dispatch | `prepared`; resume dispatches once under the original approval |
| E12 | Crash after dispatch, before receipt | Lookup only (at-most-once); reuse key (at-least-once) |
| E13 | Crash after receipt, before finalize | Finalize `applied` on resume |
| E14 | Two workers resume the same run | Atomic claim and fencing tokens; one reconciles, the other sees `Existing` |
| E15 | A worker's lease expires mid-dispatch and it later returns | Its finalize is rejected (stale token); the taking-over worker's lookup decides |
| E16 | Lookup returns empty because the API is down | `Unavailable`; stays `unknown` |
| E17 | Lookup returns empty because of indexing lag | `Incomplete`; stays `unknown` |
| E18 | Worker records dispatch at 95 (provider time 100), lookup covers through 97 | With `skew_margin = 5`, coverage falls short of 100. The effect stays `unknown`. |
| E19 | Lookup finds a record that doesn't match the fingerprint | `binding_failure`; stays `unknown`; `reconcile_required` |
| E20 | Lookup budget exhausted | `reconcile_required` interruption |
| E21 | Deliberate identical repeat | Policy `allow` or a callable; separate actions, both counted |
| E22 | Arguments changed after approval | New fingerprint, so new approval required |
| E23 | Resume after the approval expired | Re-ask; no dispatch |
| E24 | Child agent action unknown; parent call "succeeded" | Parent action aggregates to `unknown` |
| E25 | Parallel batch, partial crash | Per-action recovery; the summary shows the mix |
| E26 | Same fingerprint twice in one batch | Guard in model order |
| E27 | User re-asks in a new run after a timeout | Session-scoped dedup with a store (§6.8) |
| E28 | JSON checkpoint and restore with actions in flight | Action IDs in `RunState`, state in the store |
| E29 | Idempotency key reused by the provider for a different request | Provider-dependent; binding check catches the mismatch |
| E30 | Undeclared tool | No action; identical to today |
| E31 | Call IDs from the model are untrusted or colliding (see #6617) | Action IDs come from the runner and don't depend on call IDs |

## 11. Reporting

- Count **actions, not attempts**, a point @VoiceScapee raised on #6735. An at-least-once action with three attempts and one receipt is one applied action.
- A run summary has four rows: `applied`, `not_applied`, `unknown` and `reconcile_required`. `unknown` is never folded into failed.
- Each record states its delivery policy, so a reader can tell "unknown under at-most-once, so do not resend" from "unknown under at-least-once, so safe to resend with the same key."

## 12. Security and privacy

- Records, spans and events hold no arguments, outputs or receipt values. Only IDs, states, causes and keyed fingerprints.
- Fingerprints are keyed (§8), and the key is never written to the store or to traces.
- The store holds lookup keys and fingerprints, which may be sensitive. The protocol docs should call for encryption at rest and a retention period. The reference SQLite store gets a `purge_before(ts)` method.
- Model-provided call IDs and tool names stay untrusted, as #6751's docstring says. Action identity never derives from them.

## 13. Compatibility

- Everything is opt-in through `side_effect=`. Undeclared tools: no behavior change, no new fields.
- #6751's `ToolExecutionRecord` is unchanged. One new rejection reason, `duplicate_action`, appears only for declared tools with the guard active.
- `get_tool_actions` is a new export, so it is additive.
- The model-visible message changes only for declared tools.

## 14. Test plan

The tests extend TraceGap's existing #6751 check, where each tool's own log is the ground truth, with a fake provider ledger, a scripted model and fault injection.

**Crash-point matrix.** Each point is run under both delivery policies and both side-effect classes, streamed and non-streamed:

| Point | Crash injected | Expected after resume |
|---|---|---|
| P0 | before claim | No action; the call is re-planned by the model |
| P1 | after claim, before dispatch | `not_applied`, then one dispatch |
| P2 | after dispatch, provider rules out late delivery and confirms no effect | Lookup returns `Absent` with sufficient coverage, so `not_applied`. No re-send under at-most-once without a new action. |
| P3 | after the provider commits, before the worker gets the receipt | `Found` with a bound receipt gives `applied`. Exactly one provider record. |
| P4 | after receipt, before finalize | `applied`; no lookup needed |
| P5 | after finalize | No-op |

**Delayed delivery.** Pause the original request before it commits. Let a lookup cover dispatch plus the skew margin and return empty. Assert `Incomplete` and `unknown` before applying the delivery policy in §6.4. Exercise each order independently in the fake provider.

| Provider events after the empty read | Expected lookup and effect |
|---|---|
| Close the action, then release the pending request | The provider rejects the late write. A complete read through closure gives `Absent` and `not_applied`. The ledger stays empty. |
| Commit the request, then close the action | The earlier empty read cannot establish absence. A fresh lookup returns the original bound receipt and `applied`. The ledger has one record. |
| Close the action, but serve a snapshot taken before closure | An empty snapshot stays `Incomplete` and the effect stays `unknown` until coverage catches up. |

**Further cases:**

- S1–S4 and E1–E31, each as an assertion;
- lookups that return `Unavailable` or `Incomplete`, or have clock skew;
- binding mismatch;
- nested approval and resume with child actions;
- a parallel batch with a mid-batch crash;
- two workers racing.

**Invariants checked in every case:**

- **I1.** The provider ledger never holds more records than the action's policy allows: one for at-most-once, deduplicated by key for at-least-once.
- **I2.** An `applied` effect always has a provider record. A `not_applied` effect never does.
- **I3.** `unknown` is never reported as `failed` or `cancelled` in the action layer.
- **I4.** No argument values appear in records, spans or fingerprints (C3).
- **I5.** Every model call ID for a declared tool maps to exactly one action.

## 15. Phasing and size (estimates)

| Phase | Contents | Estimated size |
|---|---|---|
| 1 | `side_effect` and `delivery`, `ctx.action` (ID, `dispatching()`, `record_receipt`), effect states, status mapping, re-issue guard, model messages, `get_tool_actions`, span attributes, stream event | ~400–800 lines including tests |
| 2 | `ActionStore` protocol plus in-memory and SQLite stores, write-ahead, leases, lookups, binding, reconciliation on resume, approval TTL, session-scoped dedup, nested aggregation | ~800–1,500 lines including tests |

Phase 1 is useful on its own: S1–S4 are fixed in-process without any storage.

## 16. Open questions

1. Should the parent agent-as-tool action aggregate child effects (§7), or only link them and leave aggregation to apps?
2. Should `side_effect` live on `function_tool`, or be inferred from `needs_approval=True` by default? Inference is convenient, but it conflates two concerns.
3. Should the default re-issue policy for `non_idempotent` be `block` or `approve`? `block` is safer for unattended agents, while `approve` is friendlier for chat UIs.
4. Should the dispatch boundary be inferred for MCP tools (the MCP request is sent at invocation), so MCP side-effecting tools get phase 1 without code changes?
5. How should `skew_margin` default? A fixed value (e.g. 5 s), or required whenever a lookup returns `Absent`?
6. Should `reconcile_required` reuse the approval interruption type or be a new interruption kind?

## 17. Credits

- **#6751 / #6735:** Mark Stuart (@markstuart-oai) implemented and reworked tool execution records, kept the runner's view separate from the external effect, and documented the limits this proposal builds on.
- **#6735 discussion:**
  - @gioherazo raised the nested-agent blind spot and the need for a pre-dispatch marker when a worker dies mid-call.
  - @VoiceScapee proposed recording the delivery policy, splitting empty lookups into failed / incomplete coverage / confirmed absence, canonical fingerprints with mismatches treated as binding failures, and counting actions rather than attempts.
  - @rikkoradcliff built and tested an app-side write-ahead prototype (claim-before-dispatch in SQLite, read-only lookup on resume) and stated the rule "retry the lookup, not the write."
- **This document and the TraceGap repros:** Pushkar Devanahalli Gopalakrishna. New here:
  - the in-run model re-issue case (S2) and its guard;
  - passing the action ID to the tool as an idempotency key;
  - the explicit dispatch boundary;
  - effects applied despite output-guardrail rejection;
  - the status mapping;
  - clock-skew margins on lookup coverage;
  - nested effect aggregation;
  - the crash-point test matrix.

## 18. References

- openai/openai-agents-python [#6735](https://github.com/openai/openai-agents-python/issues/6735): the original proposal and design discussion.
- openai/openai-agents-python [#6751](https://github.com/openai/openai-agents-python/pull/6751): tool execution records (`get_tool_executions`).
- openai/openai-agents-python [#6526](https://github.com/openai/openai-agents-python/pull/6526): call ID exposed to tracing processors.
- openai/openai-agents-python [#6619](https://github.com/openai/openai-agents-python/pull/6619): handling conflicting call IDs.
- TraceGap: [`analysis/pr6751/check_tool_execution_records.py`](../analysis/pr6751/check_tool_execution_records.py), [`findings/openai_agents_side_effect_gaps.py`](../findings/openai_agents_side_effect_gaps.py).
- Prior art: idempotency keys on payment APIs; the transactional-outbox pattern; at-least-once activities with heartbeats in durable-execution engines.
