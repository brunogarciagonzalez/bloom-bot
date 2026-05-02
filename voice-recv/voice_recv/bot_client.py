"""Async client that POSTs transcripts to the Node bot's /transcript endpoint.

Contract (matches bot/src/server.ts):
    POST /transcript
        content-type: application/json
        x-sidecar-auth: hex(HMAC-SHA256(raw body, SIDECAR_SHARED_SECRET))
        body: {
            guildId, voiceChannelId, userId,
            englishText, capturedAt (epoch seconds, optional)
        }
    -> 204 on success, 401 on bad signature, 4xx on schema fail.
"""

from __future__ import annotations

import hmac
import json
import logging
from hashlib import sha256

import httpx

log = logging.getLogger("voice_recv.bot")


class BotClient:
    def __init__(
        self,
        base_url: str,
        shared_secret: str,
        timeout_s: float = 10.0,
    ) -> None:
        self._base = str(base_url).rstrip("/")
        self._secret = shared_secret.encode("utf-8")
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s))

    async def send_transcript(
        self,
        *,
        guild_id: int,
        voice_channel_id: int,
        user_id: int,
        english_text: str,
        captured_at: float | None = None,
    ) -> None:
        # Compact JSON, no whitespace, fixed key order — must be byte-identical
        # to what the bot HMAC-verifies (Fastify reads raw bytes via parseAs:'string').
        payload = {
            "guildId": str(guild_id),
            "voiceChannelId": str(voice_channel_id),
            "userId": str(user_id),
            "englishText": english_text,
        }
        if captured_at is not None:
            payload["capturedAt"] = int(captured_at)

        body = json.dumps(payload, separators=(",", ":"))
        sig = hmac.new(self._secret, body.encode("utf-8"), sha256).hexdigest()

        resp = await self._client.post(
            self._base + "/transcript",
            content=body,
            headers={
                "content-type": "application/json",
                "x-sidecar-auth": sig,
            },
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"bot /transcript returned {resp.status_code}: {resp.text[:200]}",
                request=resp.request,
                response=resp,
            )

    async def aclose(self) -> None:
        await self._client.aclose()
