from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class ChatState(TypedDict, total=False):
    message: str
    reply: str


def generate_reply(state: ChatState) -> dict[str, str]:
    return {"reply": f"Recebi sua mensagem: {state['message']}"}


def build_graph():
    builder = StateGraph(ChatState)
    builder.add_node("generate_reply", generate_reply)
    builder.add_edge(START, "generate_reply")
    builder.add_edge("generate_reply", END)
    return builder.compile()


graph = build_graph()
