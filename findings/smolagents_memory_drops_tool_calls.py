"""smolagents: a step's tool calls vanish from memory when any call in the step fails or is
rejected, and calls that share an id in one response are silently dropped."""
from smolagents import ToolCallingAgent, tool
from smolagents.models import ChatMessage, ChatMessageToolCall, MessageRole, Model

try:
    from smolagents.models import ChatMessageToolCallFunction
except ImportError:  # older releases
    from smolagents.models import ChatMessageToolCallDefinition as ChatMessageToolCallFunction

executed: list[str] = []


@tool
def lookup(city: str) -> str:
    """Looks up a city.

    Args:
        city: The city name.
    """
    executed.append(city)
    if city == "nowhere":
        raise ValueError("unknown city")
    return f"found {city}"


class Scripted(Model):
    def __init__(self, first_step):
        super().__init__(model_id="scripted")
        self.steps = [first_step, [("final_answer", {"answer": "done"}, "final")]]

    def generate(self, messages, stop_sequences=None, response_format=None, tools_to_call_from=None, **kw):
        calls = self.steps.pop(0) if self.steps else [("final_answer", {"answer": "done"}, "final")]
        return ChatMessage(
            role=MessageRole.ASSISTANT,
            content="",
            tool_calls=[
                ChatMessageToolCall(function=ChatMessageToolCallFunction(name=n, arguments=a), id=i, type="function")
                for n, a, i in calls
            ],
        )


def run(label, first_step):
    executed.clear()
    agent = ToolCallingAgent(tools=[lookup], model=Scripted(first_step), max_steps=4, verbosity_level=0)
    agent.run("go")
    step = agent.memory.steps[1]
    recorded = [(c.name, c.id) for c in (step.tool_calls or [])] if step.tool_calls is not None else None
    print(f"{label}: executed={executed} memory tool_calls={recorded} error={type(step.error).__name__ if step.error else None}")


run("one call fails   ", [("lookup", {"city": "paris"}, "c1"), ("lookup", {"city": "nowhere"}, "c2")])
run("unknown tool     ", [("no_such_tool", {}, "c1")])
run("missing argument ", [("lookup", {}, "c1")])
run("duplicate ids    ", [("lookup", {"city": "paris"}, "dup"), ("lookup", {"city": "rome"}, "dup")])
