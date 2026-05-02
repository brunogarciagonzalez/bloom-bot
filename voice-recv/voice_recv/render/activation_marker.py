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
    """Persistent view (timeout=None + custom_id) for the live captions
    session. Registered once at bot startup via bot.add_view(); discord.py
    routes any button click with this custom_id back here, even after a
    restart.

    The actual auth + teardown logic lives in commands/captions.py
    (handle_stop_button) so the slash command, the button, and the
    empty-VC auto-stop all funnel through one teardown function. The
    button method just resolves the manager off the bot and delegates."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Stop captions",
        style=discord.ButtonStyle.danger,
        custom_id=STOP_BUTTON_ID,
    )
    async def stop_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        # Lazy import to break the activation_marker -> commands -> activation_marker cycle.
        from ..commands.captions import handle_stop_button  # noqa: PLC0415

        manager = getattr(interaction.client, "captions_manager", None)
        if manager is None:
            await interaction.response.send_message(
                "Bot is still starting up. Try again in a moment.", ephemeral=True
            )
            return
        _ = button  # signature-required, unused
        await handle_stop_button(interaction, manager=manager)


def _disabled_stop_row() -> discord.ui.View:
    """For the marker-stopped state. Uses a unique custom_id so it won't
    accidentally route to the persistent live-button handler."""
    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            label="Stop captions",
            style=discord.ButtonStyle.danger,
            custom_id=STOP_BUTTON_ID + ":disabled",
            disabled=True,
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
            view=StopCaptionsView(),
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
            view=StopCaptionsView(),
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
            view=_disabled_stop_row(),
        )
    except (discord.NotFound, discord.HTTPException):
        log.warning(
            "failed to edit marker to stopped msg=%s",
            marker_message_id,
            exc_info=True,
        )
