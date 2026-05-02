"""TranscribingSink — voice-recv AudioSink that segments per-user PCM into
utterances and ships each one through STT -> bot.

Segmentation rules (per 09 §5.4, locked):
  * end-of-utterance via packet-gap (~200 ms with no RTP packet)
  * hard cutoff at ~8 s of continuous speech (monologue safety net)

Threading model: voice-recv calls AudioSink.write() from the receive
thread (NOT the asyncio loop). All async work is dispatched to the
loop via asyncio.run_coroutine_threadsafe(). Per-user state is in a
plain dict — Python's GIL makes dict.pop / setdefault / get atomic
for single ops, so no explicit Lock is needed for our access pattern.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

import discord
from discord.ext import voice_recv

from .pcm import estimate_duration_s, to_wav_16k_mono
from .pipeline import CaptionsPipeline
from .stt_client import SttClient

log = logging.getLogger("voice_recv.sink")


@dataclass
class _Pending:
    user_id: int
    user_ref: discord.Member | discord.User
    buffer: bytearray = field(default_factory=bytearray)
    started_at: float = 0.0
    last_packet_at: float = 0.0


# Drop ultra-short bursts (sub-300ms): they're almost always coughs,
# echoes, or one-frame Discord glitches and waste an STT call.
_MIN_UTTERANCE_S = 0.30


# Whisper hallucinates these phrases when fed near-silence (background
# noise, breathing, room tone) — they're high-frequency tail-of-clip
# phrases from YouTube training data. Drop them before they reach MT.
# Match is case-insensitive after stripping punctuation + whitespace.
# Add to this set if you spot a new one in the wild.
_HALLUCINATION_PHRASES: frozenset[str] = frozenset(
    {
        "thank you",
        "thanks",
        "thanks for watching",
        "thank you for watching",
        "thanks for listening",
        "thank you for listening",
        "thank you so much for watching",
        "subscribe",
        "please subscribe",
        "like and subscribe",
        "see you next time",
        "see you in the next video",
        "bye",
        "bye bye",
        "byebye",
        "goodbye",
        "good bye",
        "music",
        "applause",
        "laughter",
        "silence",
        "blank audio",
        "you",
        "okay",
        "ok",
        "uh",
        "um",
        "hmm",
        "mm",
        "mhm",
    }
)


def _is_likely_hallucination(text: str) -> bool:
    """True if `text` looks like a whisper silence-hallucination."""
    # Normalize: lowercase, strip leading/trailing whitespace + punctuation,
    # collapse internal whitespace.
    import re

    normalized = re.sub(r"[^\w\s]", "", text.lower()).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    if not normalized:
        return True  # empty / pure punctuation
    return normalized in _HALLUCINATION_PHRASES


class TranscribingSink(voice_recv.AudioSink):
    def __init__(
        self,
        *,
        loop: asyncio.AbstractEventLoop,
        stt: SttClient,
        pipeline: CaptionsPipeline,
        guild_id: int,
        voice_channel_id: int,
        packet_gap_ms: int = 200,
        hard_cutoff_s: float = 8.0,
        gap_watcher_interval_ms: int = 100,
    ) -> None:
        super().__init__()
        self._loop = loop
        self._stt = stt
        self._pipeline = pipeline
        self._guild_id = guild_id
        self._voice_channel_id = voice_channel_id
        self._packet_gap_s = packet_gap_ms / 1000.0
        self._hard_cutoff_s = hard_cutoff_s
        self._gap_watcher_interval_s = gap_watcher_interval_ms / 1000.0
        self._pending: dict[int, _Pending] = {}
        self._gap_task: Optional[asyncio.Task[None]] = None

    # ---- voice-recv hooks --------------------------------------------------

    def wants_opus(self) -> bool:
        return False

    def write(
        self, user: discord.Member | discord.User | None, data: voice_recv.VoiceData
    ) -> None:
        # Skip the bot itself and unknown SSRCs (see voice-recv-pkg comment in
        # smoke_dpy.py — Discord can deliver a packet before the speaking
        # event maps SSRC -> user_id).
        if user is None or user.bot:
            return
        pcm = data.pcm or b""
        if not pcm:
            return

        now = time.monotonic()
        uid = user.id
        state = self._pending.get(uid)
        if state is None:
            state = _Pending(user_id=uid, user_ref=user, started_at=now, last_packet_at=now)
            self._pending[uid] = state
        state.buffer.extend(pcm)
        state.last_packet_at = now

        if now - state.started_at >= self._hard_cutoff_s:
            self._flush(uid, reason="cutoff")

    def cleanup(self) -> None:
        # voice-recv calls this on stop_listening(). Drain whatever's left.
        for uid in list(self._pending.keys()):
            self._flush(uid, reason="cleanup")

    # ---- segmentation control ---------------------------------------------

    def start_gap_watcher(self) -> None:
        if self._gap_task is not None:
            return
        self._gap_task = self._loop.create_task(self._gap_watcher())

    async def stop_gap_watcher(self) -> None:
        if self._gap_task is None:
            return
        self._gap_task.cancel()
        try:
            await self._gap_task
        except asyncio.CancelledError:
            pass
        self._gap_task = None

    async def _gap_watcher(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._gap_watcher_interval_s)
                now = time.monotonic()
                for uid in list(self._pending.keys()):
                    state = self._pending.get(uid)
                    if state is None:
                        continue
                    if now - state.last_packet_at >= self._packet_gap_s:
                        self._flush(uid, reason="gap")
        except asyncio.CancelledError:
            raise

    def _flush(self, uid: int, reason: str) -> None:
        state = self._pending.pop(uid, None)
        if state is None:
            return
        if not state.buffer:
            return
        pcm = bytes(state.buffer)
        duration_s = estimate_duration_s(len(pcm))
        if duration_s < _MIN_UTTERANCE_S:
            log.debug(
                "drop sub-min utterance uid=%s dur=%.2fs reason=%s",
                uid,
                duration_s,
                reason,
            )
            return
        # Dispatch to the asyncio loop (we may be on the receive thread).
        asyncio.run_coroutine_threadsafe(
            self._process(state.user_ref, pcm, reason, duration_s),
            self._loop,
        )

    # ---- pipeline ----------------------------------------------------------

    async def _process(
        self,
        user: discord.Member | discord.User,
        pcm48_stereo: bytes,
        reason: str,
        duration_s: float,
    ) -> None:
        captured_at = time.time()
        try:
            wav = to_wav_16k_mono(pcm48_stereo)
        except Exception:
            log.exception("wav encode failed uid=%s", user.id)
            return

        try:
            text = await self._stt.transcribe(wav)
        except Exception:
            log.exception("stt failed uid=%s reason=%s dur=%.2fs", user.id, reason, duration_s)
            return

        if not text or text.strip() in {"", "[BLANK_AUDIO]", "(silence)"}:
            log.debug("stt returned empty for uid=%s dur=%.2fs", user.id, duration_s)
            return

        if _is_likely_hallucination(text):
            log.info(
                "drop hallucination uid=%s dur=%.2fs reason=%s text=%r",
                user.id,
                duration_s,
                reason,
                text,
            )
            return

        log.info(
            "transcript user=%s dur=%.2fs reason=%s text=%r",
            getattr(user, "display_name", user.name),
            duration_s,
            reason,
            text,
        )
        # captured_at is surfaced via the per-transcript log line above and
        # by the pipeline's own log; the in-process pipeline doesn't need
        # it as a parameter the way the old HTTP /transcript did.
        del captured_at

        try:
            await self._pipeline.process_transcript(
                guild_id=self._guild_id,
                voice_channel_id=self._voice_channel_id,
                user=user,
                english_text=text,
            )
        except Exception:
            log.exception("pipeline failed uid=%s text=%r", user.id, text)
