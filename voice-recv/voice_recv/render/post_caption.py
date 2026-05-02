"""Caption embed renderer.

One embed per utterance. Layout (Design B'''', 2026-05-02):

    ┌────────────────────────────────────────────┐
    │ ▌  [avatar] display_name                   │
    │ ▌                                          │
    │ ▌   ### {translated text}   ← H3 = larger  │
    │ ▌                                          │
    │ ▌   > {original english}    ← blockquote   │
    └────────────────────────────────────────────┘

- Translation rendered as a markdown H3 (`### ...`) — bigger than
  body text without being as loud as H2. The unambiguous visual hero
  but doesn't dominate the channel scroll.
- Original as a Discord blockquote (`> ...`) — soft left bar, muted
  color, always visible, no clicks.
- Card auto-sizes to its widest line. Earlier iterations enforced a
  uniform 600 px width via a transparent spacer image, but Discord
  pads ~30-50 px of vertical space around any embed image regardless
  of declared height — the cure was worse than the visual jaggedness
  it was trying to fix. Auto-width reads as normal Discord chat
  behavior in a real session.
- No timestamp / footer text. Discord renders the message-create
  timestamp on hover already.
- A SINGLE accent color (Discord blurple #5865F2) across all target
  languages — keeps a wall of cards calm.
- RTL targets (Arabic, Sorani) get a U+200F mark prefix on the
  translation so the H2 line renders right-to-left correctly.
"""

from __future__ import annotations

import logging

import discord

from ..languages import TARGETS

log = logging.getLogger("voice_recv.render.post_caption")

_RTL_MARK = "‏"

# Single fixed accent color across all targets. Discord blurple
# (#5865F2) — harmonizes with the platform chrome and recedes
# pleasantly when many cards stack.
ACCENT_COLOR = 0x5865F2


def _blockquote(text: str) -> str:
    """Prefix every non-empty line with `> ` so Discord renders it as
    a single blockquote block. Empty lines get a bare `>` to maintain
    the visual lane."""
    lines = text.splitlines() or [text]
    return "\n".join(f"> {line}" if line.strip() else ">" for line in lines)


async def post_caption(
    *,
    channel: discord.TextChannel,
    speaker: discord.Member | discord.User,
    original_text: str,
    translated_text: str,
    target: str,
) -> None:
    spec = TARGETS[target]

    translated = (
        f"{_RTL_MARK}{translated_text}"
        if spec.direction == "rtl"
        else translated_text
    )
    # H3 (`### `) — bigger than body text but a step down from H2.
    # Big enough to be the visual hero, small enough that a wall of
    # cards doesn't dominate the scroll.
    description = f"### {translated}\n\n{_blockquote(original_text)}"

    avatar = (
        speaker.display_avatar.with_size(64).url
        if hasattr(speaker, "display_avatar") and speaker.display_avatar
        else (speaker.avatar.url if getattr(speaker, "avatar", None) else None)
    )

    embed = discord.Embed(
        description=description,
        color=ACCENT_COLOR,
    )
    embed.set_author(
        name=getattr(speaker, "display_name", speaker.name),
        icon_url=avatar,
    )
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
