"""Redis-backed state for the captions feature.

Two keys per guild:
    captions:config:<guildId>   — JSON {"textChannelId": "..."} (persistent)
    captions:active:<guildId>   — JSON
        {"voiceChannelId", "target", "activatedBy", "activatedAt",
         "markerMessageId"}  (19 h TTL safety net)

Schema is camelCase to stay byte-compatible with the retired
bot/src/storage/captions.ts so a forensic Redis dump from either era
parses the same way.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Optional

import redis.asyncio as redis

from ..languages import is_target_key

log = logging.getLogger("voice_recv.storage.captions")

ACTIVE_TTL_SECONDS = 19 * 60 * 60


@dataclass
class CaptionsConfig:
    text_channel_id: str


@dataclass
class CaptionsActive:
    voice_channel_id: str
    target: str
    activated_by: str
    activated_at: float  # epoch seconds
    marker_message_id: Optional[str]  # discord message id of the activation marker


def _config_key(guild_id: int) -> str:
    return f"captions:config:{guild_id}"


def _active_key(guild_id: int) -> str:
    return f"captions:active:{guild_id}"


def _parse_config(raw: str | None) -> Optional[CaptionsConfig]:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    text_channel_id = data.get("textChannelId")
    if not isinstance(text_channel_id, str):
        return None
    return CaptionsConfig(text_channel_id=text_channel_id)


def _parse_active(raw: str | None) -> Optional[CaptionsActive]:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    target = data.get("target")
    voice_channel_id = data.get("voiceChannelId")
    activated_by = data.get("activatedBy")
    activated_at = data.get("activatedAt")
    if (
        not isinstance(voice_channel_id, str)
        or not isinstance(target, str)
        or not is_target_key(target)
        or not isinstance(activated_by, str)
        or not isinstance(activated_at, (int, float))
    ):
        return None
    marker = data.get("markerMessageId")
    if marker is not None and not isinstance(marker, str):
        marker = None
    return CaptionsActive(
        voice_channel_id=voice_channel_id,
        target=target,
        activated_by=activated_by,
        activated_at=float(activated_at),
        marker_message_id=marker,
    )


def _serialize_active(a: CaptionsActive) -> str:
    return json.dumps(
        {
            "voiceChannelId": a.voice_channel_id,
            "target": a.target,
            "activatedBy": a.activated_by,
            "activatedAt": a.activated_at,
            "markerMessageId": a.marker_message_id,
        },
        separators=(",", ":"),
    )


class CaptionsStore:
    def __init__(self, url: str) -> None:
        self._redis: redis.Redis = redis.from_url(url, decode_responses=True)

    async def get_config(self, guild_id: int) -> Optional[CaptionsConfig]:
        return _parse_config(await self._redis.get(_config_key(guild_id)))

    async def set_config(self, guild_id: int, config: CaptionsConfig) -> None:
        await self._redis.set(
            _config_key(guild_id),
            json.dumps({"textChannelId": config.text_channel_id}, separators=(",", ":")),
        )

    async def get_active(self, guild_id: int) -> Optional[CaptionsActive]:
        return _parse_active(await self._redis.get(_active_key(guild_id)))

    async def set_active(self, guild_id: int, active: CaptionsActive) -> None:
        await self._redis.set(
            _active_key(guild_id),
            _serialize_active(active),
            ex=ACTIVE_TTL_SECONDS,
        )

    async def clear_active(self, guild_id: int) -> None:
        await self._redis.delete(_active_key(guild_id))

    async def aclose(self) -> None:
        await self._redis.aclose()


# Singleton wiring (touched at boot to surface a bad REDIS_URL early).
_store: CaptionsStore | None = None


def init_store(url: str) -> CaptionsStore:
    global _store
    if _store is None:
        _store = CaptionsStore(url)
    return _store


def get_store() -> CaptionsStore:
    if _store is None:
        raise RuntimeError("CaptionsStore not initialized; call init_store() first")
    return _store


async def close_store() -> None:
    global _store
    if _store is not None:
        await _store.aclose()
        _store = None
