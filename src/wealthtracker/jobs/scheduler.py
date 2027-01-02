"""APScheduler wiring: metal-rate refresh, reminders, monthly investments and month-end snapshot."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from wealthtracker.config import Settings, parse_ist_time
from wealthtracker.db import session_factory
from wealthtracker.observability import send_alert
from wealthtracker.services import history as history_service
from wealthtracker.services import imap_poller as imap_poller_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import metal_rates as metal_rates_service
from wealthtracker.services import reminders as reminders_service
from wealthtracker.services import remote_backup as remote_backup_service

logger = logging.getLogger(__name__)
TIMEZONE = "Asia/Kolkata"


async def _notify_job_failure(
    job: str, exc: BaseException, settings: Settings | None
) -> None:
    """Best-effort alert for a failed scheduled job; never raises or logs secrets."""
    try:
        resolved = settings or Settings()
        await send_alert(
            resolved,
            source="scheduler",
            event="job_failed",
            summary=f"Scheduled job {job} failed",
            details={"job": job, "error_type": type(exc).__name__},
        )
    except Exception as alert_exc:  # noqa: BLE001 - alerting must never break the scheduler
        logger.warning(
            "Scheduler alert delivery failed (%s)", type(alert_exc).__name__
        )


async def run_metal_rate_refresh(settings: Settings | None = None) -> None:
    """Fetch live gold/silver rates and revalue metal holdings. Never raises."""
    resolved = settings or Settings()
    try:
        async with session_factory()() as session:
            rate = await metal_rates_service.refresh_metal_rates(session, settings=resolved)
        metal_rates_service.write_auto_refresh_status(resolved, status="ok", error=None)
        logger.info("Metal rates refreshed (id=%s, source=%s)", rate.id, rate.source)
    except Exception as exc:  # noqa: BLE001
        error_type = type(exc).__name__
        metal_rates_service.write_auto_refresh_status(
            resolved, status="error", error=error_type
        )
        logger.error(
            "Daily metal-rate refresh failed (%s); keeping the last known rates",
            error_type,
            extra={"error_type": error_type},
        )
        await _notify_job_failure("daily_metal_rate_refresh", exc, resolved)


async def run_month_end_snapshot(settings: Settings | None = None) -> None:
    """Save month-end net-worth snapshots for every household. Never raises."""
    try:
        async with session_factory()() as session:
            month = history_service.current_month_ist()
            written = await history_service.generate_auto_snapshots(session, month=month)
        logger.info("Month-end snapshots saved for %s households (%s)", written, month)
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Month-end snapshot job failed (%s); snapshots can still be recorded manually",
            type(exc).__name__,
            extra={"error_type": type(exc).__name__},
        )
        await _notify_job_failure("month_end_snapshot", exc, settings)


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
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Daily reminder job failed (%s); in-app upcoming obligations remain available",
            type(exc).__name__,
            extra={"error_type": type(exc).__name__},
        )
        await _notify_job_failure("send_reminders", exc, settings)


async def run_monthly_investments(settings: Settings | None = None) -> None:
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
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Monthly investment job failed (%s); contributions can still be recorded manually",
            type(exc).__name__,
            extra={"error_type": type(exc).__name__},
        )
        await _notify_job_failure("monthly_investments", exc, settings)


async def run_remote_backup(settings: Settings | None = None) -> None:
    """Run scheduled S3/B2 remote backups for all households. Never raises."""
    resolved = settings or Settings()
    if not (resolved.backup_s3_enabled and resolved.backup_s3_configured):
        return
    try:
        async with session_factory()() as session:
            results = await remote_backup_service.run_scheduled_remote_backups(session, resolved)
        logger.info("Scheduled S3/B2 remote backup finished for %s households", len(results))
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Scheduled S3/B2 remote backup failed (%s)",
            type(exc).__name__,
            extra={"error_type": type(exc).__name__},
        )
        await _notify_job_failure("daily_remote_backup", exc, resolved)


async def run_imap_ingest_poll(settings: Settings | None = None) -> None:
    """Poll read-only IMAP mailbox for bank alerts. Never raises."""
    resolved = settings or Settings()
    if not (resolved.imap_enabled and resolved.imap_configured):
        return
    try:
        async with session_factory()() as session:
            imported = await imap_poller_service.run_scheduled_imap_poll(session, resolved)
        logger.info("Scheduled IMAP ingest poll finished: %s imported", imported)
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Scheduled IMAP ingest poll failed (%s)",
            type(exc).__name__,
            extra={"error_type": type(exc).__name__},
        )
        await _notify_job_failure("imap_ingest_poll", exc, resolved)


def create_scheduler(settings: Settings | None = None) -> AsyncIOScheduler:
    settings = settings or Settings()
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)
    if settings.metal_scheduler_enabled:
        if settings.metal_rates_auto_refresh_enabled:
            hour, minute = parse_ist_time(settings.metal_rates_refresh_time_ist)
            scheduler.add_job(
                run_metal_rate_refresh,
                CronTrigger(hour=hour, minute=minute, timezone=TIMEZONE),
                id="daily_metal_rate_refresh",
                kwargs={"settings": settings},
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        scheduler.add_job(
            run_month_end_snapshot,
            CronTrigger(day="last", hour=23, minute=55, timezone=TIMEZONE),
            id="month_end_snapshot",
            kwargs={"settings": settings},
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
            kwargs={"settings": settings},
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.backup_s3_enabled and settings.backup_s3_configured:
        hour_str, minute_str = settings.backup_s3_schedule_time_ist.split(":")
        scheduler.add_job(
            run_remote_backup,
            CronTrigger(hour=int(hour_str), minute=int(minute_str), timezone=TIMEZONE),
            id="daily_remote_backup",
            kwargs={"settings": settings},
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.imap_enabled and settings.imap_configured:
        scheduler.add_job(
            run_imap_ingest_poll,
            IntervalTrigger(minutes=settings.imap_poll_interval_minutes),
            id="imap_ingest_poll",
            kwargs={"settings": settings},
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    return scheduler
