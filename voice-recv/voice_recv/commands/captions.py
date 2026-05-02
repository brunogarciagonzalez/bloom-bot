"""Slash command tree + Stop button handler + shared teardown.

The four /captions subcommands implement the locked spec from 09 §4.5
(now retroactively §5.5 in the unified-bot design):

  /captions setup channel:#text   — admin sets the captions channel
  /captions on target:<lang>      — start; reject if active in different
                                    VC; hot-switch if same VC
  /captions off                   — stop; only callable by someone in
                                    the bot's VC
  /captions status                — ephemeral query

The Stop button on the activation marker funnels into the same
tear_down_session as /captions off and the empty-VC auto-stop, so all
three end-of-session paths produce identical Redis state, marker
edits, and audit log lines.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import discord
from discord import app_commands

from ..languages import TARGETS, TARGET_KEYS, is_target_key
from ..manager import VoiceManager
from ..render.activation_marker import (
    STOP_BUTTON_ID,
    edit_marker_to_language_switched,
    edit_marker_to_stopped,
    post_activation_marker,
)
from ..render.audit_log import post_audit_line, resolve_captions_channel
from ..storage.captions import (
    CaptionsActive,
    CaptionsConfig,
    get_store,
)

log = logging.getLogger("voice_recv.commands.captions")


# ---- shared teardown -------------------------------------------------------


async def tear_down_session(
    *,
    bot: discord.Client,
    manager: VoiceManager,
    guild: discord.Guild,
    active: CaptionsActive,
    actor_id: Optional[int],
    reason: str,  # 'manual' | 'button' | 'empty-vc'
) -> None:
    """Idempotent end-of-session: leave the VC, clear Redis, edit the
    marker to its stopped form, post the audit line."""
    try:
        await manager.leave(guild.id)
    except Exception:
        log.exception("manager.leave failed during teardown guild=%s", guild.id)
    try:
        await get_store().clear_active(guild.id)
    except Exception:
        log.exception("clear_active failed guild=%s", guild.id)

    captions_channel = await resolve_captions_channel(guild)
    if captions_channel is not None and active.marker_message_id is not None:
        await edit_marker_to_stopped(
            channel=captions_channel,
            marker_message_id=active.marker_message_id,
            target=active.target,
            stopped_by_id=actor_id,
            reason=reason,
        )

    if reason == "empty-vc":
        line = "🛑 Captions stopped — voice channel is empty."
    elif actor_id is not None:
        line = f"🛑 Captions stopped by <@{actor_id}>."
    else:
        line = "🛑 Captions stopped."
    await post_audit_line(captions_channel, line)
    log.info(
        "captions stopped guild=%s vc=%s reason=%s actor=%s",
        guild.id,
        active.voice_channel_id,
        reason,
        actor_id,
    )
    _ = bot  # currently unused; reserved for future channel-fetch fallbacks


# ---- helpers ---------------------------------------------------------------


def _ephemeral_error(interaction: discord.Interaction, message: str):
    return interaction.response.send_message(message, ephemeral=True)


# ---- /captions setup -------------------------------------------------------


async def _handle_setup(
    interaction: discord.Interaction, channel: discord.TextChannel
) -> None:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await _ephemeral_error(interaction, "Use this in a server.")
        return
    if not interaction.user.guild_permissions.manage_channels:
        await _ephemeral_error(
            interaction,
            "You need the **Manage Channels** permission to run `/captions setup`.",
        )
        return

    await get_store().set_config(
        interaction.guild.id, CaptionsConfig(text_channel_id=str(channel.id))
    )
    log.info(
        "captions setup guild=%s channel=%s by=%s",
        interaction.guild.id,
        channel.id,
        interaction.user.id,
    )
    await interaction.response.send_message(
        f"Captions will be posted in <#{channel.id}>. "
        "Members can now run `/captions on`.",
        ephemeral=True,
    )
    await post_audit_line(
        channel,
        f"⚙ Captions channel set to <#{channel.id}> by <@{interaction.user.id}>.",
    )


# ---- /captions on ----------------------------------------------------------


async def _handle_on(
    interaction: discord.Interaction,
    target: app_commands.Choice[str],
    *,
    manager: VoiceManager,
) -> None:
    guild = interaction.guild
    if guild is None or not isinstance(interaction.user, discord.Member):
        await _ephemeral_error(interaction, "Use this in a server.")
        return
    if not is_target_key(target.value):
        await _ephemeral_error(interaction, f"Unknown target language: {target.value}")
        return

    member = interaction.user
    target_key = target.value

    store = get_store()
    config = await store.get_config(guild.id)
    if config is None:
        await _ephemeral_error(
            interaction,
            "No captions channel configured yet. An admin must run `/captions setup` first.",
        )
        return

    member_vc = member.voice.channel if member.voice else None
    if member_vc is None:
        await _ephemeral_error(
            interaction, "Join a voice channel first, then run `/captions on`."
        )
        return

    captions_channel = await resolve_captions_channel(guild)
    if captions_channel is None:
        await _ephemeral_error(
            interaction,
            f"The configured captions channel is missing or not a text channel. "
            "Re-run `/captions setup`.",
        )
        return
    me = guild.me
    perms = captions_channel.permissions_for(me) if me else None
    if (
        perms is None
        or not perms.view_channel
        or not perms.send_messages
        or not perms.embed_links
    ):
        await _ephemeral_error(
            interaction,
            f"I can't post in <#{captions_channel.id}> — I need View Channel, "
            "Send Messages, and Embed Links there.",
        )
        return

    active = await store.get_active(guild.id)

    # Already active — same VC: hot-switch language; different VC: reject.
    if active is not None:
        if active.voice_channel_id != str(member_vc.id):
            await _ephemeral_error(
                interaction,
                f"Captions are already active in <#{active.voice_channel_id}>. "
                "Run `/captions off` there first.",
            )
            return
        if active.target == target_key:
            spec = TARGETS[target_key]
            await _ephemeral_error(
                interaction,
                f"Captions are already on with **{spec.display_name}** {spec.icon}.",
            )
            return
        # Hot-switch language. No VC bounce.
        updated = CaptionsActive(
            voice_channel_id=active.voice_channel_id,
            target=target_key,
            activated_by=str(member.id),
            activated_at=active.activated_at,
            marker_message_id=active.marker_message_id,
        )
        await store.set_active(guild.id, updated)
        log.info(
            "language switched guild=%s from=%s to=%s by=%s",
            guild.id,
            active.target,
            target_key,
            member.id,
        )
        if updated.marker_message_id is not None:
            await edit_marker_to_language_switched(
                channel=captions_channel,
                marker_message_id=updated.marker_message_id,
                voice_channel_id=int(updated.voice_channel_id),
                target=target_key,
                activated_by_id=member.id,
            )
        spec = TARGETS[target_key]
        await post_audit_line(
            captions_channel,
            f"🔁 Language switched to {spec.icon} **{spec.display_name}** by <@{member.id}>.",
        )
        await interaction.response.send_message(
            f"Switched captions to **{spec.display_name}** {spec.icon}.",
            ephemeral=True,
        )
        return

    # Fresh activation.
    await interaction.response.defer(ephemeral=True)
    try:
        await manager.join(guild.id, member_vc.id)
    except Exception as exc:
        log.exception("manager.join failed guild=%s vc=%s", guild.id, member_vc.id)
        await interaction.followup.send(
            f"Failed to join voice channel: {exc}", ephemeral=True
        )
        return

    marker = await post_activation_marker(
        channel=captions_channel,
        voice_channel_id=member_vc.id,
        target=target_key,
        activated_by_id=member.id,
    )
    fresh = CaptionsActive(
        voice_channel_id=str(member_vc.id),
        target=target_key,
        activated_by=str(member.id),
        activated_at=time.time(),
        marker_message_id=str(marker.id) if marker is not None else None,
    )
    await store.set_active(guild.id, fresh)
    log.info(
        "captions on guild=%s vc=%s target=%s by=%s marker=%s",
        guild.id,
        member_vc.id,
        target_key,
        member.id,
        fresh.marker_message_id,
    )
    await interaction.followup.send(
        f"Captions on — see <#{captions_channel.id}> for the live feed.",
        ephemeral=True,
    )


# ---- /captions off ---------------------------------------------------------


async def _handle_off(
    interaction: discord.Interaction, *, manager: VoiceManager
) -> None:
    guild = interaction.guild
    if guild is None or not isinstance(interaction.user, discord.Member):
        await _ephemeral_error(interaction, "Use this in a server.")
        return
    member = interaction.user

    active = await get_store().get_active(guild.id)
    if active is None:
        await _ephemeral_error(interaction, "Captions aren't on right now.")
        return

    member_vc_id = member.voice.channel.id if (member.voice and member.voice.channel) else None
    if member_vc_id is None or str(member_vc_id) != active.voice_channel_id:
        await _ephemeral_error(
            interaction,
            f"You must be in <#{active.voice_channel_id}> to stop captions.",
        )
        return

    await interaction.response.defer(ephemeral=True)
    await tear_down_session(
        bot=interaction.client,
        manager=manager,
        guild=guild,
        active=active,
        actor_id=member.id,
        reason="manual",
    )
    await interaction.followup.send("Captions stopped.", ephemeral=True)


# ---- /captions status ------------------------------------------------------


async def _handle_status(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        await _ephemeral_error(interaction, "Use this in a server.")
        return

    store = get_store()
    config = await store.get_config(guild.id)
    active = await store.get_active(guild.id)

    lines: list[str] = []
    if config is not None:
        lines.append(f"**Captions channel:** <#{config.text_channel_id}>")
    else:
        lines.append("**Captions channel:** _not configured — run `/captions setup`_")

    if active is not None:
        spec = TARGETS[active.target]
        since = int(time.time() - active.activated_at)
        lines.append(
            f"**Active:** translating <#{active.voice_channel_id}> "
            f"to {spec.icon} **{spec.display_name}**"
        )
        lines.append(
            f"**Activated by:** <@{active.activated_by}>  ({since}s ago)"
        )
    else:
        lines.append("**Active:** off")

    await interaction.response.send_message(
        "\n".join(lines), ephemeral=True
    )


# ---- Stop button handler ---------------------------------------------------


async def handle_stop_button(
    interaction: discord.Interaction, *, manager: VoiceManager
) -> None:
    guild = interaction.guild
    if guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "Use this in a server.", ephemeral=True
        )
        return
    member = interaction.user

    active = await get_store().get_active(guild.id)
    if active is None:
        await interaction.response.send_message(
            "Captions aren't on right now.", ephemeral=True
        )
        return

    member_vc_id = member.voice.channel.id if (member.voice and member.voice.channel) else None
    if member_vc_id is None or str(member_vc_id) != active.voice_channel_id:
        await interaction.response.send_message(
            f"You must be in <#{active.voice_channel_id}> to stop captions.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    await tear_down_session(
        bot=interaction.client,
        manager=manager,
        guild=guild,
        active=active,
        actor_id=member.id,
        reason="button",
    )
    await interaction.followup.send("Captions stopped.", ephemeral=True)


# ---- Tree assembly ---------------------------------------------------------


def build_captions_group(*, manager: VoiceManager) -> app_commands.Group:
    group = app_commands.Group(
        name="captions",
        description="Real-time English voice -> translated text captions.",
    )

    @group.command(name="setup", description="Pick the text channel where captions will be posted.")
    @app_commands.describe(channel="Text channel to post captions in.")
    async def setup(
        interaction: discord.Interaction, channel: discord.TextChannel
    ) -> None:
        await _handle_setup(interaction, channel)

    @group.command(name="on", description="Start captioning your current voice channel.")
    @app_commands.describe(target="Target language for captions.")
    @app_commands.choices(
        target=[
            app_commands.Choice(
                name=f"{TARGETS[k].icon} {TARGETS[k].display_name}", value=k
            )
            for k in TARGET_KEYS
        ]
    )
    async def on(
        interaction: discord.Interaction, target: app_commands.Choice[str]
    ) -> None:
        await _handle_on(interaction, target, manager=manager)

    @group.command(name="off", description="Stop captioning.")
    async def off(interaction: discord.Interaction) -> None:
        await _handle_off(interaction, manager=manager)

    @group.command(
        name="status",
        description="Show the current captions configuration and state.",
    )
    async def status(interaction: discord.Interaction) -> None:
        await _handle_status(interaction)

    return group


def make_button_dispatcher(*, manager: VoiceManager):
    """Returns the on_interaction handler for the persistent Stop button.
    Closes over the manager because the button click can't be passed args."""

    async def dispatch(interaction: discord.Interaction) -> None:
        if not interaction.type.name == "component":
            return
        cid = interaction.data.get("custom_id") if interaction.data else None
        if cid != STOP_BUTTON_ID:
            return
        await handle_stop_button(interaction, manager=manager)

    return dispatch
