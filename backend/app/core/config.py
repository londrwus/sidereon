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
    anthropic_effort: str = "xhigh"  # low | medium | high | xhigh | max
    openai_api_key: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    mongodb_ai_api_key: str | None = None  # Voyage AI models served via MongoDB (embeddings + rerank)
    voyage_base_url: str = "https://ai.mongodb.com/v1"
    voyage_rerank_model: str = "rerank-2.5-lite"
    voyage_embed_model: str = "voyage-3.5-lite"

    helius_api_key: str | None = None
    # CoinGecko API (app/providers/prices/coingecko.py): prices, history and Solana on-chain pool data.
    # Unset = the keyless public API (prices and history only, throttled; no on-chain liquidity).
    coingecko_api_key: str | None = None
    coingecko_tier: str = "pro"  # pro (Analyst/Lite/Pro plans: pro-api.coingecko.com) | demo (free Demo key)
    finnhub_api_key: str | None = None  # news for the monitor's "why" lines (else GDELT)
    sidereon_secret_key: str | None = None  # Fernet key or passphrase for credentials at rest (else a local key file)
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    solana_cluster: str = "devnet"

    # World prediction markets (docs.world.xyz): unset key = World rows hidden, trading shown as "connecting soon"
    world_api_key: str | None = None
    world_fee_account: str | None = None  # builder fee: an existing CASH token account we own
    world_platform_fee_scale: int = 0  # 0..999, k = scale / 1000 in k * p * (1 - p) * contracts; 0 = off

    market_refresh_seconds: int = 300
    market_ingest_limit: int = 5000  # ~3.7k Polymarket (21 pages of events by 24h volume) + 25% Kalshi; World on top
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    public_base_url: str | None = None  # public https origin for Blinks / Solana Pay links (else the request host)
    http_timeout_seconds: float = 12.0

    # Solflare Notifications (app/services/notify_solflare.py): act-tier alerts inside the user's Solflare wallet.
    solflare_notify_key: str | None = None  # Basic auth credential from Solflare's notification dashboard; unset = off
    solflare_notify_url: str = "https://api.solana.cloud"
    solflare_notify_domain: str | None = None  # domain registered with Solflare (else PUBLIC_BASE_URL's host)
    solflare_watch_minutes: float = 15.0  # background autopilot runs for opted-in wallets while the app is closed

    # Telegram / WhatsApp alerts (app/services/notify_chat.py): autopilot messages in the user's chat app.
    telegram_bot_token: str | None = None  # from @BotFather; unset = Telegram off
    telegram_bot_username: str | None = None  # optional: read with getMe at startup
    telegram_webhook_secret: str | None = None  # optional: else derived from the token
    telegram_polling: bool = False  # force long polling even with a public PUBLIC_BASE_URL
    whatsapp_token: str | None = None  # Meta Cloud API access token; unset = WhatsApp off
    whatsapp_phone_id: str | None = None  # the sending phone number's ID (WhatsApp Manager → API setup)
    whatsapp_number: str | None = None  # the same number in international format, for wa.me links
    whatsapp_verify_token: str | None = None  # any string; also entered in Meta's webhook settings
    whatsapp_app_secret: str | None = None  # the Meta app secret: inbound payload signatures are checked with it
    whatsapp_template: str | None = None  # approved template with 2 body variables, for alerts outside 24 h
    whatsapp_template_lang: str = "en"
    chat_watch_minutes: float = 15.0  # background autopilot runs for sessions with a linked chat


@lru_cache
def get_settings() -> Settings:
    return Settings()
