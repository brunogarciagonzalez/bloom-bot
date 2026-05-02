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
    def __init__(self, base_url: str, timeout_s: float = 90.0) -> None:
        # 90 s default. Under QEMU emulation (Apple Silicon dev box
        # running an amd64 stt image), Phase 3 measured ~70 s for an
        # 11 s clip; the first few requests on each worker also pay
        # a model-load cost. 90 s covers the cold-load case without
        # being so large that a genuinely-stuck stt blocks the bot
        # forever. Production (native amd64) sees <5 s per clip and
        # never trips this ceiling.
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
