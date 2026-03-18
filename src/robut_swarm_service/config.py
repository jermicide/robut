from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "Robut Agent Runtime"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_api_key: str = "ollama"
    planner_model: str = "qwen2.5:14b"
    specialist_model: str = "deepseek-coder-v2"
    coder_model: str = "qwen2.5-coder"
    reviewer_model: str = "deepseek-coder-v2"
    local_fallback_models: str = "qwen2.5-coder,deepseek-coder-v2,qwen2.5:14b"
    request_timeout_seconds: float = 120.0
    runtime_timeout_seconds: float = Field(default=45.0, alias="SWARM_TIMEOUT_SECONDS")
    runtime_max_turns: int = Field(default=12, alias="SWARM_MAX_TURNS")
    model_temperature: float = 0.2
    model_max_tokens: int = 4096

    def role_models(self) -> dict[str, str]:
        return {
            "planner": self.planner_model,
            "specialist": self.specialist_model,
            "coder": self.coder_model,
            "reviewer": self.reviewer_model,
        }

    def fallback_model_list(self) -> list[str]:
        return [model.strip() for model in self.local_fallback_models.split(",") if model.strip()]

    def required_models(self) -> list[str]:
        models: list[str] = []
        for model in [*self.role_models().values(), *self.fallback_model_list()]:
            if model not in models:
                models.append(model)
        return models


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
