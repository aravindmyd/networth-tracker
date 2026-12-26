"""In-app reminder notifications REST route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.config import Settings
from wealthtracker.schemas import NotificationOut
from wealthtracker.services import reminders as reminders_service

router = APIRouter(prefix="/api/v1", tags=["notifications"])
settings = Settings()


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    limit: int = Query(50, ge=1, le=200),
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[NotificationOut]:
    return await reminders_service.list_notifications(
        session,
        household_id,
        limit=limit,
        stale_days=settings.stale_valuation_days,
    )
