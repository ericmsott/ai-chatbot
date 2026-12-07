import csv
import os
from pathlib import Path
from secrets import token_hex
from typing import TypedDict
from uuid import uuid4

from flask import Flask, redirect, render_template, request, session, url_for
from openai import OpenAIError

from pipeline.graph import graph

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or token_hex(32)
DATA_DIR = Path(__file__).resolve().parent / "data"


class Customer(TypedDict):
    id: str
    name: str


def load_customers() -> dict[str, Customer]:
    customers = {}
    for source in sorted(DATA_DIR.glob("* - customers.csv")):
        with source.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                email = (row.get("email") or "").strip().casefold()
                name = (row.get("name") or "").strip()
                customer_id = (row.get("customer_id") or "").strip()
                if email and name and customer_id:
                    customers.setdefault(email, {"id": customer_id, "name": name})
    return customers


def clear_conversation() -> None:
    thread_id = session.pop("chat_thread_id", None)
    if thread_id:
        graph.checkpointer.delete_thread(thread_id)


@app.get("/")
def landing_page():
    name = session.get("customer_name")
    if not name or not session.get("customer_id"):
        return render_template("ai_chatbot.html", email=next(iter(load_customers()), ""))

    thread_id = session.setdefault("chat_thread_id", uuid4().hex)
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    return render_template(
        "ai_chatbot.html", customer_name=name, history=state.values.get("history", []),
    )


@app.post("/login")
def login():
    email = request.form.get("email", "").strip().casefold()
    customers = load_customers()
    if not customers:
        return render_template(
            "ai_chatbot.html", email=email, error="O cadastro está indisponível.",
        ), 503
    customer = customers.get(email)
    if not customer:
        return render_template(
            "ai_chatbot.html", email=email, error="Use um e-mail cadastrado para entrar.",
        ), 400

    clear_conversation()
    session.clear()
    session["customer_name"] = customer["name"]
    session["customer_id"] = customer["id"]
    return redirect(url_for("landing_page"), code=303)


@app.post("/logout")
def logout():
    clear_conversation()
    session.clear()
    return redirect(url_for("landing_page"), code=303)


@app.post("/api/chat/reset")
def reset_chat():
    if not session.get("customer_id"):
        return {"error": "Entre com seu e-mail para iniciar uma conversa."}, 401
    clear_conversation()
    session["chat_thread_id"] = uuid4().hex
    return "", 204


@app.post("/api/chat")
def chat():
    name = session.get("customer_name")
    customer_id = session.get("customer_id")
    if not name or not customer_id:
        return {"error": "Entre com seu e-mail para conversar."}, 401

    payload = request.get_json(silent=True)
    message = payload.get("message") if isinstance(payload, dict) else None

    if not isinstance(message, str) or not message.strip():
        return {"error": "Digite uma mensagem."}, 400

    thread_id = session.setdefault("chat_thread_id", uuid4().hex)
    try:
        result = graph.invoke(
            {"message": message.strip(), "account_name": name, "customer_id": customer_id},
            {"configurable": {"thread_id": thread_id}},
        )
    except (OpenAIError, RuntimeError) as error:
        app.logger.warning("Falha ao gerar resposta do chat: %s", type(error).__name__)
        return {"error": "O chat está temporariamente indisponível."}, 503

    return {"reply": result["reply"]}
