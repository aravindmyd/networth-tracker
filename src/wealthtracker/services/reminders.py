"""Daily reminders: detection, dedupe, in-app notifications, retries and email digest.

Reminders are persisted as ``activity_events`` (action ``reminder.<kind>``, source
``system``). The existing schema is enough: ``after_json`` carries the structured reminder
metadata, a stable ``dedupe_key`` (kind + entity + period/window), and delivery metadata
(``email_status``, ``email_attempts``, optional safe ``email_error`` code). Failed email
deliveries are retried on later runs without creating duplicate in-app notifications.

Each household is processed under a ``SELECT ... FOR UPDATE`` row lock on ``Household``
(PostgreSQL) held across reminder detection, event/status writes, optional email delivery
and the final commit. SQLite ignores row locks, so concurrent workers there rely on SQLite's
single-writer serialization and should run one scheduler process.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings
from wealthtracker.domain.dates import today_in
from wealthtracker.domain.deposits import DEPOSIT_CATEGORIES, deposit_effective_values
from wealthtracker.domain.formatting import format_date, format_inr
from wealthtracker.domain.money import paise
from wealthtracker.domain.reminders import (
    MATURITY_REMINDER_DAYS,
    PREMIUM_REMINDER_DAYS,
    credit_card_bill_reminder_window,
    emi_reminder_window,
    matching_window,
    month_period,
)
from wealthtracker.domain.upcoming import MAX_UPCOMING_DAYS
from wealthtracker.domain.valuations import (
    DEFAULT_STALE_VALUATION_DAYS,
    LEDGER_ONLY_CATEGORIES,
    LIVE_PRICED_CATEGORIES,
)
from wealthtracker.models import ActivityEvent, Asset, Household, NotificationDismissal, User
from wealthtracker.schemas import (
    NotificationDismissAllOut,
    NotificationDismissOut,
    NotificationOut,
    ReminderKind,
    UpcomingItemOut,
    UpcomingKind,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import upcoming as upcoming_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.email import EmailResult, send_email

logger = logging.getLogger(__name__)

EmailSender = Callable[..., Awaitable[EmailResult]]
REMINDER_ACTION_PREFIX = "reminder."
MAX_NOTIFICATION_KEY_LENGTH = 200


def notification_item_key(
    kind: ReminderKind | str,
    source_type: str,
    source_id: int | None,
    due_date: date | str | None,
    *,
    period: str | None = None,
) -> str:
    """Stable key for dismissing a notification: kind:entity_type:entity_id:due_date.

    Because the due date (or month period for valuation reminders) is part of the key,
    changing a due date or advancing to the next period automatically re-surfaces the item.
    """
    kind_val = kind.value if isinstance(kind, ReminderKind) else str(kind)
    entity_type = (source_type or "").strip() or "item"
    entity_id = source_id if source_id is not None else 0
    if isinstance(due_date, date):
        date_part = due_date.isoformat()
    elif isinstance(due_date, str) and due_date.strip():
        date_part = due_date.strip()[:10]
    elif isinstance(period, str) and period.strip():
        date_part = period.strip()
    else:
        date_part = "none"
    return f"{kind_val}:{entity_type}:{entity_id}:{date_part}"


def validate_notification_key(key: str) -> str:
    """Validate and normalize a client-supplied notification dismissal key."""
    cleaned = key.strip()
    if not cleaned:
        raise ValueError("Notification key cannot be empty")
    if len(cleaned) > MAX_NOTIFICATION_KEY_LENGTH:
        raise ValueError("Notification key is too long")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("Notification key contains invalid characters")
    return cleaned


async def _load_user_dismissals(
    session: AsyncSession, user_id: int | None
) -> dict[str, datetime]:
    if user_id is None:
        return {}
    rows = (
        await session.execute(
            select(NotificationDismissal.item_key, NotificationDismissal.dismissed_at).where(
                NotificationDismissal.user_id == user_id
            )
        )
    ).all()
    return {item_key: dismissed_at for item_key, dismissed_at in rows}


@dataclass(frozen=True)
class ReminderCandidate:
    kind: ReminderKind
    title: str
    summary: str
    period: str
    source_type: str
    source_id: int
    due_date: date | None = None
    window_days: int | None = None
    days_until: int | None = None
    amount_paise: int | None = None
    loan_id: int | None = None
    policy_id: int | None = None
    asset_id: int | None = None
    credit_card_id: int | None = None

    @property
    def dedupe_key(self) -> str:
        key = f"{self.kind.value}:{self.source_type}:{self.source_id}:{self.period}"
        if self.window_days is not None:
            key += f":{self.window_days}d"
        return key

    def after_json(self) -> dict[str, Any]:
        return {
            "dedupe_key": self.dedupe_key,
            "period": self.period,
            "kind": self.kind.value,
            "title": self.title,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "window_days": self.window_days,
            "days_until": self.days_until,
            "amount_paise": self.amount_paise,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "loan_id": self.loan_id,
            "policy_id": self.policy_id,
            "asset_id": self.asset_id,
            "credit_card_id": self.credit_card_id,
        }


@dataclass
class ReminderRunSummary:
    households: int = 0
    reminders_created: int = 0
    emails_sent: int = 0
    emails_skipped: int = 0
    emails_failed: int = 0
    errors: int = 0


@dataclass
class _HouseholdSnapshot:
    upcoming_items: list[UpcomingItemOut] | None
    assets: list[Asset] | None


def _due_phrase(days_until: int) -> str:
    if days_until < 0:
        days = abs(days_until)
        return f"overdue by {days} {'day' if days == 1 else 'days'}"
    if days_until == 0:
        return "due today"
    if days_until == 1:
        return "due tomorrow"
    return f"due in {days_until} days"


def _candidate_from_upcoming(item: UpcomingItemOut) -> ReminderCandidate | None:
    if item.kind == UpcomingKind.emi:
        window = emi_reminder_window(item.days_until)
    elif item.kind == UpcomingKind.insurance_premium:
        window = matching_window(item.days_until, PREMIUM_REMINDER_DAYS)
    elif item.kind in (UpcomingKind.loan_maturity, UpcomingKind.gold_loan_maturity):
        window = matching_window(item.days_until, MATURITY_REMINDER_DAYS)
    elif item.kind == UpcomingKind.credit_card_bill:
        window = credit_card_bill_reminder_window(item.days_until)
    else:
        return None
    if window is None:
        return None

    summary = f"{item.title} {_due_phrase(item.days_until)} ({format_date(item.due_date)})"
    if item.amount_paise is not None:
        summary += f": {format_inr(paise(item.amount_paise))}"
    return ReminderCandidate(
        kind=ReminderKind(item.kind.value),
        title=item.title,
        summary=summary,
        period=item.due_date.isoformat(),
        source_type=item.source_type,
        source_id=item.source_id,
        due_date=item.due_date,
        window_days=window,
        days_until=item.days_until,
        amount_paise=item.amount_paise,
        loan_id=item.loan_id,
        policy_id=item.policy_id,
        credit_card_id=item.credit_card_id,
    )


def _is_term_driven_deposit(asset: Asset) -> bool:
    """Whether an FD/RD asset has valid deposit terms and is valued automatically on read."""
    return (
        asset.category in DEPOSIT_CATEGORIES
        and deposit_effective_values(asset.details or {}, asset.category) is not None
    )


def _candidate_for_asset(
    asset: Asset, today: date, stale_days: int
) -> ReminderCandidate | None:
    if asset.status != "active" or asset.category in LEDGER_ONLY_CATEGORIES:
        return None
    if _is_term_driven_deposit(asset):
        # Term-driven FD/RD accrue/value on read as of today (valuation_on stays None) and
        # manual valuations are rejected; neither a manual valuation reminder nor a stale
        # warning can be resolved by the user. Legacy/manual FD/RD still get reminders.
        return None
    if asset.category == "jewellery":
        # Live-priced from global metal rates; never nudge for a manual valuation or label
        # it stale when the only fix is refreshing the shared rate in Settings.
        return None
    age_days, stale = assets_service.asset_staleness(
        asset, today=today, stale_days=stale_days
    )
    period = month_period(today)
    if stale and age_days is not None:
        last_valued = format_date(asset.valuation_on) if asset.valuation_on else "unknown"
        return ReminderCandidate(
            kind=ReminderKind.stale_valuation,
            title=f"Valuation stale: {asset.name}",
            summary=(
                f"{asset.name} valuation is stale ({age_days} "
                f"{'day' if age_days == 1 else 'days'} old; last valued {last_valued})"
            ),
            period=period,
            source_type="asset",
            source_id=asset.id,
            asset_id=asset.id,
        )

    if asset.category in LIVE_PRICED_CATEGORIES and asset.valuation_on is None:
        # Live-priced holdings with no rate are shown as unavailable in the asset UI; a
        # "no valuation recorded" reminder would mislabel them as manually valued assets.
        return None
    month_start = today.replace(day=1)
    if asset.valuation_on is not None and asset.valuation_on >= month_start:
        return None
    if asset.valuation_on is None:
        summary = f"Monthly valuation for {asset.name} (no valuation recorded yet)"
    else:
        summary = (
            f"Monthly valuation for {asset.name} "
            f"(last valued {format_date(asset.valuation_on)})"
        )
    return ReminderCandidate(
        kind=ReminderKind.valuation,
        title=f"Valuation due: {asset.name}",
        summary=summary,
        period=period,
        source_type="asset",
        source_id=asset.id,
        asset_id=asset.id,
    )


async def _load_household_snapshot(
    session: AsyncSession,
    household_id: int,
    today: date,
) -> _HouseholdSnapshot:
    """Load upcoming obligations and active assets under savepoints.

    A failed subsystem query rolls back only its savepoint so PostgreSQL sessions stay usable
    for the remaining subsystem and the rest of the job.
    """
    upcoming_items: list[UpcomingItemOut] | None
    try:
        async with session.begin_nested():
            upcoming_items = await upcoming_service.list_upcoming(
                session, household_id, days=MAX_UPCOMING_DAYS, today=today
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Reminder scan could not load upcoming items for household %s (%s)",
            household_id,
            type(exc).__name__,
        )
        upcoming_items = None

    assets: list[Asset] | None
    try:
        async with session.begin_nested():
            assets = list(
                (
                    await session.execute(
                        select(Asset)
                        .where(
                            Asset.household_id == household_id,
                            Asset.status == "active",
                        )
                        .order_by(Asset.id)
                    )
                )
                .scalars()
                .all()
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Reminder scan could not load assets for household %s (%s)",
            household_id,
            type(exc).__name__,
        )
        assets = None
    return _HouseholdSnapshot(upcoming_items=upcoming_items, assets=assets)


async def collect_household_reminders(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
    today: date,
) -> list[ReminderCandidate]:
    """Identify reminder candidates for one household as of ``today``.

    Entity-level failures are logged and skipped so one malformed row cannot block the rest.
    """
    snapshot = await _load_household_snapshot(session, household_id, today)
    candidates: list[ReminderCandidate] = []

    for item in snapshot.upcoming_items or []:
        try:
            candidate = _candidate_from_upcoming(item)
            if candidate is not None:
                candidates.append(candidate)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Skipping malformed upcoming reminder for household %s (%s)",
                household_id,
                type(exc).__name__,
            )

    for asset in snapshot.assets or []:
        try:
            candidate = _candidate_for_asset(asset, today, settings.stale_valuation_days)
            if candidate is not None:
                candidates.append(candidate)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Skipping reminder for asset %s in household %s (%s)",
                asset.id,
                household_id,
                type(exc).__name__,
            )
    return candidates


async def _load_reminder_events(
    session: AsyncSession, household_id: int
) -> list[ActivityEvent]:
    return list(
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action.like(f"{REMINDER_ACTION_PREFIX}%"),
                )
                .order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())
            )
        )
        .scalars()
        .all()
    )


def _event_after(event: ActivityEvent) -> dict[str, Any]:
    return event.after_json if isinstance(event.after_json, dict) else {}


def _dedupe_keys(events: list[ActivityEvent]) -> set[str]:
    keys: set[str] = set()
    for event in events:
        key = _event_after(event).get("dedupe_key")
        if isinstance(key, str) and key:
            keys.add(key)
    return keys


def _event_kind(event: ActivityEvent) -> ReminderKind | None:
    after = _event_after(event)
    raw_kind = after.get("kind") or event.action.removeprefix(REMINDER_ACTION_PREFIX)
    try:
        return ReminderKind(str(raw_kind))
    except ValueError:
        return None


def _household_lock_statement(household_id: int):
    """Per-household row lock used to serialize reminder runs across workers (PostgreSQL)."""
    return select(Household).where(Household.id == household_id).with_for_update()


async def _household_recipients(session: AsyncSession, household_id: int) -> list[str]:
    rows = (
        (
            await session.execute(
                select(User.email)
                .where(User.household_id == household_id, User.active.is_(True))
                .order_by(User.id)
            )
        )
        .scalars()
        .all()
    )
    recipients: list[str] = []
    for email in rows:
        cleaned = (email or "").strip()
        if cleaned:
            recipients.append(cleaned)
    return recipients


def _digest_email(
    household_name: str, as_of: date, summaries: list[str]
) -> tuple[str, str]:
    subject = f"Wealth Tracker reminders for {as_of.isoformat()}"
    lines = [
        "Hello,",
        "",
        f"Reminders for {household_name} on {as_of.isoformat()}:",
        "",
    ]
    for summary in summaries:
        lines.append(f"- {summary}")
    lines.extend(["", "Open Wealth Tracker to review these reminders."])
    return subject, "\n".join(lines)


def _apply_delivery(
    event: ActivityEvent,
    *,
    status: str,
    detail: str | None,
    as_of: date,
    attempted: bool,
) -> None:
    after = dict(_event_after(event))
    attempts = after.get("email_attempts")
    attempts_count = attempts if isinstance(attempts, int) and not isinstance(attempts, bool) else 0
    if attempted:
        attempts_count += 1
        after["email_attempted_on"] = as_of.isoformat()
    after["email_status"] = status
    after["email_attempts"] = attempts_count
    if status == "failed" and detail:
        after["email_error"] = detail
    else:
        after.pop("email_error", None)
    event.after_json = after


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _parse_period_start(value: object) -> date | None:
    if not isinstance(value, str) or len(value) < 7:
        return None
    try:
        return date.fromisoformat(f"{value[:7]}-01")
    except ValueError:
        return None


def _optional_int(value: object, fallback: int | None = None) -> int | None:
    if isinstance(value, bool):
        return fallback
    if isinstance(value, int):
        return value
    return fallback


def _event_is_unresolved(
    event: ActivityEvent,
    kind: ReminderKind,
    as_of: date,
    stale_days: int,
    upcoming_keys: set[tuple[str, int, date]] | None,
    assets_by_id: dict[int, Asset] | None,
) -> bool:
    """Check whether a persisted reminder still corresponds to an active obligation."""
    after = _event_after(event)
    source_id = _optional_int(after.get("source_id"), event.entity_id)
    if kind in {
        ReminderKind.emi,
        ReminderKind.insurance_premium,
        ReminderKind.loan_maturity,
        ReminderKind.gold_loan_maturity,
        ReminderKind.credit_card_bill,
    }:
        if upcoming_keys is None:
            return True
        due_date = _parse_date(after.get("due_date"))
        if source_id is None or due_date is None:
            return False
        return (kind.value, source_id, due_date) in upcoming_keys

    if kind in {ReminderKind.valuation, ReminderKind.stale_valuation}:
        if assets_by_id is None:
            return True
        asset_id = _optional_int(after.get("asset_id"), source_id)
        if asset_id is None:
            return False
        asset = assets_by_id.get(asset_id)
        if asset is None or asset.category in LEDGER_ONLY_CATEGORIES:
            return False
        if _is_term_driven_deposit(asset):
            return False
        if kind == ReminderKind.stale_valuation:
            _age, stale = assets_service.asset_staleness(
                asset, today=as_of, stale_days=stale_days
            )
            return stale
        period_start = _parse_period_start(after.get("period")) or as_of.replace(day=1)
        return not (
            asset.valuation_on is not None and asset.valuation_on >= period_start
        )
    return False


def _resolution_context(
    snapshot: _HouseholdSnapshot,
) -> tuple[set[tuple[str, int, date]] | None, dict[int, Asset] | None]:
    upcoming_keys: set[tuple[str, int, date]] | None = None
    if snapshot.upcoming_items is not None:
        upcoming_keys = {
            (item.kind.value, item.source_id, item.due_date)
            for item in snapshot.upcoming_items
        }
    assets_by_id: dict[int, Asset] | None = None
    if snapshot.assets is not None:
        assets_by_id = {asset.id: asset for asset in snapshot.assets}
    return upcoming_keys, assets_by_id


async def run_daily_reminders(
    session: AsyncSession,
    settings: Settings,
    *,
    today: date | None = None,
    email_sender: EmailSender | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ReminderRunSummary:
    """Create reminders once per period, retry failed email and send digests.

    Each household is locked with ``SELECT ... FOR UPDATE`` through detection, dedupe,
    notification/status writes, optional email delivery and commit. Household failures are
    isolated (rollback + continue). Pass ``today`` in tests to freeze the evaluated date.
    """
    summary = ReminderRunSummary()
    household_ids = list(
        (await session.execute(select(Household.id).order_by(Household.id))).scalars().all()
    )
    # End the id-list transaction so each household's row lock starts a fresh transaction
    # (and READ COMMITTED workers observe events committed by the previous lock holder).
    await session.commit()
    sender = email_sender or send_email

    for household_id in household_ids:
        summary.households += 1
        try:
            household = await session.scalar(_household_lock_statement(household_id))
            if household is None:
                await session.commit()
                continue
            household_name = household.name
            household_timezone = household.timezone
            as_of = today or today_in(household_timezone)

            candidates = await collect_household_reminders(
                session, household_id, settings, as_of
            )
            existing_events = await _load_reminder_events(session, household_id)
            existing_keys = _dedupe_keys(existing_events)
            new_candidates: list[ReminderCandidate] = []
            seen: set[str] = set()
            for candidate in candidates:
                key = candidate.dedupe_key
                if key in existing_keys or key in seen:
                    continue
                seen.add(key)
                new_candidates.append(candidate)
            new_candidates.sort(
                key=lambda item: (
                    item.due_date or date.max,
                    item.kind.value,
                    item.source_type,
                    item.source_id,
                )
            )

            failed_events = [
                event
                for event in existing_events
                if _event_after(event).get("email_status") == "failed"
            ]
            retry_events: list[ActivityEvent] = []
            resolved_failed: list[ActivityEvent] = []
            if failed_events:
                snapshot = await _load_household_snapshot(session, household_id, as_of)
                upcoming_keys, assets_by_id = _resolution_context(snapshot)
                for event in failed_events:
                    kind = _event_kind(event)
                    if kind is None or not _event_is_unresolved(
                        event,
                        kind,
                        as_of,
                        settings.stale_valuation_days,
                        upcoming_keys,
                        assets_by_id,
                    ):
                        _apply_delivery(
                            event,
                            status="resolved",
                            detail=None,
                            as_of=as_of,
                            attempted=False,
                        )
                        resolved_failed.append(event)
                    else:
                        retry_events.append(event)

            deliverable_retries = retry_events if settings.email_configured else []
            if not new_candidates and not deliverable_retries:
                await session.commit()
                continue

            new_events: list[ActivityEvent] = []
            for candidate in new_candidates:
                event = await record_activity(
                    session,
                    household_id=household_id,
                    action=f"{REMINDER_ACTION_PREFIX}{candidate.kind.value}",
                    summary=candidate.summary,
                    entity_type=candidate.source_type,
                    entity_id=candidate.source_id,
                    actor="scheduler",
                    source="system",
                    after={
                        **candidate.after_json(),
                        "email_status": "pending",
                        "email_attempts": 0,
                    },
                )
                new_events.append(event)
            summary.reminders_created += len(new_events)

            email_status: str
            if not settings.email_configured:
                for event in new_events:
                    _apply_delivery(
                        event,
                        status="skipped",
                        detail="not_configured",
                        as_of=as_of,
                        attempted=False,
                    )
                summary.emails_skipped += 1
                email_status = "skipped"
                logger.info(
                    "Reminders recorded for household %s (%d new, 0 retried); "
                    "email skipped: not configured",
                    household_id,
                    len(new_events),
                )
            elif not new_events and not deliverable_retries:
                email_status = "skipped"
            else:
                delivery_events = new_events + deliverable_retries
                recipients = await _household_recipients(session, household_id)
                subject, text = _digest_email(
                    household_name, as_of, [event.summary for event in delivery_events]
                )
                try:
                    if transport is not None:
                        result = await sender(
                            settings,
                            to=recipients,
                            subject=subject,
                            text=text,
                            transport=transport,
                        )
                    else:
                        result = await sender(
                            settings, to=recipients, subject=subject, text=text
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Reminder email failed for household %s (%s)",
                        household_id,
                        type(exc).__name__,
                    )
                    result = EmailResult("failed", type(exc).__name__)
                if result.status == "sent":
                    summary.emails_sent += 1
                elif result.status == "skipped":
                    summary.emails_skipped += 1
                else:
                    summary.emails_failed += 1
                email_status = result.status
                for event in delivery_events:
                    _apply_delivery(
                        event,
                        status=result.status,
                        detail=result.detail,
                        as_of=as_of,
                        attempted=result.status != "skipped",
                    )
                logger.info(
                    "Reminders recorded for household %s (%d new, %d retried); email %s",
                    household_id,
                    len(new_events),
                    len(deliverable_retries),
                    email_status,
                )

            await record_activity(
                session,
                household_id=household_id,
                action="reminders.run",
                summary=(
                    f"{len(new_events)} reminder(s) recorded; "
                    f"{len(deliverable_retries)} retried; email {email_status}"
                ),
                entity_type=None,
                entity_id=None,
                actor="scheduler",
                source="system",
                after={
                    "as_of": as_of.isoformat(),
                    "reminders": len(new_events),
                    "retried": len(deliverable_retries),
                    "email_status": email_status,
                },
            )
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            summary.errors += 1
            logger.warning(
                "Reminder processing failed for household %s (%s)",
                household_id,
                type(exc).__name__,
            )
    return summary


async def list_notifications(
    session: AsyncSession,
    household_id: int,
    *,
    limit: int = 50,
    today: date | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
    user_id: int | None = None,
    include_dismissed: bool = False,
) -> list[NotificationOut]:
    """Return unresolved persisted reminder notifications for a household, newest first.

    When ``user_id`` is provided, dismissed items are filtered out unless
    ``include_dismissed`` is True (used by the Notifications history page).
    """
    bounded = min(max(limit, 1), 200)
    timezone_name = await session.scalar(
        select(Household.timezone).where(Household.id == household_id)
    )
    as_of = today or today_in(timezone_name)
    events = await _load_reminder_events(session, household_id)
    snapshot = await _load_household_snapshot(session, household_id, as_of)
    upcoming_keys, assets_by_id = _resolution_context(snapshot)
    dismissals = await _load_user_dismissals(session, user_id)

    notifications: list[NotificationOut] = []
    for event in events:
        if len(notifications) >= bounded:
            break
        kind = _event_kind(event)
        if kind is None:
            continue
        if not _event_is_unresolved(
            event, kind, as_of, stale_days, upcoming_keys, assets_by_id
        ):
            continue
        after = _event_after(event)
        due_date = _parse_date(after.get("due_date"))
        days_until = (due_date - as_of).days if due_date is not None else None
        overdue = bool(due_date is not None and due_date < as_of)
        amount_raw = after.get("amount_paise")
        amount_paise = (
            amount_raw
            if isinstance(amount_raw, int) and not isinstance(amount_raw, bool)
            else None
        )
        source_type = str(after.get("source_type") or event.entity_type or "")
        source_id = _optional_int(after.get("source_id"), event.entity_id)
        period_raw = after.get("period")
        period = str(period_raw) if isinstance(period_raw, str) else None
        item_key = notification_item_key(
            kind, source_type, source_id, due_date, period=period
        )
        dismissed_at = dismissals.get(item_key)
        is_dismissed = dismissed_at is not None
        if is_dismissed and not include_dismissed:
            continue
        notifications.append(
            NotificationOut(
                id=event.id,
                occurred_at=event.occurred_at,
                kind=kind,
                item_key=item_key,
                title=str(after.get("title") or event.summary),
                summary=event.summary,
                due_date=due_date,
                days_until=days_until,
                overdue=overdue,
                amount_paise=amount_paise,
                source_type=source_type,
                source_id=source_id,
                loan_id=_optional_int(after.get("loan_id")),
                policy_id=_optional_int(after.get("policy_id")),
                asset_id=_optional_int(after.get("asset_id")),
                credit_card_id=_optional_int(after.get("credit_card_id")),
                period=period,
                dismissed=is_dismissed,
                dismissed_at=dismissed_at,
            )
        )
    return notifications


async def dismiss_notification(
    session: AsyncSession,
    user_id: int,
    key: str,
) -> NotificationDismissOut:
    """Persist a per-user dismissal for ``key`` (idempotent)."""
    item_key = validate_notification_key(key)
    existing = await session.scalar(
        select(NotificationDismissal).where(
            NotificationDismissal.user_id == user_id,
            NotificationDismissal.item_key == item_key,
        )
    )
    if existing is not None:
        return NotificationDismissOut(
            item_key=item_key,
            dismissed=True,
            dismissed_at=existing.dismissed_at,
        )
    row = NotificationDismissal(
        user_id=user_id,
        item_key=item_key,
        dismissed_at=datetime.now(UTC),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return NotificationDismissOut(
        item_key=item_key,
        dismissed=True,
        dismissed_at=row.dismissed_at,
    )


async def restore_notification(
    session: AsyncSession,
    user_id: int,
    key: str,
) -> NotificationDismissOut:
    """Remove a per-user dismissal for ``key`` (idempotent)."""
    item_key = validate_notification_key(key)
    await session.execute(
        delete(NotificationDismissal).where(
            NotificationDismissal.user_id == user_id,
            NotificationDismissal.item_key == item_key,
        )
    )
    await session.commit()
    return NotificationDismissOut(
        item_key=item_key,
        dismissed=False,
        dismissed_at=None,
    )


async def dismiss_all_notifications(
    session: AsyncSession,
    household_id: int,
    user_id: int,
    *,
    item_keys: list[str] | None = None,
    today: date | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
) -> NotificationDismissAllOut:
    """Dismiss either the supplied keys or all active unresolved notifications for the user."""
    target_keys: list[str] = []
    seen: set[str] = set()
    if item_keys is not None:
        for raw in item_keys:
            cleaned = validate_notification_key(raw)
            if cleaned not in seen:
                seen.add(cleaned)
                target_keys.append(cleaned)
    else:
        active = await list_notifications(
            session,
            household_id,
            limit=200,
            today=today,
            stale_days=stale_days,
            user_id=user_id,
            include_dismissed=False,
        )
        for item in active:
            if item.item_key not in seen:
                seen.add(item.item_key)
                target_keys.append(item.item_key)

    existing_dismissals = await _load_user_dismissals(session, user_id)
    now = datetime.now(UTC)
    created = 0
    for item_key in target_keys:
        if item_key in existing_dismissals:
            continue
        session.add(
            NotificationDismissal(
                user_id=user_id,
                item_key=item_key,
                dismissed_at=now,
            )
        )
        created += 1
    if created > 0:
        await session.commit()
    return NotificationDismissAllOut(
        dismissed_count=created,
        item_keys=target_keys,
    )
