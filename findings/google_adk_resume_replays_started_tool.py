"""Google ADK: resuming an invocation whose process died inside a tool re-runs the tool.

The tool records its side effect, then the process "crashes" before the function
response event is saved. On resume, ADK treats the call as never executed and
replays it, so the side effect happens twice.
"""
import asyncio

from google.adk.agents import LlmAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

charges: list[str] = []
crash_next = {"value": True}


class SimulatedCrash(BaseException):
    """Stands in for the process being killed (SIGKILL, OOM, deploy)."""


async def charge_card(order_id: str) -> str:
    """Charges the customer's card for an order."""
    charges.append(order_id)  # the side effect happens here
    if crash_next["value"]:
        crash_next["value"] = False
        raise SimulatedCrash()  # process dies before the response event is saved
    return f"charged {order_id}"


class Scripted(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):
        answered = any(
            p.function_response for c in llm_request.contents for p in (c.parts or [])
        )
        if answered:
            parts = [types.Part(text="done")]
        else:
            parts = [types.Part(function_call=types.FunctionCall(
                id="call-1", name="charge_card", args={"order_id": "A-1042"}))]
        yield LlmResponse(content=types.Content(role="model", parts=parts), turn_complete=True)


async def main():
    sessions = InMemorySessionService()
    agent = LlmAgent(name="billing", model=Scripted(model="scripted"), tools=[charge_card])
    app = App(name="app", root_agent=agent, resumability_config=ResumabilityConfig(is_resumable=True))
    session = await sessions.create_session(app_name="app", user_id="u")
    msg = types.Content(role="user", parts=[types.Part(text="charge order A-1042")])

    invocation_id = None
    try:
        async for event in Runner(app=app, session_service=sessions).run_async(
            user_id="u", session_id=session.id, new_message=msg
        ):
            invocation_id = event.invocation_id
    except BaseException as exc:  # noqa: BLE001 - the simulated crash
        print("first run died:", type(exc).__name__)

    # A fresh runner, as after a restart, resumes the same invocation.
    async for event in Runner(app=app, session_service=sessions).run_async(
        user_id="u", session_id=session.id, invocation_id=invocation_id
    ):
        pass

    print("charges:", charges)
    print("DUPLICATE SIDE EFFECT" if len(charges) > 1 else "charged once")


asyncio.run(main())
