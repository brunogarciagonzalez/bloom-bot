"""
Phase 1.1 — DAVE proof-of-receive.

Joins the configured Discord voice channel as the bot, captures
decoded PCM from any user speaking, and reports per-user byte and
frame counts.

This is the GO/NO-GO smoke test for the entire MVP architecture:
if py-cord cannot receive audio under Discord's DAVE end-to-end
encryption (mandatory on non-stage VCs since 2026-03-02), we cannot
build the bot at all without picking a different stack.

Usage:
    1. Make sure voice-recv/.env is filled in:
         BOT_TOKEN, TEST_GUILD_ID, TEST_VOICE_CHANNEL_ID
    2. Make sure the bot is invited to your test guild with
       View Channels + Connect + Speak permissions for the VC.
    3. Join the VC as your own user (so there's audio to receive).
    4. Run:
         .venv/bin/python voice-recv/scratch/smoke_dave.py
    5. Speak for ~30 seconds.
    6. Read the summary the script prints at the end.

Pass: PASS line printed; nonzero frames received from at least one
user; no exceptions about DAVE decryption.

Fail: FAIL line printed (zero frames received), or a Python
traceback during or after voice connection.

Tunables (env, all optional):
    CAPTURE_SECONDS  default 30   how long to listen
    LOG_LEVEL        default INFO discord.py / py-cord log verbosity
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from pathlib import Path

import discord
from discord.sinks import Sink
from dotenv import load_dotenv

# Load voice-recv/.env relative to this script (works from any cwd)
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
log = logging.getLogger("smoke_dave")


class CountingSink(Sink):
    """Records per-user PCM byte and frame counts; nothing is buffered."""

    def __init__(self) -> None:
        super().__init__()
        self.frames: dict[int, int] = {}
        self.bytes: dict[int, int] = {}
        self.first_frame_at: dict[int, float] = {}
        self.last_frame_at: dict[int, float] = {}

    def write(self, data, user) -> None:  # type: ignore[override]
        # `data` is a RawData with .decoded_data (PCM bytes); `user` is user_id.
        now = time.monotonic()
        if user not in self.first_frame_at:
            self.first_frame_at[user] = now
            log.info("first frame from user_id=%s", user)
        self.last_frame_at[user] = now
        self.frames[user] = self.frames.get(user, 0) + 1
        self.bytes[user] = self.bytes.get(user, 0) + len(data.decoded_data)


intents = discord.Intents.default()
intents.voice_states = True
intents.guilds = True
bot = discord.Bot(intents=intents)


async def on_recording_finished(sink: CountingSink, _channel) -> None:
    print("\n========== CAPTURE SUMMARY ==========")
    if not sink.frames:
        print("FAIL: zero frames received from any user.")
        print("  Possible causes:")
        print("   - Nobody was speaking in the VC.")
        print("   - The bot lacks Connect/Speak permissions on the VC.")
        print("   - DAVE handshake failed (the bug we're testing for).")
        print("   - py-cord's voice receive doesn't decode DAVE frames yet.")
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


@bot.event
async def on_ready() -> None:
    log.info("logged in as %s (id=%s)", bot.user, bot.user.id)
    log.info("bot is a member of %d guild(s):", len(bot.guilds))
    for g in bot.guilds:
        log.info("  - %s (id=%s, %d channels)", g.name, g.id, len(g.channels))
    guild = bot.get_guild(TEST_GUILD_ID)
    if guild is None:
        log.error(
            "TEST_GUILD_ID=%s not found. Either the bot was invited to a "
            "different server, or this ID is wrong. Update voice-recv/.env "
            "with the correct guild ID from the list above.",
            TEST_GUILD_ID,
        )
        await bot.close()
        return

    channel = guild.get_channel(TEST_VOICE_CHANNEL_ID)
    if channel is None or not isinstance(channel, discord.VoiceChannel):
        log.error(
            "voice channel %s not found in guild %s.",
            TEST_VOICE_CHANNEL_ID, guild.name,
        )
        await bot.close()
        return

    log.info("joining %s / #%s ...", guild.name, channel.name)
    try:
        vc: discord.VoiceClient = await channel.connect(timeout=20.0)
    except Exception:
        log.exception("voice connect failed")
        await bot.close()
        return

    log.info("voice connected. capturing for %ds ...", CAPTURE_SECONDS)
    sink = CountingSink()
    vc.start_recording(sink, on_recording_finished, channel)

    # Periodic progress while we wait
    deadline = time.monotonic() + CAPTURE_SECONDS
    while time.monotonic() < deadline:
        await asyncio.sleep(2)
        if not sink.frames:
            log.info("... no frames yet ...")
        else:
            for uid, frame_count in list(sink.frames.items()):
                log.info("... user=%s frames=%d bytes=%d", uid, frame_count, sink.bytes[uid])

    log.info("stopping recording")
    vc.stop_recording()
    # Give the on_recording_finished callback a moment to print
    await asyncio.sleep(1.0)
    await vc.disconnect(force=False)
    await bot.close()


@bot.event
async def on_disconnect() -> None:
    log.info("gateway disconnected")


def main() -> int:
    log.info("smoke_dave starting; capture=%ds", CAPTURE_SECONDS)
    log.info("guild=%s vc=%s", TEST_GUILD_ID, TEST_VOICE_CHANNEL_ID)
    try:
        bot.run(BOT_TOKEN)
    except KeyboardInterrupt:
        log.info("interrupted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
