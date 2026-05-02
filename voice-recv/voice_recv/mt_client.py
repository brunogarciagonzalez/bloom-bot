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
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        # 60 s default. Was 15 s; live smoke against NLLB-1.3B int8_float16
        # showed httpx.ReadTimeout on legitimate translations under
        # concurrent load (multiple utterances pile up while mt is busy).
        # The bot's pipeline drops on timeout, so a too-tight value just
        # silently loses translations even though mt eventually returns
        # 200 OK. 60 s is comfortable headroom on Apple Silicon CPU.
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
