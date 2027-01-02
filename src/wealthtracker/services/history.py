"""History service: activity feed + monthly net-worth snapshots."""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, delete, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.asset_classes import asset_group as classify_asset_group
from wealthtracker.domain.dates import business_today
from wealthtracker.domain.money import round_paise
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    BusinessTransaction,
    Household,
    Loan,
    MonthlySnapshot,
    MonthlySnapshotBucket,
    MonthlySnapshotOwner,
    Owner,
)
from wealthtracker.schemas import SnapshotOut
from wealthtracker.services import assets as assets_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import networth as networth_service
from wealthtracker.services import views as views_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError
from wealthtracker.services.income import validate_month


def encode_activity_cursor(occurred_at: datetime, event_id: int) -> str:
    """Encode an opaque keyset cursor for the activity feed."""
    ts = occurred_at.astimezone(UTC) if occurred_at.tzinfo else occurred_at.replace(tzinfo=UTC)
    payload = json.dumps({"t": ts.isoformat(), "id": event_id}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_activity_cursor(cursor: str) -> tuple[datetime, int]:
    """Decode an opaque activity cursor, raising DomainError when invalid."""
    raw = cursor.strip()
    if not raw:
        raise DomainError("invalid cursor")
    padded = raw + "=" * (-len(raw) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded).decode())
        if not isinstance(data, dict) or "t" not in data or "id" not in data:
            raise ValueError("missing cursor keys")
        event_id = data["id"]
        if not isinstance(event_id, int) or isinstance(event_id, bool) or event_id <= 0:
            raise ValueError("invalid cursor id")
        ts = datetime.fromisoformat(str(data["t"]))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return ts, event_id
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise DomainError("invalid cursor") from exc


def _build_activity_query(
    household_id: int,
    *,
    session: AsyncSession | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    cursor: str | None = None,
):
    if date_from is not None and date_to is not None and date_from > date_to:
        raise DomainError("date_from must be on or before date_to")
    query = select(ActivityEvent).where(
        ActivityEvent.household_id == household_id,
        ~ActivityEvent.action.like("reminder.%"),
        ~ActivityEvent.action.like("reminders.%"),
    )
    if entity_type is not None:
        query = query.where(ActivityEvent.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(ActivityEvent.entity_id == entity_id)
    if actor is not None and actor.strip():
        query = query.where(ActivityEvent.actor == actor.strip())
    if source is not None and source.strip():
        query = query.where(ActivityEvent.source == source.strip())
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.where(
            or_(ActivityEvent.summary.ilike(pattern), ActivityEvent.action.ilike(pattern))
        )
    if date_from is not None:
        start = datetime(date_from.year, date_from.month, date_from.day, tzinfo=UTC)
        query = query.where(ActivityEvent.occurred_at >= start)
    if date_to is not None:
        end_exclusive = datetime(date_to.year, date_to.month, date_to.day, tzinfo=UTC) + timedelta(
            days=1
        )
        query = query.where(ActivityEvent.occurred_at < end_exclusive)
    if cursor is not None and cursor.strip():
        cursor_ts, cursor_id = decode_activity_cursor(cursor)
        if session is not None and session.bind is not None and session.bind.dialect.name == "sqlite":
            # SQLite stores CURRENT_TIMESTAMP as 'YYYY-MM-DD HH:MM:SS' (no fractional seconds
            # or offset), while SQLAlchemy's DateTime bind processor appends '.000000'.
            # Compare against a matching string literal so '<' and '==' work lexicographically.
            fmt = "%Y-%m-%d %H:%M:%S.%f" if cursor_ts.microsecond else "%Y-%m-%d %H:%M:%S"
            sqlite_ts = literal(cursor_ts.astimezone(UTC).strftime(fmt))
            query = query.where(
                or_(
                    ActivityEvent.occurred_at < sqlite_ts,
                    and_(ActivityEvent.occurred_at == sqlite_ts, ActivityEvent.id < cursor_id),
                )
            )
        else:
            query = query.where(
                or_(
                    ActivityEvent.occurred_at < cursor_ts,
                    and_(ActivityEvent.occurred_at == cursor_ts, ActivityEvent.id < cursor_id),
                )
            )
    return query.order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())


async def list_activity(
    session: AsyncSession,
    household_id: int,
    *,
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    cursor: str | None = None,
) -> list[ActivityEvent]:
    bounded = min(max(limit, 1), 200)
    query = _build_activity_query(
        household_id,
        session=session,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        source=source,
        q=q,
        date_from=date_from,
        date_to=date_to,
        cursor=cursor,
    ).limit(bounded)
    return list((await session.execute(query)).scalars().all())


async def list_activity_page(
    session: AsyncSession,
    household_id: int,
    *,
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    cursor: str | None = None,
) -> tuple[list[ActivityEvent], str | None]:
    bounded = min(max(limit, 1), 200)
    query = _build_activity_query(
        household_id,
        session=session,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        source=source,
        q=q,
        date_from=date_from,
        date_to=date_to,
        cursor=cursor,
    ).limit(bounded + 1)
    rows = list((await session.execute(query)).scalars().all())
    next_cursor: str | None = None
    if len(rows) > bounded:
        rows = rows[:bounded]
        last = rows[-1]
        next_cursor = encode_activity_cursor(last.occurred_at, last.id)
    return rows, next_cursor


async def list_snapshots(session: AsyncSession, household_id: int) -> list[MonthlySnapshot]:
    query = (
        select(MonthlySnapshot)
        .where(MonthlySnapshot.household_id == household_id)
        .order_by(MonthlySnapshot.month)
    )
    return list((await session.execute(query)).scalars().all())


async def list_snapshots_for_scope(
    session: AsyncSession,
    household_id: int,
    *,
    owner: str | None = None,
    view_id: int | None = None,
    loan_type: str | None = None,
    asset_group: str | None = None,
) -> list[SnapshotOut]:
    """Return monthly snapshots for the whole household, one owner, or a combined custom view.

    When scoped to an owner or custom view, totals are summed across matching
    ``monthly_snapshot_owners`` rows per snapshot month; months without any matching
    per-owner breakdown rows are omitted.

    When ``loan_type`` or ``asset_group`` is supplied (mutually exclusive), totals are
    summed across matching ``monthly_snapshot_buckets`` rows; ``owner`` and ``view_id``
    compose with bucket filters.
    """
    owner_name = owner.strip() if owner is not None else ""
    loan_type_key = loan_type.strip().lower() if loan_type is not None else ""
    asset_group_key = asset_group.strip().lower() if asset_group is not None else ""
    if owner_name and view_id is not None:
        raise DomainError("use either owner or view_id, not both")
    if loan_type_key and asset_group_key:
        raise DomainError("use either loan_type or asset_group, not both")

    if loan_type_key or asset_group_key:
        kind = "loan_type" if loan_type_key else "asset_group"
        bucket = loan_type_key or asset_group_key
        bucket_query = (
            select(MonthlySnapshot, MonthlySnapshotBucket)
            .join(MonthlySnapshotBucket, MonthlySnapshotBucket.snapshot_id == MonthlySnapshot.id)
            .where(
                MonthlySnapshot.household_id == household_id,
                MonthlySnapshotBucket.household_id == household_id,
                MonthlySnapshotBucket.kind == kind,
                MonthlySnapshotBucket.bucket == bucket,
            )
            .order_by(MonthlySnapshot.month, MonthlySnapshot.id, MonthlySnapshotBucket.id)
        )
        if not owner_name and view_id is None:
            bucket_query = bucket_query.where(MonthlySnapshotBucket.owner.is_(None))
        else:
            if view_id is not None:
                members = await views_service.view_members(session, view_id, household_id)
                lowered_owners = {name.strip().lower() for name in members if name.strip()}
            else:
                lowered_owners = {owner_name.lower()}
            if not lowered_owners:
                return []
            bucket_query = bucket_query.where(
                func.lower(MonthlySnapshotBucket.owner).in_(lowered_owners)
            )

        joined_bucket_rows = (await session.execute(bucket_query)).all()
        grouped_buckets: dict[int, SnapshotOut] = {}
        for snapshot, bucket_row in joined_bucket_rows:
            assets_val = int(bucket_row.assets_paise) if kind == "asset_group" else 0
            invested_val = int(bucket_row.invested_paise) if kind == "asset_group" else 0
            liab_val = int(bucket_row.liabilities_paise) if kind == "loan_type" else 0
            existing = grouped_buckets.get(snapshot.id)
            if existing is None:
                grouped_buckets[snapshot.id] = SnapshotOut(
                    id=snapshot.id,
                    month=snapshot.month,
                    source=snapshot.source,
                    assets_paise=assets_val,
                    liabilities_paise=liab_val,
                    net_worth_paise=assets_val - liab_val,
                    invested_paise=invested_val,
                    note=snapshot.note,
                    locked=snapshot.locked,
                )
            else:
                existing.assets_paise += assets_val
                existing.invested_paise += invested_val
                existing.liabilities_paise += liab_val
                existing.net_worth_paise = existing.assets_paise - existing.liabilities_paise
        return list(grouped_buckets.values())

    if not owner_name and view_id is None:
        rows = await list_snapshots(session, household_id)
        return [SnapshotOut.model_validate(row) for row in rows]

    if view_id is not None:
        members = await views_service.view_members(session, view_id, household_id)
        lowered_owners = {name.strip().lower() for name in members if name.strip()}
    else:
        lowered_owners = {owner_name.lower()}

    if not lowered_owners:
        return []

    query = (
        select(MonthlySnapshot, MonthlySnapshotOwner)
        .join(MonthlySnapshotOwner, MonthlySnapshotOwner.snapshot_id == MonthlySnapshot.id)
        .where(
            MonthlySnapshot.household_id == household_id,
            MonthlySnapshotOwner.household_id == household_id,
            func.lower(MonthlySnapshotOwner.owner).in_(lowered_owners),
        )
        .order_by(MonthlySnapshot.month, MonthlySnapshot.id, MonthlySnapshotOwner.id)
    )
    joined_rows = (await session.execute(query)).all()
    grouped: dict[int, SnapshotOut] = {}
    for snapshot, owner_row in joined_rows:
        existing = grouped.get(snapshot.id)
        if existing is None:
            grouped[snapshot.id] = SnapshotOut(
                id=snapshot.id,
                month=snapshot.month,
                source=snapshot.source,
                assets_paise=int(owner_row.assets_paise),
                liabilities_paise=int(owner_row.liabilities_paise),
                net_worth_paise=int(owner_row.net_worth_paise),
                invested_paise=int(owner_row.invested_paise),
                note=snapshot.note,
                locked=snapshot.locked,
            )
        else:
            existing.assets_paise += int(owner_row.assets_paise)
            existing.liabilities_paise += int(owner_row.liabilities_paise)
            existing.net_worth_paise += int(owner_row.net_worth_paise)
            existing.invested_paise += int(owner_row.invested_paise)
    return list(grouped.values())


async def _canonical_owners(session: AsyncSession, household_id: int) -> list[str]:
    owner_rows = (
        (
            await session.execute(
                select(Owner.name)
                .where(Owner.household_id == household_id)
                .order_by(Owner.id)
            )
        )
        .scalars()
        .all()
    )
    canonical_owners: list[str] = []
    seen_lower: set[str] = set()
    for raw_name in owner_rows:
        name = (raw_name or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        canonical_owners.append(name)
    return canonical_owners


async def _persist_snapshot_owners(
    session: AsyncSession,
    snapshot: MonthlySnapshot,
    household_id: int,
) -> None:
    """Persist per-owner breakdown rows for a snapshot matching live networth(owner=...)."""
    canonical_owners = await _canonical_owners(session, household_id)

    existing_rows = list(
        (
            await session.execute(
                select(MonthlySnapshotOwner).where(
                    MonthlySnapshotOwner.snapshot_id == snapshot.id
                )
            )
        )
        .scalars()
        .all()
    )
    existing_by_owner = {row.owner: row for row in existing_rows}
    for owner_name in canonical_owners:
        owner_nw = await networth_service.compute_net_worth(
            session, household_id, owner=owner_name
        )
        row = existing_by_owner.pop(owner_name, None)
        if row is None:
            session.add(
                MonthlySnapshotOwner(
                    snapshot_id=snapshot.id,
                    household_id=household_id,
                    month=snapshot.month,
                    owner=owner_name,
                    assets_paise=owner_nw["assets_paise"],
                    liabilities_paise=owner_nw["liabilities_paise"],
                    net_worth_paise=owner_nw["net_worth_paise"],
                    invested_paise=owner_nw["invested_paise"],
                )
            )
        else:
            row.month = snapshot.month
            row.assets_paise = owner_nw["assets_paise"]
            row.liabilities_paise = owner_nw["liabilities_paise"]
            row.net_worth_paise = owner_nw["net_worth_paise"]
            row.invested_paise = owner_nw["invested_paise"]
    for stale_row in existing_by_owner.values():
        await session.delete(stale_row)


async def _persist_snapshot_buckets(
    session: AsyncSession,
    snapshot: MonthlySnapshot,
    household_id: int,
) -> None:
    """Persist household and per-owner asset_group and loan_type bucket rows."""
    canonical_owners = await _canonical_owners(session, household_id)
    owner_by_lower = {name.lower(): name for name in canonical_owners}
    today = business_today()

    assets = list(
        (
            await session.execute(
                select(Asset).where(
                    Asset.household_id == household_id,
                    Asset.status == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    business_ids = [asset.id for asset in assets if asset.category == "business"]
    business_txns_by_asset: dict[int, list[BusinessTransaction]] = {}
    if business_ids:
        txns = list(
            (
                await session.execute(
                    select(BusinessTransaction).where(
                        BusinessTransaction.asset_id.in_(business_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        for txn in txns:
            business_txns_by_asset.setdefault(txn.asset_id, []).append(txn)

    household_assets: dict[str, tuple[int, int]] = {}
    owner_assets: dict[tuple[str, str], tuple[int, int]] = {}
    for asset in assets:
        group = classify_asset_group(asset.category, asset.details)
        current_value, invested_value = assets_service.effective_asset_values(
            asset, today=today
        )
        if current_value >= 0 and not (asset.category == "jewellery" and current_value <= 0):
            prev_val, prev_inv = household_assets.get(group, (0, 0))
            household_assets[group] = (prev_val + current_value, prev_inv + invested_value)

        if asset.category == "business":
            txns_for_asset = business_txns_by_asset.get(asset.id, [])
            capital_by_owner: dict[str, tuple[int, int]] = {}
            for txn in txns_for_asset:
                txn_owner = owner_by_lower.get((txn.owner or "").strip().lower())
                if txn_owner is None:
                    continue
                cap, contrib = capital_by_owner.get(txn_owner, (0, 0))
                amount = int(txn.amount_paise)
                if txn.kind == "investment":
                    cap += amount
                    contrib += amount
                elif txn.kind == "profit":
                    cap += int(txn.reinvested_paise or 0)
                elif txn.kind == "capital_withdrawal":
                    cap -= amount
                capital_by_owner[txn_owner] = (cap, contrib)
            for owner_name, (cap, contrib) in capital_by_owner.items():
                if cap > 0:
                    key = (owner_name, group)
                    prev_val, prev_inv = owner_assets.get(key, (0, 0))
                    owner_assets[key] = (prev_val + cap, prev_inv + contrib)
            continue

        if current_value < 0 or (asset.category == "jewellery" and current_value <= 0):
            continue
        allocations = asset.owner_allocations or {}
        for owner_lower, owner_name in owner_by_lower.items():
            share = Decimal(0)
            for raw_key, raw_val in allocations.items():
                if str(raw_key).strip().lower() == owner_lower and raw_val not in (None, ""):
                    share += Decimal(str(raw_val))
            if share <= 0:
                continue
            val = int(round_paise(Decimal(current_value) * share / Decimal(100)))
            inv = int(round_paise(Decimal(invested_value) * share / Decimal(100)))
            key = (owner_name, group)
            prev_val, prev_inv = owner_assets.get(key, (0, 0))
            owner_assets[key] = (prev_val + val, prev_inv + inv)

    loans = list(
        (
            await session.execute(
                select(Loan).where(
                    Loan.household_id == household_id,
                    Loan.status == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    gold_as_of = (
        await loans_service.household_today(session, household_id)
        if any(loan.type == "gold" for loan in loans)
        else None
    )
    household_loans: dict[str, int] = {}
    owner_loans: dict[tuple[str, str], int] = {}
    for loan in loans:
        _, remaining_paise = await loans_service.loan_balances(session, loan, gold_as_of)
        loan_bucket = (loan.type or "other").strip().lower() or "other"
        household_loans[loan_bucket] = household_loans.get(loan_bucket, 0) + remaining_paise
        matched_owner = owner_by_lower.get((loan.owner or "").strip().lower())
        if matched_owner is not None:
            key = (matched_owner, loan_bucket)
            owner_loans[key] = owner_loans.get(key, 0) + remaining_paise

    await session.execute(
        delete(MonthlySnapshotBucket).where(MonthlySnapshotBucket.snapshot_id == snapshot.id)
    )
    for group, (assets_val, invested_val) in sorted(household_assets.items()):
        session.add(
            MonthlySnapshotBucket(
                snapshot_id=snapshot.id,
                household_id=household_id,
                month=snapshot.month,
                owner=None,
                kind="asset_group",
                bucket=group,
                assets_paise=assets_val,
                invested_paise=invested_val,
                liabilities_paise=0,
            )
        )
    for (owner_name, group), (assets_val, invested_val) in sorted(owner_assets.items()):
        session.add(
            MonthlySnapshotBucket(
                snapshot_id=snapshot.id,
                household_id=household_id,
                month=snapshot.month,
                owner=owner_name,
                kind="asset_group",
                bucket=group,
                assets_paise=assets_val,
                invested_paise=invested_val,
                liabilities_paise=0,
            )
        )
    for loan_bucket, liab_val in sorted(household_loans.items()):
        session.add(
            MonthlySnapshotBucket(
                snapshot_id=snapshot.id,
                household_id=household_id,
                month=snapshot.month,
                owner=None,
                kind="loan_type",
                bucket=loan_bucket,
                assets_paise=0,
                invested_paise=0,
                liabilities_paise=liab_val,
            )
        )
    for (owner_name, loan_bucket), liab_val in sorted(owner_loans.items()):
        session.add(
            MonthlySnapshotBucket(
                snapshot_id=snapshot.id,
                household_id=household_id,
                month=snapshot.month,
                owner=owner_name,
                kind="loan_type",
                bucket=loan_bucket,
                assets_paise=0,
                invested_paise=0,
                liabilities_paise=liab_val,
            )
        )


def current_month_ist() -> str:
    """Current month in the business timezone, as YYYY-MM."""
    return business_today().strftime("%Y-%m")


async def generate_auto_snapshots(
    session: AsyncSession, month: str | None = None
) -> int:
    """Upsert the month-end snapshot for every household (skipping locked months).

    Called by the month-end scheduler job. Returns the number of households written.
    """
    target_month = month or current_month_ist()
    validate_month(target_month)
    household_ids = list((await session.execute(select(Household.id))).scalars().all())
    written = 0
    for household_id in household_ids:
        existing = await session.scalar(
            select(MonthlySnapshot).where(
                MonthlySnapshot.household_id == household_id,
                MonthlySnapshot.month == target_month,
            )
        )
        if existing is not None and existing.locked:
            continue
        await generate_snapshot(
            session,
            household_id,
            month=target_month,
            note=existing.note if existing is not None else None,
            source="auto",
        )
        written += 1
    return written


async def generate_snapshot(
    session: AsyncSession,
    household_id: int,
    *,
    month: str,
    note: str | None = None,
    source: str = "manual",
) -> MonthlySnapshot:
    validate_month(month)
    existing = await session.scalar(
        select(MonthlySnapshot).where(
            MonthlySnapshot.household_id == household_id, MonthlySnapshot.month == month
        )
    )
    if existing is not None and existing.locked:
        return existing

    nw = await networth_service.compute_net_worth(session, household_id)
    if existing is None:
        snapshot = MonthlySnapshot(
            household_id=household_id,
            month=month,
            source=source,
            assets_paise=nw["assets_paise"],
            liabilities_paise=nw["liabilities_paise"],
            net_worth_paise=nw["net_worth_paise"],
            invested_paise=nw["invested_paise"],
            note=note,
            locked=False,
        )
        session.add(snapshot)
    else:
        snapshot = existing
        snapshot.source = source
        snapshot.assets_paise = nw["assets_paise"]
        snapshot.liabilities_paise = nw["liabilities_paise"]
        snapshot.net_worth_paise = nw["net_worth_paise"]
        snapshot.invested_paise = nw["invested_paise"]
        snapshot.note = note

    if snapshot.net_worth_paise is None:  # defensive; should never happen
        raise DomainError("snapshot could not be computed")
    await session.flush()
    await _persist_snapshot_owners(session, snapshot, household_id)
    await _persist_snapshot_buckets(session, snapshot, household_id)
    await record_activity(
        session,
        household_id=household_id,
        action="snapshot.generated",
        summary=f"Snapshot for {month} recorded",
        entity_type="monthly_snapshot",
        entity_id=snapshot.id,
    )
    await session.commit()
    return snapshot
