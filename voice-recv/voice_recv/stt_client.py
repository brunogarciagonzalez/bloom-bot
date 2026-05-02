"""Async client for the Rust stt service.

Contract (matches stt/src/main.rs and stt/bench.sh):
    POST /
        content-type: application/octet-stream
        body: 16 kHz mono s16 RIFF WAV bytes
    -> 200 text/plain  (the transcribed English text, may have leading whitespace)
"""

from __future__ import annotations

import logging

import httpx

log = logging.getLogger("voice_recv.stt")


class SttClient:
    def __init__(self, base_url: str, timeout_s: float = 30.0) -> None:
        self._base = str(base_url).rstrip("/")
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s))

    async def transcribe(self, wav_bytes: bytes) -> str:
        resp = await self._client.post(
            self._base + "/",
            content=wav_bytes,
            headers={"content-type": "application/octet-stream"},
        )
        resp.raise_for_status()
        # whisper outputs " hello world" with a leading space; trim.
        return resp.text.strip()

    async def aclose(self) -> None:
        await self._client.aclose()
