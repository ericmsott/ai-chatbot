from flask import Flask, render_template

app = Flask(__name__)


@app.get("/")
def landing_page():
    return render_template("ai_chatbot.html")
