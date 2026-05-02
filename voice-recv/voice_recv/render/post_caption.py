"""Caption embed renderer.

One embed per utterance. RTL-marked when target.direction == 'rtl'
(Arabic, Sorani) so the description renders right-to-left inline.
"""

from __future__ import annotations

import logging

import discord

from ..languages import TARGETS

log = logging.getLogger("voice_recv.render.post_caption")

_RTL_MARK = "‏"


async def post_caption(
    *,
    channel: discord.TextChannel,
    speaker: discord.Member | discord.User,
    original_text: str,
    translated_text: str,
    target: str,
) -> None:
    spec = TARGETS[target]
    description = (
        f"{_RTL_MARK}{translated_text}"
        if spec.direction == "rtl"
        else translated_text
    )

    avatar = (
        speaker.display_avatar.with_size(64).url
        if hasattr(speaker, "display_avatar")
        else speaker.avatar.url if speaker.avatar else None
    )

    embed = discord.Embed(
        description=description,
        color=spec.accent_color,
    )
    embed.set_author(
        name=getattr(speaker, "display_name", speaker.name),
        icon_url=avatar,
    )
    embed.set_footer(text=f"{spec.icon} {original_text}")

    try:
        await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning(
            "post_caption failed channel=%s speaker=%s target=%s",
            channel.id,
            speaker.id,
            target,
            exc_info=True,
        )
