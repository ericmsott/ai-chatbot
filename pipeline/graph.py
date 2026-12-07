import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from pipeline.persona import STORE_PERSONA
from pipeline.utils import openai, openrouter


class ChatState(TypedDict, total=False):
    message: str
    reply: str


def generate_reply(state: ChatState) -> dict[str, str]:
    message = state["message"]
    provider = os.getenv("CHAT_PROVIDER", "simulated").strip().lower()
    if provider == "simulated":
        return {"reply": f"Recebi sua mensagem: {message}"}

    clients = {"openai": openai.create_client, "openrouter": openrouter.create_client}
    create_client = clients.get(provider)
    model = os.getenv("CHAT_MODEL", "").strip()
    if create_client is None or not model:
        raise RuntimeError("Configure CHAT_PROVIDER e CHAT_MODEL.")

    with create_client() as client:
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": STORE_PERSONA},
                {"role": "user", "content": message},
            ],
        )
    if completion.choices:
        reply = completion.choices[0].message.content
        if reply and reply.strip():
            return {"reply": reply.strip()}
    raise RuntimeError("O provedor retornou uma resposta vazia.")


def build_graph():
    builder = StateGraph(ChatState)
    builder.add_node("generate_reply", generate_reply)
    builder.add_edge(START, "generate_reply")
    builder.add_edge("generate_reply", END)
    return builder.compile()


graph = build_graph()
