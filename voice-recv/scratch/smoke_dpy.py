"""
Phase 1.1 — DAVE proof-of-receive (discord.py 2.7+ port).

Same intent as smoke_dave.py but uses discord.py + discord-ext-voice-recv
instead of py-cord. discord.py 2.5+ implements DAVE/MLS via the `davey`
package; voice_recv extends VoiceClient so it inherits DAVE.

Runs against a different venv:
    python3 -m venv .venv-dpy
    .venv-dpy/bin/pip install "discord.py>=2.5" PyNaCl python-dotenv \
        "git+https://github.com/imayhaveborkedit/discord-ext-voice-recv.git"

Usage:
    .venv-dpy/bin/python voice-recv/scratch/smoke_dpy.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from pathlib import Path

import discord
from discord.ext import voice_recv
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(ENV_FILE)

try:
    BOT_TOKEN = os.environ["BOT_TOKEN"]
    TEST_GUILD_ID = int(os.environ["TEST_GUILD_ID"])
    TEST_VOICE_CHANNEL_ID = int(os.environ["TEST_VOICE_CHANNEL_ID"])
except KeyError as missing:
    print(f"[fatal] missing env var {missing} in {ENV_FILE}", file=sys.stderr)
    sys.exit(2)

CAPTURE_SECONDS = int(os.environ.get("CAPTURE_SECONDS", "30"))
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("smoke_dpy")


class CountingSink(voice_recv.AudioSink):
    """Counts per-user PCM byte and frame counts; nothing is buffered."""

    def __init__(self) -> None:
        super().__init__()
        self.frames: dict[int, int] = {}
        self.bytes: dict[int, int] = {}
        self.first_frame_at: dict[int, float] = {}
        self.last_frame_at: dict[int, float] = {}

    def wants_opus(self) -> bool:
        return False  # we want decoded PCM, not raw Opus

    def write(self, user, data: voice_recv.VoiceData) -> None:  # type: ignore[override]
        uid = user.id if user is not None else 0
        now = time.monotonic()
        if uid not in self.first_frame_at:
            self.first_frame_at[uid] = now
            log.info("first frame from user_id=%s", uid)
        self.last_frame_at[uid] = now
        pcm = data.pcm or b""
        self.frames[uid] = self.frames.get(uid, 0) + 1
        self.bytes[uid] = self.bytes.get(uid, 0) + len(pcm)

    def cleanup(self) -> None:
        pass


intents = discord.Intents.default()
intents.voice_states = True
intents.guilds = True
client = discord.Client(intents=intents)


def print_summary(sink: CountingSink) -> None:
    print("\n========== CAPTURE SUMMARY ==========")
    if not sink.frames:
        print("FAIL: zero frames received from any user.")
        print("  Possible causes:")
        print("   - Nobody was speaking in the VC.")
        print("   - The bot lacks Connect/Speak permissions on the VC.")
        print("   - DAVE handshake failed (the bug we're testing for).")
    else:
        print("PASS: decoded PCM received from {} user(s):".format(len(sink.frames)))
        for uid, frame_count in sink.frames.items():
            byte_count = sink.bytes[uid]
            duration = sink.last_frame_at[uid] - sink.first_frame_at[uid]
            avg_kbps = (byte_count * 8 / 1000) / duration if duration > 0 else 0.0
            print(
                f"  user={uid}: frames={frame_count}, bytes={byte_count:,}, "
                f"span={duration:.1f}s, avg={avg_kbps:.1f} kbps"
            )
    print("=====================================\n")


@client.event
async def on_ready() -> None:
    log.info("logged in as %s (id=%s)", client.user, client.user.id)
    log.info("bot is a member of %d guild(s):", len(client.guilds))
    for g in client.guilds:
        log.info("  - %s (id=%s, %d channels)", g.name, g.id, len(g.channels))

    guild = client.get_guild(TEST_GUILD_ID)
    if guild is None:
        log.error("TEST_GUILD_ID=%s not found.", TEST_GUILD_ID)
        await client.close()
        return

    channel = guild.get_channel(TEST_VOICE_CHANNEL_ID)
    if channel is None or not isinstance(channel, discord.VoiceChannel):
        log.error("voice channel %s not found in guild.", TEST_VOICE_CHANNEL_ID)
        await client.close()
        return

    log.info("joining %s / #%s ...", guild.name, channel.name)
    try:
        vc: voice_recv.VoiceRecvClient = await channel.connect(
            cls=voice_recv.VoiceRecvClient,
            timeout=20.0,
        )
    except Exception:
        log.exception("voice connect failed")
        await client.close()
        return

    log.info("voice connected. listening for %ds ...", CAPTURE_SECONDS)
    sink = CountingSink()
    vc.listen(sink)

    deadline = time.monotonic() + CAPTURE_SECONDS
    while time.monotonic() < deadline:
        await asyncio.sleep(2)
        if not sink.frames:
            log.info("... no frames yet ...")
        else:
            for uid, frame_count in list(sink.frames.items()):
                log.info("... user=%s frames=%d bytes=%d", uid, frame_count, sink.bytes[uid])

    log.info("stopping listener")
    vc.stop_listening()
    print_summary(sink)
    await asyncio.sleep(0.5)
    await vc.disconnect(force=False)
    await client.close()


def main() -> int:
    log.info("smoke_dpy starting; capture=%ds", CAPTURE_SECONDS)
    log.info("guild=%s vc=%s", TEST_GUILD_ID, TEST_VOICE_CHANNEL_ID)
    try:
        client.run(BOT_TOKEN, log_handler=None)
    except KeyboardInterrupt:
        log.info("interrupted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
