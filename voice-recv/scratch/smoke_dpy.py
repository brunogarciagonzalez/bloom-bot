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

import davey
import discord
from discord.ext import voice_recv
from discord.ext.voice_recv import rtp as voice_rtp
from discord.ext.voice_recv.reader import AudioReader
from dotenv import load_dotenv

# discord.py does not auto-load libopus on macOS. Without this, RTP
# packets arrive but cannot be decoded -> looks like "FAIL: zero
# frames received" with an OpusNotLoaded traceback in the log.
if not discord.opus.is_loaded():
    for candidate in (
        os.environ.get("LIBOPUS_PATH"),
        "/opt/homebrew/lib/libopus.0.dylib",
        "/opt/homebrew/lib/libopus.dylib",
        "/usr/local/lib/libopus.0.dylib",
        "/usr/local/lib/libopus.dylib",
        "libopus.so.0",  # Linux
    ):
        if candidate is None:
            continue
        try:
            discord.opus.load_opus(candidate)
            break
        except (OSError, TypeError):
            continue

# discord-ext-voice-recv (0.5.3a) only does the transport-layer decryption
# (XSalsa20 / aead_xchacha20). It does NOT call davey.DaveSession.decrypt(),
# so on DAVE-enforced channels every packet hands DAVE-encrypted bytes to
# Opus, producing OpusError("corrupted stream"). Patch the reader's
# callback to inject the DAVE decrypt step after transport decrypt.
_orig_callback = AudioReader.callback


def _dave_aware_callback(self: AudioReader, packet_data: bytes) -> None:
    if voice_rtp.is_rtcp(packet_data):
        # RTCP isn't DAVE-encrypted; just defer to original.
        return _orig_callback(self, packet_data)

    packet = None
    try:
        packet = voice_rtp.decode_rtp(packet_data)
        packet.decrypted_data = self.decryptor.decrypt_rtp(packet)

        dave_session = getattr(self.voice_client._connection, "dave_session", None)
        if dave_session is not None and dave_session.ready:
            uid = self.voice_client._ssrc_to_id.get(packet.ssrc)
            if uid is not None and not dave_session.can_passthrough(uid):
                try:
                    packet.decrypted_data = dave_session.decrypt(
                        uid, davey.MediaType.audio, packet.decrypted_data
                    )
                except Exception:
                    logging.getLogger("dave_patch").exception(
                        "DAVE decrypt failed ssrc=%s user=%s", packet.ssrc, uid
                    )
                    return
    except Exception:
        if packet_data and len(packet_data) == 74 and packet_data[1] == 0x02:
            return  # ignore IP discovery packet
        logging.getLogger("dave_patch").exception("packet decode/decrypt failed")
        return

    if self.error:
        self.stop()
        return

    if packet.ssrc not in self.voice_client._ssrc_to_id:
        if packet.is_silence():
            return
        logging.getLogger("dave_patch").info(
            "Received packet for unknown ssrc %s", packet.ssrc
        )

    self.speaking_timer.notify(packet.ssrc)
    try:
        self.packet_router.feed_rtp(packet)
    except Exception as e:
        logging.getLogger("dave_patch").exception("router error")
        self.error = e
        self.stop()


AudioReader.callback = _dave_aware_callback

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
