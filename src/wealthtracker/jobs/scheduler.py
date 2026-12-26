"""APScheduler wiring: metal-rate refresh, reminders, monthly investments and month-end snapshot."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.services import history as history_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import metal_rates as metal_rates_service
from wealthtracker.services import reminders as reminders_service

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


async def run_month_end_snapshot() -> None:
    """Save month-end net-worth snapshots for every household. Never raises."""
    try:
        async with session_factory()() as session:
            month = history_service.current_month_ist()
            written = await history_service.generate_auto_snapshots(session, month=month)
        logger.info("Month-end snapshots saved for %s households (%s)", written, month)
    except Exception:  # noqa: BLE001
        logger.exception("Month-end snapshot job failed; snapshots can still be recorded manually")


async def run_reminders(settings: Settings | None = None) -> None:
    """Record daily in-app reminders and send digests when email is configured. Never raises."""
    try:
        resolved = settings or Settings()
        async with session_factory()() as session:
            summary = await reminders_service.run_daily_reminders(session, resolved)
        logger.info(
            "Daily reminders finished: %s households, %s created, email sent=%s skipped=%s failed=%s",
            summary.households,
            summary.reminders_created,
            summary.emails_sent,
            summary.emails_skipped,
            summary.emails_failed,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Daily reminder job failed; in-app upcoming obligations remain available")


async def run_monthly_investments() -> None:
    """Create due fixed monthly investment contributions. Never raises."""
    try:
        async with session_factory()() as session:
            summary = await investments_service.run_monthly_investments(session)
        logger.info(
            "Monthly investments finished: %s households, %s checked, %s created, %s skipped, %s errors",
            summary.households,
            summary.assets_checked,
            summary.created,
            summary.skipped,
            summary.errors,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "Monthly investment job failed; contributions can still be recorded manually"
        )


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
    scheduler.add_job(
        run_month_end_snapshot,
        CronTrigger(day="last", hour=23, minute=55, timezone=TIMEZONE),
        id="month_end_snapshot",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_reminders,
        CronTrigger(hour=8, minute=0, timezone=TIMEZONE),
        id="send_reminders",
        kwargs={"settings": settings},
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_monthly_investments,
        CronTrigger(hour=9, minute=0, timezone=TIMEZONE),
        id="monthly_investments",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler
