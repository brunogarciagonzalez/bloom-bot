"""Unified env config for the single-bot live captions service.

Loaded once at startup; shared by the gateway client, slash command
handlers, voice state listener, and the segmenter pipeline.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, HttpUrl, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- Discord (the single bot identity) --------------------------------
    BOT_TOKEN: str = Field(min_length=20)
    # Optional: scope app commands to one guild for instant propagation
    # during dev. Leave unset to deploy globally.
    GUILD_ID: str | None = None

    # ---- Inter-service URLs (the bot calls out; nobody calls in) ----------
    STT_URL: HttpUrl = Field(default=HttpUrl("http://127.0.0.1:8000"))
    MT_URL: HttpUrl = Field(default=HttpUrl("http://127.0.0.1:8080"))
    REDIS_URL: RedisDsn = Field(default=RedisDsn("redis://127.0.0.1:6379"))

    # ---- Optional /healthz HTTP server (for Docker liveness) --------------
    # Set HEALTHZ_PORT to a port number to enable; leave unset to disable.
    HEALTHZ_HOST: str = "0.0.0.0"
    HEALTHZ_PORT: int | None = None

    # ---- Utterance segmentation tunables (per 09 §5.4) --------------------
    PACKET_GAP_MS: int = 200
    HARD_CUTOFF_S: float = 8.0
    GAP_WATCHER_INTERVAL_MS: int = 100

    # ---- Caption UX mode (A/B test surface) -------------------------------
    # "sync"        — wait for STT + MT, then post the final card. (default,
    #                 baseline behavior we shipped first.)
    # "optimistic"  — post a placeholder card with `_translating…_` the
    #                 moment STT returns, then edit it in place when MT
    #                 finishes. ~40% reduction in time-to-first-pixel.
    # Switch by setting CAPTION_UX_MODE in voice-recv/.env and rebuilding
    # the bot. Per-session toggle (slash command parameter) is a future
    # extension if we want both UXs running concurrently.
    CAPTION_UX_MODE: str = "sync"

    # Hard ceiling for waiting on MT in optimistic mode. After this the
    # placeholder card is edited to "_translation failed_" so it doesn't
    # sit in the loading state forever. NOTE: this counts from when the
    # MT slot is acquired, not from when the utterance was captured.
    # Queue wait at the OPTIMISTIC_MT_CONCURRENCY semaphore is
    # unbounded — cards take longer to fill in under burst load, but
    # they don't fail.
    OPTIMISTIC_MT_TIMEOUT_S: float = 30.0

    # Bot-side cap on concurrent MT requests in optimistic mode. Should
    # match the mt service's MT_INTER_THREADS so we don't queue
    # requests at the httpx layer (where they hit the 60 s read
    # timeout); instead the bot's own semaphore queues them and they
    # wait without a deadline. With OPTIMISTIC_MT_CONCURRENCY=2 +
    # MT_INTER_THREADS=2, one bot semaphore slot ↔ one mt worker —
    # zero queueing at the network layer.
    OPTIMISTIC_MT_CONCURRENCY: int = 2

    # ---- Misc -------------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LIBOPUS_PATH: str | None = None  # override autodetect


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()  # type: ignore[call-arg]
    return _settings
