import os
from secrets import token_hex
from uuid import uuid4

from flask import Flask, render_template, request, session
from openai import OpenAIError

from pipeline.graph import graph

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or token_hex(32)


@app.get("/")
def landing_page():
    thread_id = session.setdefault("chat_thread_id", uuid4().hex)
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    return render_template("ai_chatbot.html", history=state.values.get("history", []))


@app.post("/api/chat/reset")
def reset_chat():
    thread_id = session.get("chat_thread_id")
    if thread_id:
        graph.checkpointer.delete_thread(thread_id)
    session["chat_thread_id"] = uuid4().hex
    return "", 204


@app.post("/api/chat")
def chat():
    payload = request.get_json(silent=True)
    message = payload.get("message") if isinstance(payload, dict) else None

    if not isinstance(message, str) or not message.strip():
        return {"error": "Digite uma mensagem."}, 400

    thread_id = session.setdefault("chat_thread_id", uuid4().hex)
    try:
        result = graph.invoke(
            {"message": message.strip()},
            {"configurable": {"thread_id": thread_id}},
        )
    except (OpenAIError, RuntimeError) as error:
        app.logger.warning("Falha ao gerar resposta do chat: %s", type(error).__name__)
        return {"error": "O chat está temporariamente indisponível."}, 503

    return {"reply": result["reply"]}
