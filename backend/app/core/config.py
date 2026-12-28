"""Application settings, loaded from environment variables and backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed runtime configuration. Every field can be overridden by an env var."""

    app_name: str = "webpf backend"
    # "production" turns on stricter checks (e.g. contact mock mode is refused).
    environment: str = "development"
    # Logs: "json" or "text"; empty = JSON in production, readable text elsewhere.
    log_format: str = ""
    log_level: str = "INFO"
    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    # Upper bound on generated tokens. Reasoning models (e.g. gpt-6-luna) spend
    # part of this on hidden reasoning, so it must leave room for the answer.
    openai_max_completion_tokens: int = Field(default=2000, ge=100, le=32000)
    # Leave unset for reasoning models, which only accept the default (1).
    # Set e.g. 0.3 for older models such as gpt-4o-mini.
    openai_temperature: float | None = Field(default=None, ge=0, le=2)
    # Per-request timeout. When streaming it is the longest wait between two
    # chunks (including the wait for the first one), not the whole answer.
    openai_timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Extra attempts the OpenAI SDK makes on connection errors, 429 and 5xx.
    openai_max_retries: int = Field(default=1, ge=0, le=5)
    # Tried when the primary model fails; empty disables it.
    openai_fallback_model: str = "gpt-4o-mini"
    # Last backup, on a separate Google balance: used when both OpenAI models
    # fail or OpenAI is out of credit. An empty key (or model) turns it off.
    gemini_api_key: str = ""
    gemini_fallback_model: str = "gemini-3.8-flash"
    # Folder of knowledge files (one markdown file per topic, with frontmatter).
    chat_content_dir: str = "app/content/knowledge"
    # --- Retrieval (RAG) ---
    # Feature flag: true = answer from retrieved chunks (RAG); false = put all
    # knowledge text in the prompt (the previous behaviour). Even when true,
    # the chat falls back to the full text if retrieval is unavailable.
    rag_enabled: bool = False
    # Chunks sent to the model as numbered sources.
    rag_context_chunks: int = Field(default=5, ge=1, le=20)
    # Questions whose best chunk is less similar than this (cosine, dense
    # vectors) get a fixed "not in the portfolio" reply with no model call.
    # Calibrated 2026-12-12 on text-embedding-3-small @512: on-topic >= 0.29,
    # off-topic <= 0.26. Recalibrate after changing the embedding model.
    rag_min_relevance: float = Field(default=0.24, ge=0, le=1)
    # Budget for the query embedding + Qdrant search; over it, use the full text.
    rag_timeout_seconds: float = Field(default=4, gt=0, le=30)
    # Cheap non-reasoning model that rewrites follow-up questions into standalone ones.
    rag_rewrite_model: str = "gpt-4o-mini"
    rag_rewrite_timeout_seconds: float = Field(default=3, gt=0, le=30)
    # Qdrant Cloud cluster; empty URL = vector store not configured.
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    # The chatbot reads from this alias; each index build is a collection
    # named "<alias>_v<N>", and switching the alias releases (or rolls back).
    qdrant_collection_alias: str = "portfolio"
    qdrant_timeout_seconds: int = Field(default=5, ge=1, le=60)
    # Index versions kept for rollback (the active one is never deleted).
    qdrant_keep_versions: int = Field(default=3, ge=1, le=10)
    embedding_model: str = "text-embedding-3-small"
    # Shortened embeddings: ~6x smaller than the full 1,536 dims, small recall loss.
    embedding_dimensions: int = Field(default=512, ge=64, le=3072)
    # Sparse (keyword) model, computed locally with FastEmbed.
    sparse_model: str = "Qdrant/bm25"
    # Only for a SPARSE_MODEL other than Qdrant/bm25: folder that already holds its files (never downloaded).
    fastembed_cache_dir: str = ""
    # Chunks longer than this are split at headings, then between paragraphs.
    rag_chunk_max_chars: int = Field(default=1500, ge=200, le=8000)
    # Candidates taken from each of dense and keyword search before RRF fusion.
    rag_prefetch_limit: int = Field(default=20, ge=1, le=100)
    # Retrieval eval gate: a new index is released only if it meets both floors.
    rag_eval_cases_path: str = "evals/golden_set.json"
    rag_eval_top_k: int = Field(default=5, ge=1, le=20)
    rag_eval_min_hit_rate: float = Field(default=0.9, ge=0, le=1)
    rag_eval_min_mrr: float = Field(default=0.7, ge=0, le=1)
    # Cheap model that grades answers in `python -m app.rag.cli eval-answers`.
    eval_judge_model: str = "gpt-4o-mini"
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:3000",
    ]
    chat_mode: str = "openai"
    # Upstash Redis (rediss://default:<token>@<host>:6379). Empty = rate limits
    # and the daily token budget live in memory (reset on restart). Set, they
    # persist and are shared; if Redis goes down both fall back to memory.
    redis_url: str = ""
    # Langfuse tracing (empty keys = off). Host: https://us.cloud.langfuse.com,
    # https://cloud.langfuse.com (EU) or https://jp.cloud.langfuse.com (Japan);
    # empty = the SDK's default.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = ""
    # Share of chat requests traced (1.0 = all; lower it if traffic grows).
    langfuse_sample_rate: float = Field(default=1.0, ge=0, le=1)
    # How to find the visitor's IP behind a proxy, for per-visitor rate limits
    # (see app/core/client_ip.py). Both off = the TCP peer, which behind
    # Render's proxy may be the proxy itself. Choose from the one-time
    # "Client IP setup check" log line in production.
    # A header the edge always overwrites, e.g. "CF-Connecting-IP".
    client_ip_header: str = ""
    # X-Forwarded-For entry to trust, counted from the right (1 = last).
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    chat_rate_limit: int = Field(default=10, ge=1, le=100)
    # Kill switch: false stops all model calls (fixed answers still work).
    chat_enabled: bool = True
    # Model tokens (prompt + completion, every provider) allowed per UTC day;
    # 0 = unlimited. Persisted in Redis when REDIS_URL is set.
    chat_daily_token_budget: int = Field(default=300_000, ge=0)
    # Extra, smaller cap for Gemini alone, which costs several times more per
    # token. Used up = Gemini is skipped; 0 = unlimited.
    gemini_daily_token_budget: int = Field(default=60_000, ge=0)
    feedback_rate_limit: int = Field(default=20, ge=1, le=100)
    # Contact form delivery: "mock" (no email), "resend" (HTTPS API) or "smtp".
    contact_mode: str = "mock"
    contact_email_to: str = "you@example.com"
    # Sender address for Resend. Resend's shared test sender only delivers to
    # the address that owns the Resend account; verify a domain to change it.
    contact_email_from: str = "onboarding@resend.dev"
    resend_api_key: str = ""
    contact_rate_limit: int = Field(default=5, ge=1, le=30)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""

    @field_validator("openai_temperature", mode="before")
    @classmethod
    def blank_temperature_means_unset(cls, value: object) -> object:
        """Treat an empty OPENAI_TEMPERATURE= line as "not set" instead of crashing."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (cache_clear() reloads it in tests)."""
    return Settings()


settings = get_settings()
