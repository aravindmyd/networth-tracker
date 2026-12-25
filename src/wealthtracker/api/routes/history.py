"""History, snapshot and activity REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import ActivityEvent, MonthlySnapshot
from wealthtracker.schemas import ActivityOut, SnapshotCreate, SnapshotOut
from wealthtracker.services import history as history_service

router = APIRouter(prefix="/api/v1", tags=["history"])


@router.get("/history", response_model=list[SnapshotOut])
async def list_history(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[MonthlySnapshot]:
    return await history_service.list_snapshots(session, household_id)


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
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[ActivityEvent]:
    return await history_service.list_activity(
        session, household_id, limit=limit, entity_type=entity_type, entity_id=entity_id
    )
