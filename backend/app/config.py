from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    app_name: str = "RAG-Based AI Teaching Assistant"
    app_env: str = "development"
    backend_host: str = "0.0.0.0"
    backend_port: int = 7860

    # Groq API
    groq_api_key: str = ""
    groq_whisper_model: str = "whisper-large-v3-turbo"
    groq_chat_model: str = "llama-3.1-8b-instant"

    # Supabase (PostgreSQL + pgvector + Storage)
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_db_url: str = ""
    supabase_storage_bucket: str = "lecture-videos"

    # CORS
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"
    )

    # RAG & Embeddings
    fastembed_model: str = "BAAI/bge-small-en-v1.5"
    rag_min_similarity: float = 0.28
    llm_max_tokens: int = 500

    # Authentication (HMAC-SHA256 Bearer tokens)
    auth_secret_key: str = ""
    auth_token_expire_hours: int = 168

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]
        return origins or ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
