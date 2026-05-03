"""Productionized DAVE-decrypt monkey-patch on discord-ext-voice-recv.

Why this exists: the `discord-ext-voice-recv` 0.5.3a release only does
transport-layer decryption (XSalsa20 / aead_xchacha20). It does NOT call
`davey.DaveSession.decrypt()`. So on a DAVE-enforced VC every received
packet hands DAVE-encrypted bytes to Opus and the decoder returns
"corrupted stream", which surfaces as "zero PCM frames" downstream.

Empirical proof + the original implementation: `voice-recv/scratch/smoke_dpy.py`
and `documentations/10-de-risk-results.md` §1.1.

Until upstream fixes this (or we vendor a fork), call `apply()` once at
startup, before any voice connection is attempted.
"""

from __future__ import annotations

import logging
import os

import davey
import discord
from discord.ext.voice_recv import rtp as voice_rtp
from discord.ext.voice_recv.reader import AudioReader

log = logging.getLogger("voice_recv.dave_patch")

_LIBOPUS_CANDIDATES = (
    # Linux (Debian / Ubuntu), the production target.
    "libopus.so.0",
    "/usr/lib/x86_64-linux-gnu/libopus.so.0",
    "/usr/lib/aarch64-linux-gnu/libopus.so.0",
    # macOS dev (Homebrew).
    "/opt/homebrew/lib/libopus.0.dylib",
    "/opt/homebrew/lib/libopus.dylib",
    "/usr/local/lib/libopus.0.dylib",
    "/usr/local/lib/libopus.dylib",
)


def _load_opus(explicit_path: str | None = None) -> None:
    """discord.py does NOT auto-load libopus on macOS. Without explicit
    load, RTP packets arrive but cannot be decoded -> OpusNotLoaded
    error in the receive callback."""
    if discord.opus.is_loaded():
        return

    candidates = [explicit_path] if explicit_path else []
    if env_override := os.environ.get("LIBOPUS_PATH"):
        candidates.append(env_override)
    candidates.extend(_LIBOPUS_CANDIDATES)

    for path in candidates:
        if not path:
            continue
        try:
            discord.opus.load_opus(path)
            log.info("loaded libopus from %s", path)
            return
        except (OSError, TypeError) as exc:
            log.debug("libopus probe %s failed: %s", path, exc)

    raise RuntimeError(
        "Could not load libopus. Set LIBOPUS_PATH or apt install libopus0."
    )


_orig_callback = AudioReader.callback


def _dave_aware_callback(self: AudioReader, packet_data: bytes) -> None:
    if voice_rtp.is_rtcp(packet_data):
        return _orig_callback(self, packet_data)

    packet = None
    try:
        packet = voice_rtp.decode_rtp(packet_data)
        packet.decrypted_data = self.decryptor.decrypt_rtp(packet)

        dave_session = getattr(self.voice_client._connection, "dave_session", None)
        if dave_session is not None and dave_session.ready:
            uid = self.voice_client._ssrc_to_id.get(packet.ssrc)
            if uid is None:
                # On a DAVE-enforced channel, an unknown SSRC means we
                # received a packet before the SPEAKING event mapped
                # ssrc -> user_id. Without uid we cannot call
                # dave_session.decrypt(), and feeding the still-
                # DAVE-encrypted bytes to the opus decoder triggers
                # `OpusError("corrupted stream")` which kills the
                # PacketRouter thread for the rest of the session.
                # Drop the packet; the next one for the same SSRC after
                # the SPEAKING event arrives will decrypt fine.
                if packet.is_silence():
                    return
                log.debug(
                    "dropping DAVE packet for unmapped ssrc %s", packet.ssrc
                )
                return
            if not dave_session.can_passthrough(uid):
                try:
                    packet.decrypted_data = dave_session.decrypt(
                        uid, davey.MediaType.audio, packet.decrypted_data
                    )
                except Exception:
                    log.exception(
                        "DAVE decrypt failed ssrc=%s user=%s", packet.ssrc, uid
                    )
                    return
    except Exception:
        # Discord's IP-discovery response is 74 bytes with [1] == 0x02; not a
        # real RTP packet, so silently skip rather than spam-log.
        if packet_data and len(packet_data) == 74 and packet_data[1] == 0x02:
            return
        log.exception("packet decode/decrypt failed")
        return

    if self.error:
        self.stop()
        return

    if packet.ssrc not in self.voice_client._ssrc_to_id:
        # Non-DAVE path: unknown SSRCs get a one-line breadcrumb. (For
        # DAVE we already returned above.) Silence frames are normal
        # housekeeping; ignore.
        if packet.is_silence():
            return
        log.info("received packet for unknown ssrc %s", packet.ssrc)

    self.speaking_timer.notify(packet.ssrc)
    try:
        self.packet_router.feed_rtp(packet)
    except Exception as e:
        log.exception("router error")
        self.error = e
        self.stop()


def _install_opus_fault_tolerance() -> None:
    """Stop one corrupted packet from killing the whole session.

    Default behavior in discord-ext-voice-recv: if the opus decoder
    raises (e.g. `OpusError: corrupted stream`), the exception
    propagates up through OpusEventDecoder.pop_data -> PacketRouter.
    _do_run -> PacketRouter.run, where it's logged but the router
    thread *exits*. No more audio is processed for the rest of the
    session.

    This happens routinely when the bot joins a VC where users are
    already mid-utterance — DAVE keys haven't ratcheted to include
    the bot's identity yet, so the first 1-N packets decrypt to
    garbage opus. With multiple already-speaking users at join time
    the chance of hitting one bad packet within seconds is high.

    Fix: monkey-patch OpusEventDecoder._process_packet to catch
    OpusError and return None. None propagates up as "no data this
    packet" — pop_data returns None, PacketRouter loops, life goes
    on. The dropped packet is one ~20 ms frame; inaudible.
    """
    from discord.ext.voice_recv.opus import PacketDecoder

    if getattr(PacketDecoder, "_opus_fault_tolerant", False):
        return

    _orig_process_packet = PacketDecoder._process_packet

    def _safe_process_packet(self, packet):
        try:
            return _orig_process_packet(self, packet)
        except discord.opus.OpusError as exc:
            log.debug(
                "opus decode failed (skipping packet) ssrc=%s: %s",
                getattr(packet, "ssrc", "?"),
                exc,
            )
            return None

    PacketDecoder._process_packet = _safe_process_packet
    PacketDecoder._opus_fault_tolerant = True
    log.info("opus fault tolerance installed (PacketDecoder)")


_applied = False


def apply(libopus_path: str | None = None) -> None:
    """Idempotent. Call once before connecting any voice client."""
    global _applied
    _load_opus(libopus_path)
    if _applied:
        return
    AudioReader.callback = _dave_aware_callback
    _install_opus_fault_tolerance()
    _applied = True
    log.info("DAVE-aware AudioReader.callback installed")
