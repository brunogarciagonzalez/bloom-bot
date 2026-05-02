"""Public audit log lines + the captions-channel resolver.

Audit lines are plain messages (not embeds) posted into the configured
captions channel. They're how mods see who ran what — the v1 anti-griefing
story per 09 §4.5.2 (which carries over to the unified bot unchanged).
"""

from __future__ import annotations

import logging
from typing import Optional

import discord

from ..storage.captions import get_store

log = logging.getLogger("voice_recv.render.audit_log")


async def resolve_captions_channel(
    guild: discord.Guild,
) -> Optional[discord.TextChannel]:
    """Look up the configured captions channel for this guild.

    Returns None if not configured, the channel was deleted, or it's
    not a text channel anymore.
    """
    config = await get_store().get_config(guild.id)
    if not config:
        return None
    try:
        channel_id = int(config.text_channel_id)
    except (TypeError, ValueError):
        return None
    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.NotFound:
            return None
        except discord.Forbidden:
            log.warning("no perms to fetch captions channel guild=%s", guild.id)
            return None
    if not isinstance(channel, discord.TextChannel):
        return None
    return channel


async def post_audit_line(
    channel: Optional[discord.TextChannel], line: str
) -> None:
    """Best-effort: a missing channel or send failure logs and noops.

    Audit log is observability, not a control surface — never let it
    block a session-affecting action.
    """
    if channel is None:
        log.warning("audit channel unavailable: %s", line)
        return
    try:
        await channel.send(
            content=line,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("audit log post failed: %s", line, exc_info=True)
