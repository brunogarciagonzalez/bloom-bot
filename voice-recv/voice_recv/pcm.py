"""PCM transcoding for the STT pipeline.

Discord delivers Opus packets which `discord-ext-voice-recv` decodes to
**48 kHz signed-16 little-endian stereo** PCM. Whisper expects **16 kHz
signed-16 little-endian mono** PCM (16-bit WAV). This module bridges the
two with no subprocess calls — pure numpy + scipy.

Two shapes ship out:
    - `to_mono_16k(pcm48_stereo: bytes) -> np.ndarray[int16]`
        Just the resampled mono samples (e.g., for downstream chaining).
    - `to_wav_16k_mono(pcm48_stereo: bytes) -> bytes`
        Same samples, wrapped in a RIFF WAV header so STT can `hound::
        WavReader::new` straight off the request body.
"""

from __future__ import annotations

import io
import wave

import numpy as np
from scipy.signal import decimate

INPUT_RATE_HZ = 48_000
OUTPUT_RATE_HZ = 16_000
DECIMATE_FACTOR = INPUT_RATE_HZ // OUTPUT_RATE_HZ  # 3
ASSUMED_CHANNELS = 2


def to_mono_16k(pcm48_stereo: bytes) -> np.ndarray:
    """Stereo s16 PCM at 48 kHz -> mono int16 PCM at 16 kHz.

    Returns a 1-D numpy int16 array. Empty input returns empty array.
    """
    if not pcm48_stereo:
        return np.zeros(0, dtype=np.int16)

    # Frame count must be even for stereo s16 (4 bytes/frame). If we got
    # an odd byte count, drop the trailing byte rather than crash —
    # voice-recv occasionally hands us a partial packet on stop.
    if len(pcm48_stereo) % 4 != 0:
        pcm48_stereo = pcm48_stereo[: len(pcm48_stereo) // 4 * 4]
        if not pcm48_stereo:
            return np.zeros(0, dtype=np.int16)

    samples = np.frombuffer(pcm48_stereo, dtype=np.int16).reshape(-1, ASSUMED_CHANNELS)
    # Average two channels in int32 to avoid overflow on full-scale samples.
    mono48 = samples.astype(np.int32).mean(axis=1).astype(np.int16)
    # Decimate by 3 with FIR + zero-phase to cleanly downsample 48k -> 16k.
    # `decimate` applies an anti-alias filter automatically; we don't
    # need to design our own.
    mono16 = decimate(mono48, DECIMATE_FACTOR, ftype="fir", zero_phase=True)
    return mono16.astype(np.int16)


def to_wav_16k_mono(pcm48_stereo: bytes) -> bytes:
    """Stereo s16 PCM at 48 kHz -> in-memory 16 kHz mono PCM WAV bytes."""
    mono16 = to_mono_16k(pcm48_stereo)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(OUTPUT_RATE_HZ)
        wav.writeframes(mono16.tobytes())
    return buf.getvalue()


def estimate_duration_s(pcm48_stereo_bytes: int) -> float:
    """Wall-clock duration of a 48 kHz s16 stereo buffer, in seconds."""
    # 4 bytes per frame (2 channels * 2 bytes each); 48000 frames per s.
    return pcm48_stereo_bytes / 4 / INPUT_RATE_HZ
