"""FastAPI control plane for the voice sidecar.

The Node bot calls these to drive the gateway client:
    POST /voice/join   { guildId, voiceChannelId }   -> 204
    POST /voice/leave  { guildId, voiceChannelId? }  -> 204
    GET  /health                                     -> { ok, ready, currentVCs }

Auth: x-bot-secret header == SIDECAR_SHARED_SECRET. Constant-time
compare. (The reverse direction — sidecar -> bot — uses an HMAC of
the body, see bot_client.py. Asymmetric but each direction is
appropriate: join/leave have no body integrity to protect, just
caller authenticity.)
"""

from __future__ import annotations

import hmac
import logging
from typing import Optional

import discord
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .env import Settings
from .manager import VoiceManager

log = logging.getLogger("voice_recv.server")


class JoinReq(BaseModel):
    guildId: str = Field(..., min_length=1)
    voiceChannelId: str = Field(..., min_length=1)
    # Bot may also send `target`; we accept-and-ignore (the sidecar
    # doesn't translate, just captures).
    model_config = {"extra": "ignore"}


class LeaveReq(BaseModel):
    guildId: str = Field(..., min_length=1)
    voiceChannelId: Optional[str] = None
    model_config = {"extra": "ignore"}


def build_app(
    *, client: discord.Client, manager: VoiceManager, settings: Settings
) -> FastAPI:
    app = FastAPI(title="voice-recv sidecar", version="0.1.0")
    secret_bytes = settings.SIDECAR_SHARED_SECRET.encode("utf-8")

    def _check_auth(provided: str | None) -> None:
        if not provided:
            raise HTTPException(status_code=401, detail="missing x-bot-secret")
        if not hmac.compare_digest(provided.encode("utf-8"), secret_bytes):
            raise HTTPException(status_code=401, detail="bad secret")

    @app.get("/health")
    async def health() -> dict:
        return {
            "ok": True,
            "ready": client.is_ready(),
            "currentVCs": [
                {"guildId": str(gid), "voiceChannelId": str(s.voice_channel_id)}
                for gid, s in manager._sessions.items()  # noqa: SLF001 (test-friendly)
            ],
        }

    @app.post("/voice/join", status_code=204)
    async def voice_join(
        req: JoinReq,
        request: Request,
        x_bot_secret: Optional[str] = Header(default=None, alias="x-bot-secret"),
    ) -> None:
        _check_auth(x_bot_secret)
        if not client.is_ready():
            raise HTTPException(status_code=503, detail="discord client not ready")
        try:
            guild_id = int(req.guildId)
            voice_channel_id = int(req.voiceChannelId)
        except ValueError:
            raise HTTPException(status_code=400, detail="ids must be numeric")
        try:
            await manager.join(guild_id, voice_channel_id)
        except Exception as exc:
            log.exception("voice/join failed: guild=%s vc=%s", guild_id, voice_channel_id)
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/voice/leave", status_code=204)
    async def voice_leave(
        req: LeaveReq,
        request: Request,
        x_bot_secret: Optional[str] = Header(default=None, alias="x-bot-secret"),
    ) -> None:
        _check_auth(x_bot_secret)
        try:
            guild_id = int(req.guildId)
        except ValueError:
            raise HTTPException(status_code=400, detail="guildId must be numeric")
        try:
            await manager.leave(guild_id)
        except Exception as exc:
            log.exception("voice/leave failed: guild=%s", guild_id)
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return app
