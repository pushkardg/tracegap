"""LangGraph ToolNode: a call to an unknown tool returns an error ToolMessage, but no tool callback fires."""
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode


@tool
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


class Log(BaseCallbackHandler):
    def __init__(self): self.events = []
    def on_tool_start(self, serialized, input_str, **kw): self.events.append(("start", serialized.get("name")))
    def on_tool_end(self, output, **kw): self.events.append(("end",))
    def on_tool_error(self, error, **kw): self.events.append(("error", type(error).__name__))


g = StateGraph(MessagesState)
g.add_node("tools", ToolNode([add]))
g.add_edge(START, "tools")
app = g.compile()
for label, call in [("bad args", {"name": "add", "args": {"a": "x"}, "id": "c1"}),
                    ("unknown ", {"name": "no_such_tool", "args": {}, "id": "c2"})]:
    log = Log()
    out = app.invoke({"messages": [AIMessage("", tool_calls=[call])]}, config={"callbacks": [log]})
    msg = out["messages"][-1]
    print(f"{label}: ToolMessage status={msg.status!r}; tool callbacks={log.events}")
