"""CaptionsPipeline — the in-process replacement for the old bot HTTP /transcript.

The TranscribingSink hands a transcribed utterance to this. The pipeline
splits the English into sentences (NLLB drops sentences past the first
when handed multi-sentence input — known limitation of distilled NLLB
checkpoints trained on sentence pairs), translates each one (in parallel
when mt's inter_threads allows), then joins and posts as a single embed.

Best-effort: every step that could fail logs + drops; captioning is
"miss a phrase" not "crash the bot."
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

import discord

from .languages import TARGETS
from .mt_client import MtClient
from .render.audit_log import resolve_captions_channel
from .render.post_caption import post_caption
from .storage.captions import get_store

log = logging.getLogger("voice_recv.pipeline")


# Split on terminal punctuation followed by whitespace and a capital
# letter. Doesn't false-split on "Dr. Smith" (no capital follows the
# space — well, "Smith" does, but in practice whisper transcripts
# don't put titles + names that often, and a one-call false-split is
# not catastrophic — both halves still translate). Doesn't false-split
# on decimals like "3.14" (no whitespace). Keeps the punctuation
# attached to the prior sentence.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def _split_sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    return parts or [text]


class CaptionsPipeline:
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
        captured_at = time.time()
        store = get_store()
        active = await store.get_active(guild_id)
        if active is None:
            log.debug("transcript dropped: no active session guild=%s", guild_id)
            return
        if active.voice_channel_id != str(voice_channel_id):
            log.debug(
                "transcript dropped: vc mismatch guild=%s expect=%s got=%s",
                guild_id,
                active.voice_channel_id,
                voice_channel_id,
            )
            return
        if active.target not in TARGETS:
            log.warning(
                "active session has invalid target guild=%s target=%s",
                guild_id,
                active.target,
            )
            return

        guild = self._bot.get_guild(guild_id)
        if guild is None:
            try:
                guild = await self._bot.fetch_guild(guild_id)
            except discord.NotFound:
                log.warning("transcript for unknown guild=%s", guild_id)
                return

        channel = await resolve_captions_channel(guild)
        if channel is None:
            log.warning("transcript dropped: captions channel missing guild=%s", guild_id)
            return

        sentences = _split_sentences(english_text)
        wall_start = time.monotonic()
        try:
            if len(sentences) == 1:
                result = await self._mt.translate(text=sentences[0], target=active.target)
                translated_text = result.translation
            else:
                # Multi-sentence: translate each independently so NLLB
                # doesn't drop the early ones. Parallelism is bounded
                # by mt's MT_INTER_THREADS (default 2 in our compose);
                # asyncio.gather just enqueues them, mt serializes
                # internally beyond that.
                results = await asyncio.gather(
                    *(
                        self._mt.translate(text=s, target=active.target)
                        for s in sentences
                    )
                )
                translated_text = " ".join(r.translation for r in results)
        except Exception:
            log.exception("mt translate failed guild=%s target=%s", guild_id, active.target)
            return
        wall_ms = int((time.monotonic() - wall_start) * 1000)

        log.info(
            "caption guild=%s user=%s target=%s mt_ms=%d sentences=%d en=%r tr=%r",
            guild_id,
            getattr(user, "id", "?"),
            active.target,
            wall_ms,
            len(sentences),
            english_text,
            translated_text,
        )

        await post_caption(
            channel=channel,
            speaker=user,
            original_text=english_text,
            translated_text=translated_text,
            target=active.target,
        )
        # captured_at retained in case we add per-utterance latency
        # logging later — currently surfaced by the sink's own log line.
        del captured_at
