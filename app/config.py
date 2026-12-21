from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All config comes from environment variables / .env, never hardcoded."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    ollama_num_ctx: int = 8192
    ollama_num_predict: int = 2048
    ollama_api_key: SecretStr | None = None  # only for Ollama cloud

    demo_api_key: SecretStr | None = None    # if set, /reviews endpoints require X-API-Key
    rate_limit_per_hour: int = 20            # uploads per client IP per hour
    max_active_reviews: int = 2              # concurrent reviews using the LLM
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()