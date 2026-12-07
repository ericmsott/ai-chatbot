from openai import OpenAI


def create_client() -> OpenAI:
    """Cria um cliente que lê OPENAI_API_KEY do ambiente."""
    return OpenAI()
