"""Async client for the mt/ NLLB translation service.

Contract (matches mt/server.py):
    POST /translate
        body: {"text": "...", "source": "eng_Latn", "target": "ckb_Arab"}
        response: {"translation": "..."}
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

from .languages import TARGETS

log = logging.getLogger("voice_recv.mt")


@dataclass
class TranslateOutput:
    translation: str
    latency_ms: int


class MtClient:
    def __init__(self, base_url: str, timeout_s: float = 15.0) -> None:
        self._base = str(base_url).rstrip("/")
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s))

    async def translate(self, *, text: str, target: str) -> TranslateOutput:
        if target not in TARGETS:
            raise ValueError(f"unknown target language: {target}")
        start = time.monotonic()
        resp = await self._client.post(
            self._base + "/translate",
            json={
                "text": text,
                "source": "eng_Latn",
                "target": TARGETS[target].translator_code,
            },
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"mt /translate {resp.status_code}: {resp.text[:200]}",
                request=resp.request,
                response=resp,
            )
        data = resp.json()
        translation = data.get("translation")
        if not isinstance(translation, str):
            raise ValueError("mt /translate returned non-string translation")
        return TranslateOutput(
            translation=translation,
            latency_ms=int((time.monotonic() - start) * 1000),
        )

    async def aclose(self) -> None:
        await self._client.aclose()
