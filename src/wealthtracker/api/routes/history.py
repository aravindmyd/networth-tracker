"""History, snapshot and activity REST routes."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import ActivityEvent, MonthlySnapshot
from wealthtracker.schemas import ActivityOut, ActivityPageOut, SnapshotCreate, SnapshotOut
from wealthtracker.services import history as history_service

router = APIRouter(prefix="/api/v1", tags=["history"])


@router.get("/history", response_model=list[SnapshotOut])
async def list_history(
    owner: str | None = None,
    view_id: int | None = None,
    loan_type: str | None = None,
    asset_group: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[SnapshotOut]:
    if owner and owner.strip() and view_id is not None:
        raise HTTPException(status_code=400, detail="use either owner or view_id, not both")
    if loan_type and loan_type.strip() and asset_group and asset_group.strip():
        raise HTTPException(
            status_code=400, detail="use either loan_type or asset_group, not both"
        )
    return await history_service.list_snapshots_for_scope(
        session,
        household_id,
        owner=owner,
        view_id=view_id,
        loan_type=loan_type,
        asset_group=asset_group,
    )


@router.post("/history/snapshots", response_model=SnapshotOut)
async def create_snapshot(
    payload: SnapshotCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> MonthlySnapshot:
    return await history_service.generate_snapshot(
        session, household_id, month=payload.month, note=payload.note, source="manual"
    )


@router.get("/activity", response_model=list[ActivityOut])
async def list_activity(
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    cursor: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[ActivityEvent]:
    return await history_service.list_activity(
        session,
        household_id,
        limit=limit,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        source=source,
        q=q,
        date_from=date_from,
        date_to=date_to,
        cursor=cursor,
    )


@router.get("/activity/page", response_model=ActivityPageOut)
async def list_activity_page(
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    cursor: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ActivityPageOut:
    items, next_cursor = await history_service.list_activity_page(
        session,
        household_id,
        limit=limit,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        source=source,
        q=q,
        date_from=date_from,
        date_to=date_to,
        cursor=cursor,
    )
    return ActivityPageOut(
        items=[ActivityOut.model_validate(item) for item in items],
        next_cursor=next_cursor,
    )
