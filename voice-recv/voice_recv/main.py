"""Single-bot entrypoint: gateway client + slash commands + voice
receive + segmenter + caption render, all in one asyncio loop.

Run:
    .venv-dpy/bin/python -m voice_recv
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from typing import Optional

import discord
from discord.ext import commands

from . import dave_patch
from .commands.captions import build_captions_group, tear_down_session
from .env import Settings, get_settings
from .log_setup import setup as setup_logging
from .manager import VoiceManager
from .mt_client import MtClient
from .pipeline import CaptionsPipeline, OptimisticCaptionsPipeline, build_pipeline
from .render.activation_marker import StopCaptionsView
from .storage.captions import close_store, init_store
from .stt_client import SttClient
from .voice_state import register as register_voice_state


class CaptionsBot(commands.Bot):
    """Subclass that carries the runtime dependencies on instance
    attributes, so the StopCaptionsView's persistent button handler
    can resolve them via interaction.client without needing kwargs.
    """

    settings: Settings
    captions_manager: VoiceManager
    captions_pipeline: CaptionsPipeline
    captions_stt: SttClient
    captions_mt: MtClient

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        intents.members = False
        intents.message_content = False
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        log = logging.getLogger("voice_recv.bot")
        # Persistent view registration — must happen before the gateway
        # delivers any button interaction.
        self.add_view(StopCaptionsView())

        # App command tree.
        self.tree.add_command(build_captions_group(manager=self.captions_manager))
        if self.settings.GUILD_ID:
            guild = discord.Object(id=int(self.settings.GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("synced %d commands to guild=%s", len(synced), guild.id)
        else:
            synced = await self.tree.sync()
            log.info("synced %d global commands (propagation up to ~1h)", len(synced))

        # Voice state listener for empty-VC auto-stop.
        register_voice_state(self, self.captions_manager, tear_down_session)


async def amain() -> int:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    log = logging.getLogger("voice_recv.main")

    log.info(
        "starting captions bot | stt=%s mt=%s redis=%s gap_ms=%d cutoff_s=%.1f",
        settings.STT_URL,
        settings.MT_URL,
        settings.REDIS_URL,
        settings.PACKET_GAP_MS,
        settings.HARD_CUTOFF_S,
    )

    dave_patch.apply(libopus_path=settings.LIBOPUS_PATH)

    init_store(str(settings.REDIS_URL))

    bot = CaptionsBot()
    bot.settings = settings
    stt = SttClient(str(settings.STT_URL))
    mt = MtClient(
        str(settings.MT_URL),
        cache_max_entries=settings.MT_CACHE_MAX_ENTRIES,
    )
    pipeline = build_pipeline(bot=bot, mt=mt)
    manager = VoiceManager(client=bot, settings=settings, stt=stt, pipeline=pipeline)
    bot.captions_manager = manager
    bot.captions_pipeline = pipeline
    bot.captions_stt = stt
    bot.captions_mt = mt

    @bot.event
    async def on_ready() -> None:
        log.info(
            "gateway ready user=%s guilds=%d",
            bot.user.name if bot.user else "?",
            len(bot.guilds),
        )

    healthz_server: Optional["uvicorn.Server"] = None  # type: ignore[name-defined]
    healthz_task: Optional[asyncio.Task[None]] = None
    if settings.HEALTHZ_PORT is not None:
        import uvicorn
        from fastapi import FastAPI

        app = FastAPI()

        @app.get("/healthz")
        async def healthz() -> dict:
            return {
                "ok": True,
                "ready": bot.is_ready(),
                "active_guilds": manager.active_guilds,
            }

        config = uvicorn.Config(
            app,
            host=settings.HEALTHZ_HOST,
            port=settings.HEALTHZ_PORT,
            log_config=None,
            access_log=False,
        )
        healthz_server = uvicorn.Server(config)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()

    def _signal_handler(sig_name: str) -> None:
        log.info("shutdown requested via %s", sig_name)
        stop.set()

    for sig_name, sig_num in (("SIGTERM", signal.SIGTERM), ("SIGINT", signal.SIGINT)):
        try:
            loop.add_signal_handler(sig_num, _signal_handler, sig_name)
        except NotImplementedError:
            pass

    bot_task = loop.create_task(bot.start(settings.BOT_TOKEN), name="discord-gateway")
    tasks: set[asyncio.Task] = {bot_task}
    if healthz_server is not None:
        healthz_task = loop.create_task(healthz_server.serve(), name="fastapi-healthz")
        tasks.add(healthz_task)

    stop_task = loop.create_task(stop.wait(), name="stop-signal")

    done, _pending = await asyncio.wait(
        tasks | {stop_task}, return_when=asyncio.FIRST_COMPLETED
    )

    log.info("entering shutdown")
    if healthz_server is not None:
        healthz_server.should_exit = True
    # Drain optimistic-pipeline in-flight fill-in tasks so we don't
    # leak orphan "_translating…_" cards on Discord when the bot
    # shuts down. No-op for sync pipeline.
    if isinstance(pipeline, OptimisticCaptionsPipeline):
        try:
            await pipeline.shutdown()
        except Exception:
            log.exception("pipeline shutdown failed")
    try:
        await manager.shutdown()
    except Exception:
        log.exception("manager shutdown failed")
    if not bot.is_closed():
        try:
            await bot.close()
        except Exception:
            log.exception("bot.close failed")
    await stt.aclose()
    await mt.aclose()
    await close_store()

    for t in tasks:
        if not t.done():
            t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    for t in done:
        if t is stop_task:
            continue
        exc = t.exception()
        if exc is not None:
            log.error("task %s exited with %s", t.get_name(), exc)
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
