"""voice-recv sidecar entrypoint.

Boots the discord.py gateway client, the FastAPI control-plane server,
and the segmenter, all in a single asyncio event loop. SIGTERM/SIGINT
trigger graceful teardown of any active VC sessions.

Run:
    .venv-dpy/bin/python -m voice_recv
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

import discord
import uvicorn
from discord.ext import voice_recv  # noqa: F401  (registers the extension)

from . import dave_patch
from .bot_client import BotClient
from .env import get_settings
from .log_setup import setup as setup_logging
from .manager import VoiceManager
from .server import build_app
from .stt_client import SttClient


async def amain() -> int:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    log = logging.getLogger("voice_recv.main")

    log.info(
        "starting voice-recv sidecar | http=%s:%d stt=%s bot=%s gap_ms=%d cutoff_s=%.1f",
        settings.HTTP_HOST,
        settings.HTTP_PORT,
        settings.STT_URL,
        settings.BOT_INGEST_URL,
        settings.PACKET_GAP_MS,
        settings.HARD_CUTOFF_S,
    )

    # Load libopus + install the DAVE-aware AudioReader.callback. Must
    # happen before any voice connection is attempted.
    dave_patch.apply(libopus_path=settings.LIBOPUS_PATH)

    intents = discord.Intents.default()
    intents.voice_states = True
    intents.guilds = True
    intents.members = False  # not needed; we pass user objects directly
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready() -> None:
        log.info(
            "gateway ready user=%s guilds=%d",
            client.user.tag if client.user else "?",
            len(client.guilds),
        )

    stt = SttClient(str(settings.STT_URL))
    bot = BotClient(str(settings.BOT_INGEST_URL), settings.SIDECAR_SHARED_SECRET)
    manager = VoiceManager(client=client, settings=settings, stt=stt, bot=bot)
    app = build_app(client=client, manager=manager, settings=settings)

    config = uvicorn.Config(
        app,
        host=settings.HTTP_HOST,
        port=settings.HTTP_PORT,
        log_config=None,  # we configured root logger above
        access_log=False,  # too noisy; we have our own audit
    )
    server = uvicorn.Server(config)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()

    def _signal_handler(sig_name: str) -> None:
        log.info("shutdown requested via %s", sig_name)
        stop.set()

    for sig_name, sig_num in (("SIGTERM", signal.SIGTERM), ("SIGINT", signal.SIGINT)):
        try:
            loop.add_signal_handler(sig_num, _signal_handler, sig_name)
        except NotImplementedError:
            # Windows lacks add_signal_handler in some loops; fine for our targets.
            pass

    bot_task = loop.create_task(client.start(settings.BOT_TOKEN), name="discord-gateway")
    server_task = loop.create_task(server.serve(), name="fastapi-server")

    # Wait for either a signal or one of the tasks to die.
    stop_task = loop.create_task(stop.wait(), name="stop-signal")
    done, pending = await asyncio.wait(
        {bot_task, server_task, stop_task},
        return_when=asyncio.FIRST_COMPLETED,
    )

    log.info("entering shutdown")
    server.should_exit = True

    try:
        await manager.shutdown()
    except Exception:
        log.exception("manager shutdown failed")

    if not client.is_closed():
        try:
            await client.close()
        except Exception:
            log.exception("client.close failed")

    for task in (bot_task, server_task):
        if not task.done():
            task.cancel()
    await asyncio.gather(bot_task, server_task, return_exceptions=True)

    await stt.aclose()
    await bot.aclose()

    # Surface the first exception, if any.
    for task in done:
        if task is stop_task:
            continue
        exc = task.exception()
        if exc is not None:
            log.error("task %s exited with %s", task.get_name(), exc)
            return 1
    return 0


def main() -> None:
    try:
        rc = asyncio.run(amain())
    except KeyboardInterrupt:
        rc = 0
    sys.exit(rc)


if __name__ == "__main__":
    main()
