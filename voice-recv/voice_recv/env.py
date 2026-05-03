"""Unified env config for the single-bot live captions service.

Loaded once at startup; shared by the gateway client, slash command
handlers, voice state listener, and the segmenter pipeline.

Some knobs have ENV-aware defaults — they take different values when
ENV=local (dev on Apple Silicon) vs ENV=production (Hetzner CPX41).
Explicit env-var values for any individual knob always win; the
ENV-aware logic only fills in defaults that weren't otherwise set.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, RedisDsn, model_validator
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

    # ---- Deployment environment ------------------------------------------
    # `local`      = Apple Silicon dev box; conservative defaults sized for
    #                Mac CPU + a single mt concurrency slot.
    # `production` = Hetzner CPX41-class (8 vCPU, 16 GB) with the tier-1
    #                config bumps that take advantage of the extra cores.
    # Explicit env-var values for any individual knob below still win — ENV
    # only fills in defaults.
    ENV: Literal["local", "production"] = "local"

    # ---- Utterance segmentation tunables (per 09 §5.4) --------------------
    # PACKET_GAP_MS env-aware: local=400 (slower mt, tolerate inter-word
    # pauses to coalesce utterances), production=250 (mt has headroom,
    # faster reaction time worth the marginal extra fragmentation).
    PACKET_GAP_MS: int | None = None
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
    # wait without a deadline. ENV-aware: local=2 (matches dev mt
    # MT_INTER_THREADS=2), production=4 (matches prod CPX41 mt
    # MT_INTER_THREADS=4).
    OPTIMISTIC_MT_CONCURRENCY: int | None = None

    # ---- Translation cache (mt_client.py LRU) ----------------------------
    # Per-process cache of (source_text, target_lang) -> translation.
    # Hits skip the mt round-trip entirely; for repetitive content
    # (Quranic recitation, common phrases) hit rate climbs to 30-60% in
    # a session. Set to 0 to disable.
    MT_CACHE_MAX_ENTRIES: int = 1000

    # ---- Misc -------------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LIBOPUS_PATH: str | None = None  # override autodetect

    # ---- ENV-aware default fill-in ---------------------------------------
    # Runs after pydantic loads explicit env vars. Only sets fields that
    # were left unset (None) — explicit env-var values always win.
    @model_validator(mode="after")
    def _apply_env_defaults(self) -> "Settings":
        if self.PACKET_GAP_MS is None:
            self.PACKET_GAP_MS = 250 if self.ENV == "production" else 400
        if self.OPTIMISTIC_MT_CONCURRENCY is None:
            self.OPTIMISTIC_MT_CONCURRENCY = 4 if self.ENV == "production" else 2
        return self


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()  # type: ignore[call-arg]
    return _settings
