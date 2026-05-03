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
  translation so the H3 line renders right-to-left correctly.

Three "states" a card can be in (used by sync vs optimistic pipelines):
- **translated** — final, both translation + original visible. The
  only state a sync-pipeline card ever has.
- **loading** — placeholder card; translation slot shows
  `_translating…_` while the MT call is in flight. Optimistic-pipeline
  posts in this state and edits to **translated** on completion.
- **failed** — translation slot shows `_translation failed_` after
  MT timed out. Visible error state so the user knows to try again.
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

_LOADING_PLACEHOLDER = "_translating…_"
_FAILED_PLACEHOLDER = "_translation failed_"


def _blockquote(text: str) -> str:
    """Prefix every non-empty line with `> ` so Discord renders it as
    a single blockquote block. Empty lines get a bare `>` to maintain
    the visual lane."""
    lines = text.splitlines() or [text]
    return "\n".join(f"> {line}" if line.strip() else ">" for line in lines)


def _build_translated_description(translated_text: str, original_text: str, target: str) -> str:
    spec = TARGETS[target]
    translated = (
        f"{_RTL_MARK}{translated_text}"
        if spec.direction == "rtl"
        else translated_text
    )
    return f"### {translated}\n\n{_blockquote(original_text)}"


def _build_loading_description(original_text: str) -> str:
    # Translation slot shows the placeholder; original is already
    # available so we render it in its final blockquote position.
    return f"### {_LOADING_PLACEHOLDER}\n\n{_blockquote(original_text)}"


def _build_failed_description(original_text: str) -> str:
    return f"### {_FAILED_PLACEHOLDER}\n\n{_blockquote(original_text)}"


def _resolve_avatar(speaker: discord.Member | discord.User) -> str | None:
    if hasattr(speaker, "display_avatar") and speaker.display_avatar:
        return speaker.display_avatar.with_size(64).url
    if getattr(speaker, "avatar", None):
        return speaker.avatar.url
    return None


def _build_embed(
    *,
    speaker: discord.Member | discord.User,
    description: str,
) -> discord.Embed:
    embed = discord.Embed(description=description, color=ACCENT_COLOR)
    embed.set_author(
        name=getattr(speaker, "display_name", speaker.name),
        icon_url=_resolve_avatar(speaker),
    )
    return embed


# ---- sync pipeline: one-shot post -----------------------------------------


async def post_caption(
    *,
    channel: discord.TextChannel,
    speaker: discord.Member | discord.User,
    original_text: str,
    translated_text: str,
    target: str,
) -> None:
    """Sync mode: post the final card after MT has completed."""
    embed = _build_embed(
        speaker=speaker,
        description=_build_translated_description(translated_text, original_text, target),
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


# ---- optimistic pipeline: post placeholder, edit on completion ------------


async def post_caption_loading(
    *,
    channel: discord.TextChannel,
    speaker: discord.Member | discord.User,
    original_text: str,
) -> discord.Message | None:
    """Optimistic mode step 1: post the placeholder card the moment
    STT returns. Returns the Message so the caller can edit it later
    when MT finishes (or times out). None on send failure."""
    embed = _build_embed(
        speaker=speaker,
        description=_build_loading_description(original_text),
    )
    try:
        return await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning(
            "post_caption_loading failed channel=%s speaker=%s",
            channel.id,
            speaker.id,
            exc_info=True,
        )
        return None


async def edit_caption_translated(
    *,
    message: discord.Message,
    speaker: discord.Member | discord.User,
    original_text: str,
    translated_text: str,
    target: str,
) -> None:
    """Optimistic mode step 2 (success): swap the placeholder for the
    real translation."""
    embed = _build_embed(
        speaker=speaker,
        description=_build_translated_description(translated_text, original_text, target),
    )
    try:
        await message.edit(embed=embed)
    except discord.HTTPException:
        log.warning(
            "edit_caption_translated failed message=%s",
            message.id,
            exc_info=True,
        )


async def edit_caption_failed(
    *,
    message: discord.Message,
    speaker: discord.Member | discord.User,
    original_text: str,
) -> None:
    """Optimistic mode step 2 (failure): swap the placeholder for a
    visible failure state. Caller has already given up on the MT
    call by this point."""
    embed = _build_embed(
        speaker=speaker,
        description=_build_failed_description(original_text),
    )
    try:
        await message.edit(embed=embed)
    except discord.HTTPException:
        log.warning(
            "edit_caption_failed failed message=%s",
            message.id,
            exc_info=True,
        )
