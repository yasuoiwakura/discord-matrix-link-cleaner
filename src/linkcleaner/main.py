"""Process entry point and adapter supervision."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from types import FrameType

from dotenv import find_dotenv, load_dotenv

from . import __version__
from .adapters.discord_adapter import DiscordAdapter
from .adapters.matrix_adapter import MatrixAdapter
from .config import ConfigError, Settings
from .health import HealthServer, HealthState
from .logging_setup import configure_logging

LOGGER = logging.getLogger(__name__)


def main() -> int:
    # Local development convenience. Docker Compose and Kubernetes provide
    # environment variables directly; existing values always win.  usecwd
    # makes the lookup independent of the package location.
    load_dotenv(find_dotenv(usecwd=True))

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logging.basicConfig(
            level=logging.ERROR,
            format="%(levelname)s: %(message)s",
        )
        LOGGER.error("Configuration error: %s", exc)
        return 2

    configure_logging(settings.log_level, settings.secrets())
    LOGGER.info(
        "Starting youtube-cleaner %s (platforms: %s)",
        __version__,
        ", ".join(settings.enabled_platforms),
    )

    try:
        return asyncio.run(_run(settings))
    except KeyboardInterrupt:
        return 0


async def _run(settings: Settings) -> int:
    enabled = {platform: True for platform in settings.enabled_platforms}
    health_state = HealthState(enabled, __version__)

    adapters: list[DiscordAdapter | MatrixAdapter] = []
    if settings.discord is not None:
        adapters.append(DiscordAdapter(settings.discord, health_state))
    if settings.matrix is not None:
        adapters.append(MatrixAdapter(settings.matrix, health_state))

    health_server = HealthServer(
        state=health_state,
        host=settings.health_host,
        port=settings.health_port,
    )
    try:
        bound_port = health_server.start()
    except OSError as exc:
        LOGGER.error(
            "Could not start health server on %s:%s (%s)",
            settings.health_host,
            settings.health_port,
            type(exc).__name__,
        )
        return 1
    LOGGER.info(
        "Health endpoint listening on %s:%s (/healthz, /readyz, /status)",
        settings.health_host,
        bound_port,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    tasks: dict[str, asyncio.Task[None]] = {}
    stop_task: asyncio.Task[bool] | None = None
    exit_code = 1
    try:
        _install_signal_handlers(loop, stop_event)
        for adapter in adapters:
            tasks[adapter.name] = asyncio.create_task(adapter.run(), name=f"adapter-{adapter.name}")
        stop_task = asyncio.create_task(stop_event.wait(), name="shutdown-signal")

        done, _ = await asyncio.wait(
            {*tasks.values(), stop_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        requested_shutdown = stop_task in done
        exit_code = 0
        if requested_shutdown:
            LOGGER.info("Shutdown requested")
        else:
            exit_code = 1
            for name, task in tasks.items():
                if task not in done:
                    continue
                if task.cancelled():
                    LOGGER.error("Adapter %s was cancelled unexpectedly", name)
                else:
                    exc = task.exception()
                    if exc is None:
                        LOGGER.error("Adapter %s exited unexpectedly", name)
                    else:
                        LOGGER.error(
                            "Adapter %s stopped with %s",
                            name,
                            type(exc).__name__,
                        )
    finally:
        health_state.set_shutting_down()
        for task in tasks.values():
            task.cancel()
        if stop_task is not None:
            stop_task.cancel()
        pending: list[asyncio.Task[object]] = list(tasks.values())
        if stop_task is not None:
            pending.append(stop_task)
        await asyncio.gather(*pending, return_exceptions=True)

        for adapter in adapters:
            try:
                await adapter.stop()
            except Exception as exc:  # pragma: no cover - shutdown best effort
                LOGGER.warning(
                    "Error while stopping %s adapter (%s)",
                    adapter.name,
                    type(exc).__name__,
                )
        health_server.stop()
        LOGGER.info("Stopped")

    return exit_code


def _install_signal_handlers(loop: asyncio.AbstractEventLoop, stop_event: asyncio.Event) -> None:
    def request_stop() -> None:
        stop_event.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, request_stop)
        except (NotImplementedError, RuntimeError):
            # Windows and some embedded runtimes do not support
            # loop.add_signal_handler.  signal.signal still runs in the main
            # thread and cannot call the event directly, hence the thread-safe
            # hop back into the loop.
            def handler(_signum: int, _frame: FrameType | None) -> None:
                loop.call_soon_threadsafe(request_stop)

            signal.signal(signum, handler)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
