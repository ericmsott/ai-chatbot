from flask import Flask, render_template, request
from openai import OpenAIError

from pipeline.graph import graph

app = Flask(__name__)


@app.get("/")
def landing_page():
    return render_template("ai_chatbot.html")


@app.post("/api/chat")
def chat():
    payload = request.get_json(silent=True)
    message = payload.get("message") if isinstance(payload, dict) else None

    if not isinstance(message, str) or not message.strip():
        return {"error": "Digite uma mensagem."}, 400

    try:
        result = graph.invoke({"message": message.strip()})
    except (OpenAIError, RuntimeError) as error:
        app.logger.warning("Falha ao gerar resposta do chat: %s", type(error).__name__)
        return {"error": "O chat está temporariamente indisponível."}, 503

    return {"reply": result["reply"]}
