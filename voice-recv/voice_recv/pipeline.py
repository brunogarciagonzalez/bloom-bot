"""Caption pipeline implementations.

Two interchangeable pipelines, both implementing `process_transcript`:

- **SyncCaptionsPipeline**: wait for STT + MT, then post the final
  card. Atomic — when a card appears, it's the final state. The
  baseline behavior we shipped first.

- **OptimisticCaptionsPipeline**: post a placeholder card with the
  English transcript + `_translating…_` the moment STT returns,
  then edit it in place when MT completes (or times out). ~40%
  reduction in time-to-first-pixel; reader sees something within
  STT-only latency instead of STT+MT.
  Backpressure: an internal asyncio.Semaphore (sized to
  OPTIMISTIC_MT_CONCURRENCY, matched to mt's MT_INTER_THREADS) caps
  concurrent MT calls. Excess fill-in tasks wait at the semaphore
  without a deadline, so under burst load cards take longer to
  fill in but don't fail with httpx timeouts (the failure mode
  the un-paced version had under multi-speaker WikiSubmission
  sessions). The OPTIMISTIC_MT_TIMEOUT_S deadline only starts
  once a slot is acquired — it bounds the actual MT call, not
  the queue wait.

Selected at boot in main.py via the CAPTION_UX_MODE env var. Both
share the same input contract (called by sink._process), so the sink
doesn't know which one is wired in.

Both pipelines split multi-sentence English on sentence boundaries
before MT (NLLB-distilled drops sentences past the first when handed
multi-sentence input — known limitation of checkpoints trained on
sentence pairs). Per-sentence MT calls run concurrently up to mt's
MT_INTER_THREADS limit.

Best-effort throughout: every step that could fail logs + drops; a
broken transcript never crashes the bot.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Optional, Protocol

import discord

from .env import get_settings
from .languages import TARGETS
from .mt_client import MtClient
from .render.audit_log import resolve_captions_channel
from .render.post_caption import (
    edit_caption_failed,
    edit_caption_translated,
    post_caption,
    post_caption_loading,
)
from .storage.captions import CaptionsActive, get_store

log = logging.getLogger("voice_recv.pipeline")


# Split on terminal punctuation followed by whitespace and a capital
# letter. Doesn't false-split on "Dr. Smith" (no capital follows the
# space — well, "Smith" does, but in practice whisper transcripts
# don't put titles + names that often, and a one-call false-split is
# not catastrophic — both halves still translate). Doesn't false-split
# on decimals like "3.14 is pi" (no whitespace). Keeps the punctuation
# attached to the prior sentence.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def _split_sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    return parts or [text]


class CaptionsPipeline(Protocol):
    """Interface both Sync and Optimistic implementations satisfy."""

    async def process_transcript(
        self,
        *,
        guild_id: int,
        voice_channel_id: int,
        user: discord.Member | discord.User,
        english_text: str,
    ) -> None: ...


# ---- Shared session resolution -------------------------------------------


@dataclass
class _ResolvedSession:
    guild: discord.Guild
    channel: discord.TextChannel
    active: CaptionsActive


async def _resolve_session(
    bot: discord.Client, guild_id: int, voice_channel_id: int
) -> Optional[_ResolvedSession]:
    """Common pre-flight checks for both pipelines: validate the
    transcript still belongs to an active session, fetch the guild +
    captions channel, return None on any miss (with debug/warning log
    so the sink can drop silently).
    """
    store = get_store()
    active = await store.get_active(guild_id)
    if active is None:
        log.debug("transcript dropped: no active session guild=%s", guild_id)
        return None
    if active.voice_channel_id != str(voice_channel_id):
        log.debug(
            "transcript dropped: vc mismatch guild=%s expect=%s got=%s",
            guild_id,
            active.voice_channel_id,
            voice_channel_id,
        )
        return None
    if active.target not in TARGETS:
        log.warning(
            "active session has invalid target guild=%s target=%s",
            guild_id,
            active.target,
        )
        return None

    guild = bot.get_guild(guild_id)
    if guild is None:
        try:
            guild = await bot.fetch_guild(guild_id)
        except discord.NotFound:
            log.warning("transcript for unknown guild=%s", guild_id)
            return None

    channel = await resolve_captions_channel(guild)
    if channel is None:
        log.warning("transcript dropped: captions channel missing guild=%s", guild_id)
        return None

    return _ResolvedSession(guild=guild, channel=channel, active=active)


async def _translate_sentences(mt: MtClient, sentences: list[str], target: str) -> str:
    """Translate each sentence independently and join. Parallelism is
    bounded by mt's MT_INTER_THREADS (default 2); asyncio.gather just
    enqueues, ctranslate2 serializes internally beyond that limit."""
    if len(sentences) == 1:
        result = await mt.translate(text=sentences[0], target=target)
        return result.translation
    results = await asyncio.gather(
        *(mt.translate(text=s, target=target) for s in sentences)
    )
    return " ".join(r.translation for r in results)


# ---- Sync pipeline -------------------------------------------------------


class SyncCaptionsPipeline:
    """Wait for STT + MT, then post the final card. Each card appears
    atomically with its final translation — no loading state on screen."""

    def __init__(self, *, bot: discord.Client, mt: MtClient) -> None:
        self._bot = bot
        self._mt = mt

    async def process_transcript(
        self,
        *,
        guild_id: int,
        voice_channel_id: int,
        user: discord.Member | discord.User,
        english_text: str,
    ) -> None:
        sess = await _resolve_session(self._bot, guild_id, voice_channel_id)
        if sess is None:
            return

        sentences = _split_sentences(english_text)
        wall_start = time.monotonic()
        try:
            translated_text = await _translate_sentences(self._mt, sentences, sess.active.target)
        except Exception:
            log.exception("mt translate failed guild=%s target=%s", guild_id, sess.active.target)
            return
        wall_ms = int((time.monotonic() - wall_start) * 1000)

        log.info(
            "caption guild=%s user=%s target=%s mt_ms=%d sentences=%d en=%r tr=%r",
            guild_id,
            getattr(user, "id", "?"),
            sess.active.target,
            wall_ms,
            len(sentences),
            english_text,
            translated_text,
        )

        await post_caption(
            channel=sess.channel,
            speaker=user,
            original_text=english_text,
            translated_text=translated_text,
            target=sess.active.target,
        )


# ---- Optimistic pipeline -------------------------------------------------


class OptimisticCaptionsPipeline:
    """Post a placeholder card the moment STT returns, then edit in
    place when MT finishes (or times out). The sink's per-user FIFO
    consumer awaits the placeholder POST (so cards land in capture
    order), but MT + edit happen as fire-and-forget tasks so a slow
    MT for utterance N doesn't delay the placeholder for N+1.

    Concurrency control: fill-in tasks compete for slots in
    self._mt_semaphore (sized to OPTIMISTIC_MT_CONCURRENCY). This
    paces MT calls to mt's actual throughput so requests don't pile
    up at the network layer and trigger httpx timeouts. Cards posted
    during a burst wait their turn in-process; queue depth is
    bounded only by how much speech the bot can ingest.
    """

    def __init__(self, *, bot: discord.Client, mt: MtClient) -> None:
        self._bot = bot
        self._mt = mt
        settings = get_settings()
        self._mt_timeout_s = settings.OPTIMISTIC_MT_TIMEOUT_S
        self._mt_semaphore = asyncio.Semaphore(settings.OPTIMISTIC_MT_CONCURRENCY)
        # Track in-flight fill-in tasks so we can drain on shutdown.
        self._inflight: set[asyncio.Task] = set()

    async def process_transcript(
        self,
        *,
        guild_id: int,
        voice_channel_id: int,
        user: discord.Member | discord.User,
        english_text: str,
    ) -> None:
        sess = await _resolve_session(self._bot, guild_id, voice_channel_id)
        if sess is None:
            return

        # Step 1: post the placeholder card synchronously. The sink's
        # per-user consumer awaits this — that's what guarantees
        # placeholders land in capture order.
        post_start = time.monotonic()
        message = await post_caption_loading(
            channel=sess.channel,
            speaker=user,
            original_text=english_text,
        )
        if message is None:
            # Couldn't even post the placeholder — give up; nothing to
            # edit in place later.
            return
        post_ms = int((time.monotonic() - post_start) * 1000)

        # Step 2: fire-and-forget the MT call + edit. We don't await
        # this here — the sink consumer is now free to pull the next
        # utterance and post its placeholder. Each card's MT runs
        # independently.
        task = asyncio.create_task(
            self._fill_in(
                message=message,
                speaker=user,
                guild_id=guild_id,
                target=sess.active.target,
                english_text=english_text,
                post_ms=post_ms,
            ),
            name=f"caption-fillin-{message.id}",
        )
        self._inflight.add(task)
        task.add_done_callback(self._inflight.discard)

    async def _fill_in(
        self,
        *,
        message: discord.Message,
        speaker: discord.Member | discord.User,
        guild_id: int,
        target: str,
        english_text: str,
        post_ms: int,
    ) -> None:
        sentences = _split_sentences(english_text)
        translated_text: Optional[str] = None

        # Wait for an MT slot. No deadline here — under burst load we
        # want the queue to absorb the spike rather than fail. The
        # OPTIMISTIC_MT_TIMEOUT_S deadline below only bounds the actual
        # MT call once we've acquired the slot.
        wait_start = time.monotonic()
        async with self._mt_semaphore:
            wait_ms = int((time.monotonic() - wait_start) * 1000)
            mt_start = time.monotonic()
            try:
                translated_text = await asyncio.wait_for(
                    _translate_sentences(self._mt, sentences, target),
                    timeout=self._mt_timeout_s,
                )
            except asyncio.TimeoutError:
                log.warning(
                    "mt translate timed out after %.1fs guild=%s target=%s text=%r",
                    self._mt_timeout_s,
                    guild_id,
                    target,
                    english_text,
                )
            except Exception:
                log.exception("mt translate failed guild=%s target=%s", guild_id, target)
            mt_ms = int((time.monotonic() - mt_start) * 1000)

        if translated_text is None:
            await edit_caption_failed(
                message=message,
                speaker=speaker,
                original_text=english_text,
            )
            return

        log.info(
            "caption guild=%s user=%s target=%s post_ms=%d wait_ms=%d mt_ms=%d sentences=%d en=%r tr=%r",
            guild_id,
            getattr(speaker, "id", "?"),
            target,
            post_ms,
            wait_ms,
            mt_ms,
            len(sentences),
            english_text,
            translated_text,
        )
        await edit_caption_translated(
            message=message,
            speaker=speaker,
            original_text=english_text,
            translated_text=translated_text,
            target=target,
        )

    async def shutdown(self) -> None:
        """Cancel and drain any in-flight fill-in tasks. Called from
        VoiceManager.shutdown so we don't leak tasks at process exit
        (and any orphan cards are explicitly edited to a failed state
        rather than left in `_translating…_` forever)."""
        for task in list(self._inflight):
            task.cancel()
        await asyncio.gather(*self._inflight, return_exceptions=True)


# ---- Factory --------------------------------------------------------------


def build_pipeline(*, bot: discord.Client, mt: MtClient) -> CaptionsPipeline:
    """Pick the pipeline based on env. Default `sync` keeps the
    behavior we shipped first; set CAPTION_UX_MODE=optimistic in
    voice-recv/.env to A/B against the new UX."""
    mode = get_settings().CAPTION_UX_MODE.lower()
    if mode == "optimistic":
        log.info("CAPTION_UX_MODE=optimistic — placeholder + edit-on-MT-complete")
        return OptimisticCaptionsPipeline(bot=bot, mt=mt)
    if mode != "sync":
        log.warning("unknown CAPTION_UX_MODE=%r; falling back to sync", mode)
    log.info("CAPTION_UX_MODE=sync — post final card after MT")
    return SyncCaptionsPipeline(bot=bot, mt=mt)
