"""Async client for the mt/ NLLB translation service.

Contract (matches mt/server.py):
    POST /translate
        body: {"text": "...", "source": "eng_Latn", "target": "ckb_Arab"}
        response: {"translation": "..."}

Includes a per-process LRU cache keyed on (source_text, target_lang).
For repetitive content (Quranic recitation, common phrases like
"In the name of God, Most Gracious, Most Merciful.") the hit rate
climbs to 30-60 % within a session — each hit skips the mt round-trip
and returns in microseconds. Cache size is bounded by
MT_CACHE_MAX_ENTRIES; oldest entries are evicted when the cap is hit.

Cache match is exact on the source text (post-whisper output, not
normalized). Whisper is consistent enough about punctuation/casing
that exact match gives most of the win without false positives.
"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict
from dataclasses import dataclass

import httpx

from .languages import TARGETS

log = logging.getLogger("voice_recv.mt")


@dataclass
class TranslateOutput:
    translation: str
    latency_ms: int
    cache_hit: bool = False


class MtClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float = 60.0,
        cache_max_entries: int = 1000,
    ) -> None:
        # 60 s default. Was 15 s; live smoke against NLLB-1.3B
        # showed httpx.ReadTimeout on legitimate translations under
        # concurrent load (multiple utterances pile up while mt is busy).
        # The bot's pipeline drops on timeout, so a too-tight value just
        # silently loses translations even though mt eventually returns
        # 200 OK. 60 s is comfortable headroom on Apple Silicon CPU.
        self._base = str(base_url).rstrip("/")
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s))

        # ---- Translation cache ----------------------------------------
        # OrderedDict gives us O(1) insertion, lookup, and LRU eviction
        # (move_to_end on access, popitem(last=False) for oldest-first
        # eviction). Single-process bot, single-threaded asyncio, so no
        # locking needed.
        self._cache: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._cache_max_entries = cache_max_entries
        self._cache_hits = 0
        self._cache_misses = 0

    async def translate(self, *, text: str, target: str) -> TranslateOutput:
        if target not in TARGETS:
            raise ValueError(f"unknown target language: {target}")

        cache_key = (text, target)
        cached = self._cache.get(cache_key)
        if cached is not None:
            # Hit. Refresh LRU position, return immediately.
            self._cache.move_to_end(cache_key)
            self._cache_hits += 1
            log.debug(
                "cache hit target=%s text=%r", target, text[:60]
            )
            return TranslateOutput(translation=cached, latency_ms=0, cache_hit=True)

        # Miss. Real mt call.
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

        # Insert into cache, evict oldest if over capacity.
        if self._cache_max_entries > 0:
            self._cache[cache_key] = translation
            if len(self._cache) > self._cache_max_entries:
                self._cache.popitem(last=False)
        self._cache_misses += 1

        # Periodic stats so an operator can see cache effectiveness in
        # the bot log without exporting metrics.
        total = self._cache_hits + self._cache_misses
        if total % 50 == 0:
            log.info(
                "mt cache stats: hits=%d misses=%d hit_rate=%.1f%% size=%d",
                self._cache_hits,
                self._cache_misses,
                100.0 * self._cache_hits / total if total else 0.0,
                len(self._cache),
            )

        return TranslateOutput(
            translation=translation,
            latency_ms=int((time.monotonic() - start) * 1000),
            cache_hit=False,
        )

    @property
    def cache_stats(self) -> dict:
        total = self._cache_hits + self._cache_misses
        return {
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "hit_rate": (self._cache_hits / total) if total else 0.0,
            "size": len(self._cache),
            "max_entries": self._cache_max_entries,
        }

    async def aclose(self) -> None:
        await self._client.aclose()
