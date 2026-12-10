from langchain_ollama import ChatOllama

from app.config import get_settings


def get_llm(temperature: float = 0.0) -> ChatOllama:
    """Single place to build the LLM. Swap providers here, nowhere else."""
    s = get_settings()

    client_kwargs: dict = {"timeout": 180}  # local small models can be slow
    if s.ollama_api_key:
        client_kwargs["headers"] = {
            "Authorization": f"Bearer {s.ollama_api_key.get_secret_value()}"
        }

    return ChatOllama(
        model=s.ollama_model,
        base_url=s.ollama_base_url,
        temperature=temperature,
        num_ctx=s.ollama_num_ctx,          # context window; the cause of your earlier failure
        num_predict=s.ollama_num_predict,  # cap on output tokens
        reasoning=False,                   # disable "thinking" so JSON output stays clean
        client_kwargs=client_kwargs,
    )