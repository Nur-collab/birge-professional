"""Standalone background worker entrypoint for Birge maintenance loops.

Allows running reminder delivery, stale-trip cleanup, and opt-in retention
outside the API web process (set WEB_BACKGROUND_LOOPS_ENABLED=false on web
processes once this dedicated worker is active).
"""
from __future__ import annotations

import asyncio
import logging
import signal

from logging_config import configure_logging
from realtime import start_realtime, stop_realtime
from sentry_config import init_sentry
from trip_maintenance import (
    reminder_loop,
    retention_enabled,
    retention_loop,
    run_cleanup_if_leader,
    stale_cleanup_loop,
)

configure_logging()
logger = logging.getLogger("birge.worker")
init_sentry()


async def run_worker(stop_event: asyncio.Event | None = None) -> None:
    """Start publish-only Redis realtime client + maintenance loops until stopped."""
    await start_realtime(subscribe=False)
    tasks: list[asyncio.Task[object]] = []
    try:
        try:
            startup_stats = await asyncio.to_thread(run_cleanup_if_leader)
            if startup_stats:
                logger.info("[Worker] Startup cleanup completed: %s", startup_stats)
        except Exception:
            logger.exception("[Worker] Startup cleanup failed")

        tasks = [
            asyncio.create_task(stale_cleanup_loop(), name="birge-worker-stale-cleanup"),
            asyncio.create_task(reminder_loop(), name="birge-worker-reminders"),
        ]
        if retention_enabled():
            tasks.append(
                asyncio.create_task(retention_loop(), name="birge-worker-retention")
            )
        else:
            logger.info("[Worker] Retention disabled; set RETENTION_ENABLED=true to enable")

        if stop_event is not None:
            await stop_event.wait()
        else:
            await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await stop_realtime()


def main() -> int:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop_event = asyncio.Event()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except (NotImplementedError, RuntimeError):
                pass
    try:
        loop.run_until_complete(run_worker(stop_event=stop_event))
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        loop.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
