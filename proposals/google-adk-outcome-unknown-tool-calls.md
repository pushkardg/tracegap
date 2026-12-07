# Proposal: tell "never ran" from "outcome unknown" when ADK resumes a tool call

Author: Pushkar Devanahalli Gopalakrishna (GitHub `pushkardg`)
Status: design proposal, not yet discussed with maintainers
Date: 7 December 2026
Applies to: google/adk-python, resumable invocations (`ResumabilityConfig(is_resumable=True)`)

## Problem

When a resumable invocation is resumed, ADK replays every function call that has no matching function response event (`ResumeAction.REPLAY_CALLS` in `flows/llm_flows/core/_resume.py`). The code and docs call these calls "never executed". But there are two different situations behind a missing response:

1. **The tool never started.** For example, the process stopped after the model's function call event was saved but before the tool ran. Replaying is correct.
2. **The tool started, and the process stopped before its response was saved.** For example, a crash, an OOM kill or a deploy mid-call. The tool may have completed its side effect. Replaying runs it again.

ADK can't tell these apart today, because nothing is recorded when a tool starts. `ResumabilityConfig` documents the consequence: tools have to be idempotent, since resumption is only at-least-once. The resume docs describe the same behavior: if an agent ran tools A and B and then failed during tool C, the system reinstates the results from A and B and re-runs the tool C request.

For tools with side effects (charging a card, sending an email, filing a ticket, running a deployment), "make every tool idempotent" isn't always possible: many external APIs have no idempotency support. And the application gets no signal that this particular call might have run already.

## Reproduction

`findings/google_adk_resume_replays_started_tool.py` (no API key needed): a scripted model calls `charge_card`, and the tool records its side effect. Then a `BaseException` stands in for the process being killed before the response event is saved. A fresh `Runner` resumes the same invocation.

```
first run died: SimulatedCrash
Dropping function calls with no matching function response: ['call-1']
charges: ['A-1042', 'A-1042']
DUPLICATE SIDE EFFECT
```

The result is the same on google-adk 2.16.0 and on `main` at `70ea649`.

## Background

This is the problem formalized in "Tool-Call Completeness Boundaries in LLM Agent Frameworks" (P. D. Gopalakrishna, IEEE SSCI 2027, to appear). From the event log alone, a framework can't distinguish a call that never started from one whose effect happened but wasn't recorded. A start marker written before the tool runs is the minimum extra state that makes the two cases distinguishable. TraceGap (https://github.com/pushkardg/tracegap) measures the same gap in nine frameworks' traces.

## Proposed design

### 1. Record that a tool started (opt-in)

In a resumable invocation, before running a tool whose resume policy isn't `replay` (see 2), append a small, non-content event to the session:

```python
Event(
    invocation_id=...,
    author=agent.name,
    branch=...,
    custom_metadata={"adk:tool_started": {"function_call_id": "call-1", "tool_name": "charge_card"}},
)
```

- It uses `custom_metadata` with an `adk:` key, following `adk:tool_display_names`, so `Event` doesn't change.
- It's written and persisted before the tool body runs. A session service write per call is the cost, which is why it's opt-in and only for tools that ask for it.
- No content, so it isn't sent to the model and doesn't affect `_rearranger`.

### 2. A resume policy for calls whose outcome is unknown

```python
class ResumabilityConfig(BaseModel):
    is_resumable: bool = False
    uncertain_tool_call_policy: Literal["replay", "error_response", "confirm"] = "replay"
```

with a per-tool override:

```python
FunctionTool(charge_card, uncertain_resume_policy="confirm")
```

When `_unexecuted_calls_event` finds a call with no response, the resume logic now checks for a matching `adk:tool_started` event:

| Start marker? | Response? | Meaning | Action |
|---|---|---|---|
| no | no | never ran | replay (unchanged) |
| yes | yes | completed | nothing to do (unchanged) |
| yes | no | **outcome unknown** | apply the policy |

Policies for an outcome-unknown call:
- **`replay`** (default): today's behavior. Nothing changes for existing apps.
- **`error_response`**: don't run the tool. Write a function response telling the model what happened, e.g. `{"error": "outcome_unknown", "detail": "The tool started before the invocation was interrupted and may have completed. It was not run again."}`. The model can then check status with another tool or tell the user.
- **`confirm`**: don't run the tool. Request confirmation through ADK's existing tool confirmation flow, so a person decides whether to run it again. That reuses `ToolConfirmation` and the existing pause and resume path, with no new UI.

### 3. Document the idempotency key that already exists

`tool_context.function_call_id` is stable across replay: the resumed call keeps id `call-1`. That makes it a natural idempotency key for external APIs that support one. The resume docs could say so in one paragraph, next to the at-least-once note.

## Compatibility

- The default is `replay` and start markers are only written when a policy other than `replay` applies, so existing apps see no new events and no behavior change.
- No new fields on `Event`, only an `adk:` metadata key.
- It only applies to resumable invocations.

## Implementation sketch

- `flows/llm_flows/tools/_caller.py`: before the tool body runs, if the effective policy isn't `replay`, enqueue and persist the start marker event.
- `flows/llm_flows/core/_resume.py`: in `_unexecuted_calls_event`, split unanswered calls into "never ran" and "started" using the markers in `later_events`, and return the second group separately so the flow can apply the policy.
- `flows/llm_flows/base_llm_flow.py`: where `REPLAY_CALLS` is handled, replay the "never ran" calls as today and apply the policy to the "started" ones.
- `apps/_configs.py` and `tools/function_tool.py`: the new settings.

## Tests

1. Crash before the tool starts, then resume: the call is replayed once (unchanged).
2. Crash after the start marker, with policy `replay`: replayed (unchanged).
3. Same, with policy `error_response`: the tool isn't run again, and the model receives the outcome-unknown response.
4. Same, with policy `confirm`: the invocation pauses with a confirmation request. Approve and the tool runs; reject and it doesn't.
5. Parallel calls where one completed and one only started: only the started one gets the policy.
6. A non-resumable invocation, or the default policy: no start marker events are written.
7. The per-tool override beats the app setting.

## Open questions for maintainers

1. Should the start marker be an event, or an `EventActions` state delta so it rides on an existing write? An event is simpler and works with every session service.
2. Is `confirm` worth including in the first version, or start with `replay` and `error_response`?
3. Should a long-running tool's existing behavior (no response written when it starts) be left out of this design entirely? I think yes.

I can't sign the CLA at the moment, so I can't open a PR myself, but I'm happy to write the implementation and tests as a patch that you can apply or adapt.
