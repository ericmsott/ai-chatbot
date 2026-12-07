from flask import Flask, render_template, request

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

    return {"reply": f"Recebi sua mensagem: {message.strip()}"}
