"""VoiceManager — owns the per-guild voice client + TranscribingSink.

The Node bot drives this: POST /voice/join (FastAPI) -> manager.join()
connects + starts the segmenter; POST /voice/leave -> manager.leave()
drains buffers, stops listening, disconnects.

Single VC per guild (the v1 product constraint, see 08 §1). A second
join while one is active is treated as a swap: leave the old VC, join
the new one.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

import discord
from discord.ext import voice_recv

from .env import Settings
from .pipeline import CaptionsPipeline
from .sink import TranscribingSink
from .stt_client import SttClient

log = logging.getLogger("voice_recv.manager")


@dataclass
class _Session:
    voice_channel_id: int
    vc_client: voice_recv.VoiceRecvClient
    sink: TranscribingSink


class VoiceManager:
    def __init__(
        self,
        *,
        client: discord.Client,
        settings: Settings,
        stt: SttClient,
        pipeline: CaptionsPipeline,
    ) -> None:
        self._client = client
        self._settings = settings
        self._stt = stt
        self._pipeline = pipeline
        self._sessions: dict[int, _Session] = {}
        self._lock = asyncio.Lock()  # serialize join/leave per process

    @property
    def active_guilds(self) -> list[int]:
        return list(self._sessions.keys())

    def get(self, guild_id: int) -> Optional[_Session]:
        return self._sessions.get(guild_id)

    async def join(self, guild_id: int, voice_channel_id: int) -> None:
        async with self._lock:
            existing = self._sessions.get(guild_id)
            if existing and existing.voice_channel_id == voice_channel_id:
                log.info("join no-op (already in vc) guild=%s vc=%s", guild_id, voice_channel_id)
                return
            if existing:
                log.info(
                    "swapping vc guild=%s old=%s new=%s",
                    guild_id,
                    existing.voice_channel_id,
                    voice_channel_id,
                )
                await self._teardown(guild_id)

            guild = self._client.get_guild(guild_id)
            if guild is None:
                guild = await self._client.fetch_guild(guild_id)
            channel = guild.get_channel(voice_channel_id)
            if channel is None:
                channel = await guild.fetch_channel(voice_channel_id)
            if not isinstance(channel, discord.VoiceChannel):
                raise ValueError(f"channel {voice_channel_id} is not a VoiceChannel")

            log.info("connecting to vc guild=%s vc=%s name=%s", guild_id, channel.id, channel.name)
            vc_client = await channel.connect(
                cls=voice_recv.VoiceRecvClient, timeout=20.0, reconnect=True
            )

            loop = asyncio.get_running_loop()
            sink = TranscribingSink(
                loop=loop,
                stt=self._stt,
                pipeline=self._pipeline,
                guild_id=guild_id,
                voice_channel_id=voice_channel_id,
                packet_gap_ms=self._settings.PACKET_GAP_MS,
                hard_cutoff_s=self._settings.HARD_CUTOFF_S,
                gap_watcher_interval_ms=self._settings.GAP_WATCHER_INTERVAL_MS,
            )
            vc_client.listen(sink)
            sink.start_gap_watcher()

            self._sessions[guild_id] = _Session(
                voice_channel_id=voice_channel_id, vc_client=vc_client, sink=sink
            )
            log.info("joined guild=%s vc=%s", guild_id, voice_channel_id)

    async def leave(self, guild_id: int) -> None:
        async with self._lock:
            if guild_id not in self._sessions:
                log.info("leave no-op (no session) guild=%s", guild_id)
                return
            await self._teardown(guild_id)

    async def shutdown(self) -> None:
        async with self._lock:
            for gid in list(self._sessions.keys()):
                await self._teardown(gid)

    async def _teardown(self, guild_id: int) -> None:
        sess = self._sessions.pop(guild_id, None)
        if sess is None:
            return
        log.info("tearing down guild=%s vc=%s", guild_id, sess.voice_channel_id)
        await sess.sink.stop_gap_watcher()
        try:
            sess.vc_client.stop_listening()
        except Exception:
            log.warning("stop_listening failed", exc_info=True)
        try:
            await sess.vc_client.disconnect(force=True)
        except Exception:
            log.warning("disconnect failed", exc_info=True)
