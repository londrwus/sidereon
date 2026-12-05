from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
BACKEND = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", BACKEND / ".env"), extra="ignore")

    app_name: str = "Sidereon"
    database_path: Path = BACKEND / "sidereon.db"
    redis_url: str | None = None

    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-haiku-5-5"
    openai_api_key: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    mongodb_ai_api_key: str | None = None  # Voyage AI models served via MongoDB (embeddings + rerank)
    voyage_base_url: str = "https://ai.mongodb.com/v1"
    voyage_rerank_model: str = "rerank-2.5-lite"
    voyage_embed_model: str = "voyage-3.5-lite"

    helius_api_key: str | None = None
    sidereon_secret_key: str | None = None  # Fernet key or passphrase for credentials at rest (else a local key file)
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    solana_cluster: str = "devnet"

    market_refresh_seconds: int = 300
    market_ingest_limit: int = 1500
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    http_timeout_seconds: float = 12.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
