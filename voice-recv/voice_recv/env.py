"""Environment configuration via pydantic-settings.

Loaded once at startup; shared across the gateway client and the
FastAPI server.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- Discord (the voice-only bot identity, NOT the Node bot's token) ---
    BOT_TOKEN: str = Field(min_length=20)
    CLIENT_ID: str = Field(min_length=8)

    # ---- Inter-service URLs ------------------------------------------------
    STT_URL: HttpUrl = Field(default=HttpUrl("http://127.0.0.1:8000"))
    BOT_INGEST_URL: HttpUrl = Field(default=HttpUrl("http://127.0.0.1:8000"))
    SIDECAR_SHARED_SECRET: str = Field(min_length=16)

    # ---- HTTP server -------------------------------------------------------
    HTTP_HOST: str = "0.0.0.0"
    HTTP_PORT: int = 9090

    # ---- Utterance segmentation tunables (per 09 §5.4) ---------------------
    PACKET_GAP_MS: int = 200
    HARD_CUTOFF_S: float = 8.0
    GAP_WATCHER_INTERVAL_MS: int = 100

    # ---- Misc --------------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LIBOPUS_PATH: str | None = None  # override autodetect


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()  # type: ignore[call-arg]
    return _settings
