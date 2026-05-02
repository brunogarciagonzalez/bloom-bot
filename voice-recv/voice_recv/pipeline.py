"""CaptionsPipeline — the in-process replacement for the old bot HTTP /transcript.

The TranscribingSink hands a transcribed utterance to this. The pipeline
looks up the active session in Redis, calls mt to translate, posts the
caption embed.

Best-effort: every step that could fail logs + drops; captioning is
"miss a phrase" not "crash the bot."
"""

from __future__ import annotations

import logging
import time

import discord

from .languages import TARGETS
from .mt_client import MtClient
from .render.audit_log import resolve_captions_channel
from .render.post_caption import post_caption
from .storage.captions import get_store

log = logging.getLogger("voice_recv.pipeline")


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

        try:
            result = await self._mt.translate(text=english_text, target=active.target)
        except Exception:
            log.exception("mt translate failed guild=%s target=%s", guild_id, active.target)
            return

        log.info(
            "caption guild=%s user=%s target=%s mt_ms=%d en=%r tr=%r",
            guild_id,
            getattr(user, "id", "?"),
            active.target,
            result.latency_ms,
            english_text,
            result.translation,
        )

        await post_caption(
            channel=channel,
            speaker=user,
            original_text=english_text,
            translated_text=result.translation,
            target=active.target,
        )
        # captured_at retained in case we add per-utterance latency
        # logging later — currently surfaced by the sink's own log line.
        del captured_at
