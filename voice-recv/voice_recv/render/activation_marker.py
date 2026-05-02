"""Activation marker — the embed + Stop button posted when /captions on
runs, and the in-place edits when language switches or the session ends.

The Stop button is a persistent View (`timeout=None` + a stable
`custom_id`). It must be re-registered at bot startup via
`bot.add_view(StopCaptionsView())` so clicks survive a restart.

Stop button auth + teardown live in `commands/captions.py` so the
button, the slash command, and the empty-VC auto-stop all funnel
through one teardown function.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

import discord

from ..languages import TARGETS

log = logging.getLogger("voice_recv.render.activation_marker")

_TITLE_ACTIVE = "Live captions on"
_TITLE_ENDED = "Live captions ended"
STOP_BUTTON_ID = "captions:stop"


def _build_active_embed(
    *, voice_channel_id: int, target: str, activated_by_id: int
) -> discord.Embed:
    spec = TARGETS[target]
    embed = discord.Embed(
        title=_TITLE_ACTIVE,
        color=spec.accent_color,
        description=(
            f"Translating English voice in <#{voice_channel_id}> "
            f"to {spec.icon} **{spec.display_name}**.\n"
            f"Started by <@{activated_by_id}>."
        ),
    )
    embed.set_footer(text="Press the button or run /captions off to stop.")
    return embed


def _build_ended_embed(
    *,
    target: str,
    stopped_by_id: Optional[int],
    reason: str,
) -> discord.Embed:
    spec = TARGETS[target]
    now = datetime.now(timezone.utc)
    if reason == "empty-vc":
        ended_by = "voice channel emptied"
    elif stopped_by_id is not None:
        ended_by = f"by <@{stopped_by_id}>"
    else:
        ended_by = "stopped"
    return discord.Embed(
        title=_TITLE_ENDED,
        color=spec.accent_color,
        description=(
            f"Was translating to {spec.icon} **{spec.display_name}**. "
            f"Ended {ended_by} at {now.strftime('%H:%M')} UTC."
        ),
    )


# ---- Persistent Stop button view -------------------------------------------


class StopCaptionsView(discord.ui.View):
    """Click handler is wired in commands/captions.py (registered as a
    persistent view at bot startup; see CaptionsBot.setup_hook).

    discord.py finds the right View by matching the custom_id on the
    button — no per-message View registration needed."""

    def __init__(self) -> None:
        super().__init__(timeout=None)


def _stop_row(disabled: bool = False) -> discord.ui.View:
    """Return a one-button row (custom_id matches StopCaptionsView's
    button so persistent view dispatch finds the handler)."""
    view = StopCaptionsView()
    view.add_item(
        discord.ui.Button(
            label="Stop captions",
            style=discord.ButtonStyle.danger,
            custom_id=STOP_BUTTON_ID,
            disabled=disabled,
        )
    )
    return view


# ---- Marker operations -----------------------------------------------------


async def post_activation_marker(
    *,
    channel: discord.TextChannel,
    voice_channel_id: int,
    target: str,
    activated_by_id: int,
) -> Optional[discord.Message]:
    try:
        return await channel.send(
            embed=_build_active_embed(
                voice_channel_id=voice_channel_id,
                target=target,
                activated_by_id=activated_by_id,
            ),
            view=_stop_row(disabled=False),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("failed to post activation marker", exc_info=True)
        return None


async def edit_marker_to_language_switched(
    *,
    channel: discord.TextChannel,
    marker_message_id: str,
    voice_channel_id: int,
    target: str,
    activated_by_id: int,
) -> None:
    try:
        msg = await channel.fetch_message(int(marker_message_id))
        await msg.edit(
            embed=_build_active_embed(
                voice_channel_id=voice_channel_id,
                target=target,
                activated_by_id=activated_by_id,
            ),
            view=_stop_row(disabled=False),
        )
    except (discord.NotFound, discord.HTTPException):
        log.warning(
            "failed to edit marker for language switch msg=%s",
            marker_message_id,
            exc_info=True,
        )


async def edit_marker_to_stopped(
    *,
    channel: discord.TextChannel,
    marker_message_id: str,
    target: str,
    stopped_by_id: Optional[int],
    reason: str,
) -> None:
    try:
        msg = await channel.fetch_message(int(marker_message_id))
        await msg.edit(
            embed=_build_ended_embed(
                target=target, stopped_by_id=stopped_by_id, reason=reason
            ),
            view=_stop_row(disabled=True),
        )
    except (discord.NotFound, discord.HTTPException):
        log.warning(
            "failed to edit marker to stopped msg=%s",
            marker_message_id,
            exc_info=True,
        )
