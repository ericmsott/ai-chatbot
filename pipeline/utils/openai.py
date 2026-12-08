from openai import OpenAI


def create_client() -> OpenAI:
    """Create a client that reads OPENAI_API_KEY from the environment."""
    return OpenAI()
