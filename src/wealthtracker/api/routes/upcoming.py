"""Upcoming obligations REST route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.domain.upcoming import DEFAULT_UPCOMING_DAYS, MAX_UPCOMING_DAYS
from wealthtracker.schemas import UpcomingItemOut
from wealthtracker.services import upcoming as upcoming_service

router = APIRouter(prefix="/api/v1", tags=["upcoming"])


@router.get("/upcoming", response_model=list[UpcomingItemOut])
async def list_upcoming(
    days: int = Query(DEFAULT_UPCOMING_DAYS, ge=1, le=MAX_UPCOMING_DAYS),
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[UpcomingItemOut]:
    return await upcoming_service.list_upcoming(session, household_id, days=days)
