"""Standalone slash-command deploy.

The bot also syncs in setup_hook on startup, so this script is only
needed if you've changed commands but don't want to restart the bot
to push them.

Usage:
    python -m voice_recv.scripts.deploy_commands           # global
    python -m voice_recv.scripts.deploy_commands --guild=ID  # guild-scoped
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import discord
from discord.ext import commands

# Import the production wiring without spinning up the gateway.
from voice_recv.commands.captions import build_captions_group
from voice_recv.env import get_settings
from voice_recv.log_setup import setup as setup_logging


class _DeployBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)


async def _amain() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--guild", default=None, help="Guild id to scope commands to.")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    log = logging.getLogger("voice_recv.deploy_commands")

    bot = _DeployBot()
    # build_captions_group wants a manager; for sync we don't run anything,
    # so pass a sentinel — the @command callbacks won't fire here.
    bot.tree.add_command(build_captions_group(manager=None))  # type: ignore[arg-type]

    await bot.login(settings.BOT_TOKEN)
    try:
        guild_id = args.guild or settings.GUILD_ID
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
            log.info("synced %d commands to guild=%s", len(synced), guild_id)
        else:
            synced = await bot.tree.sync()
            log.info(
                "synced %d global commands (propagation up to ~1 hour)",
                len(synced),
            )
    finally:
        await bot.close()
    return 0


def main() -> None:
    sys.exit(asyncio.run(_amain()))


if __name__ == "__main__":
    main()
