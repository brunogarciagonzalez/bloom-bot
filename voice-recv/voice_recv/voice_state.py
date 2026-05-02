"""Auto-stop the captions session when the active VC empties out.

Wired to discord.py's `on_voice_state_update` event. Excludes bots from
the count, so the captioning bot itself sitting alone in the VC counts
as zero non-bot members and triggers the teardown.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord

from .storage.captions import get_store

if TYPE_CHECKING:
    from .commands.captions import tear_down_session
    from .manager import VoiceManager

log = logging.getLogger("voice_recv.voice_state")


def register(
    bot: discord.Client,
    manager: "VoiceManager",
    teardown_fn: "tear_down_session",
) -> None:
    """Attach the listener. Caller passes the teardown function to avoid
    a circular import (commands/captions.py imports from here for the
    Stop button path; voice_state.py would re-import from there)."""

    @bot.event  # type: ignore[misc]
    async def on_voice_state_update(
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        try:
            await _check_empty(bot, manager, teardown_fn, member, before, after)
        except Exception:
            log.exception("voice_state handler crashed")


async def _check_empty(
    bot: discord.Client,
    manager: "VoiceManager",
    teardown_fn: "tear_down_session",
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> None:
    # Only care about leaves (mute/deafen toggles fire this too).
    left_channel = before.channel
    if left_channel is None:
        return
    if after.channel is not None and after.channel.id == left_channel.id:
        return  # not a leave; same-channel state change
    if member.bot:
        return  # the bot itself moving in/out is handled by tear_down_session

    guild = member.guild
    active = await get_store().get_active(guild.id)
    if active is None:
        return
    if active.voice_channel_id != str(left_channel.id):
        return

    # Re-fetch the channel to get current member list (after the leave).
    channel = guild.get_channel(left_channel.id)
    if channel is None or not isinstance(channel, discord.VoiceChannel):
        return
    non_bot_count = sum(1 for m in channel.members if not m.bot)
    log.debug(
        "vc state update guild=%s vc=%s non_bot_count=%d",
        guild.id,
        channel.id,
        non_bot_count,
    )
    if non_bot_count > 0:
        return

    log.info("auto-stopping captions: vc empty guild=%s vc=%s", guild.id, channel.id)
    await teardown_fn(
        bot=bot,
        manager=manager,
        guild=guild,
        active=active,
        actor_id=None,
        reason="empty-vc",
    )
