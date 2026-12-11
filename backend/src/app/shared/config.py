from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "local"
    service_name: str = "workflow-studio-backend"
    service_version: str = "0.1.0"
    log_level: str = "INFO"
    otel_exporter_otlp_endpoint: str = ""
    otel_capture_genai_content: bool = False
    data_dir: Path = Path(".data")
    sandbox_url: str = "http://127.0.0.1:8081"
    mcp_bearer_token: str = ""
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # LLM backend selector:
    # - claude_sdk: Anthropic Claude Agent SDK (uses local `claude` CLI login or ANTHROPIC_API_KEY)
    # - openai_compat: OpenAI-compatible HTTP endpoint (requires LLM_API_KEY)
    # - mock: Deterministic offline mock (used in automated tests)
    llm_backend: Literal["claude_sdk", "openai_compat", "mock"] = "claude_sdk"
    claude_default_model: str = "claude-sonnet-5-5"
    claude_max_concurrency: int = 2
    claude_cli_path: str = ""

    # Optional OpenAI-compatible LLM endpoint (Gemini / OpenAI / LiteLLM / Ollama)
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_default_model: str = "gemini-2.5-flash"

    # Optional GCP production integration
    firestore_project_id: str = ""
    cloud_tasks_queue: str = ""
    worker_base_url: str = ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
