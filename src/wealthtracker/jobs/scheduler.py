"""APScheduler wiring: daily metal-rate refresh at 10:00 Asia/Kolkata."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.services import metal_rates as metal_rates_service

logger = logging.getLogger(__name__)
TIMEZONE = "Asia/Kolkata"


async def run_metal_rate_refresh() -> None:
    """Fetch live gold/silver rates and revalue metal holdings. Never raises."""
    try:
        async with session_factory()() as session:
            rate = await metal_rates_service.refresh_metal_rates(session)
        logger.info("Metal rates refreshed (id=%s, source=%s)", rate.id, rate.source)
    except Exception:  # noqa: BLE001
        logger.exception("Daily metal-rate refresh failed; keeping the last known rates")


def create_scheduler(settings: Settings | None = None) -> AsyncIOScheduler:
    settings = settings or Settings()
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)
    scheduler.add_job(
        run_metal_rate_refresh,
        CronTrigger(hour=settings.metal_rate_refresh_hour, minute=0, timezone=TIMEZONE),
        id="daily_metal_rate_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler
