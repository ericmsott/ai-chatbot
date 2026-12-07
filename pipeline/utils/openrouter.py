import os

from openai import OpenAI


def create_client() -> OpenAI:
    """Cria um cliente compatível com a API Chat Completions do OpenRouter."""
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("Defina OPENROUTER_API_KEY no ambiente.")

    return OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1")
