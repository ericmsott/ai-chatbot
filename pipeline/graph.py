import os
import re
from typing import Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from pipeline.persona import STORE_PERSONA
from pipeline.utils import openai, openrouter


HISTORY_LIMIT = 12
INTRODUCTION = re.compile(
    r"\b(?:meu nome (?:é|e)|pode me chamar de|me chamo)"
    r"\s+([^.!?,;:\n]+)",
    re.IGNORECASE,
)


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class ChatState(TypedDict, total=False):
    message: str
    reply: str
    customer_name: str
    account_name: str
    history: list[ChatMessage]


def find_customer_name(message: str) -> str:
    match = INTRODUCTION.search(message)
    if not match:
        return ""
    name = re.split(r"\s+(?:e|mas)\s+", match[1], maxsplit=1, flags=re.IGNORECASE)[0]
    name = " ".join(name.split())
    if len(name) <= 80 and re.fullmatch(r"[^\W\d_]+(?:[ '\-’][^\W\d_]+)*", name):
        return name
    return ""


def reply_to_message(message: str, history: list[ChatMessage], name: str) -> str:
    provider = os.getenv("CHAT_PROVIDER", "simulated").strip().lower()
    if provider == "simulated":
        return f"Recebi sua mensagem: {message}"

    clients = {"openai": openai.create_client, "openrouter": openrouter.create_client}
    create_client = clients.get(provider)
    model = os.getenv("CHAT_MODEL", "").strip()
    if create_client is None or not model:
        raise RuntimeError("Configure CHAT_PROVIDER e CHAT_MODEL.")

    prompt = STORE_PERSONA
    if name:
        prompt += f"\nNome informado pelo cliente nesta conversa: {name}."
    with create_client() as client:
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt},
                *history,
                {"role": "user", "content": message},
            ],
        )
    if completion.choices:
        reply = completion.choices[0].message.content
        if reply and reply.strip():
            return reply.strip()
    raise RuntimeError("O provedor retornou uma resposta vazia.")


def generate_reply(state: ChatState) -> ChatState:
    message = state["message"]
    name = state.get("account_name") or find_customer_name(message) or state.get("customer_name", "")
    history = state.get("history", [])
    reply = reply_to_message(message, history, name)
    return {
        "reply": reply,
        "customer_name": name,
        "history": [
            *history,
            {"role": "user", "content": message},
            {"role": "assistant", "content": reply},
        ][-HISTORY_LIMIT:],
    }


def build_graph():
    builder = StateGraph(ChatState)
    builder.add_node("generate_reply", generate_reply)
    builder.add_edge(START, "generate_reply")
    builder.add_edge("generate_reply", END)
    return builder.compile(checkpointer=InMemorySaver())


graph = build_graph()
