"""A real LangGraph node with a local deterministic scorer and a conditional review route."""

from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from bridge import check_order


class State(TypedDict, total=False):
    task_id: str
    proposal: dict
    audit: dict
    queue: str


def evaluate(state: State):
    return {"audit": check_order(state["task_id"], state.get("proposal"))}


def route(state: State):
    score = state["audit"]["outcomes"]["adaptive"]
    return "review" if score != "success" or state["audit"]["action"] == "review" else "archive"


flow = StateGraph(State)
flow.add_node("evaluate", evaluate)
flow.add_node("review", lambda state: {"queue": "review"})
flow.add_node("archive", lambda state: {"queue": "archive"})
flow.add_edge(START, "evaluate")
flow.add_conditional_edges("evaluate", route, {"review": "review", "archive": "archive"})
flow.add_edge("review", END)
flow.add_edge("archive", END)
graph = flow.compile()


if __name__ == "__main__":
    result = graph.invoke({"task_id": "T10-W16-1"})
    assert result["queue"] == "review"
    print(result["audit"]["task"], result["queue"])
