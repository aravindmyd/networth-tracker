"""In-app reminder notifications REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import (
    get_current_household,
    get_current_user,
    get_session,
    resolve_session_user,
)
from wealthtracker.config import Settings
from wealthtracker.models import User
from wealthtracker.schemas import (
    NotificationDismissAllOut,
    NotificationDismissAllRequest,
    NotificationDismissOut,
    NotificationOut,
)
from wealthtracker.services import reminders as reminders_service

router = APIRouter(prefix="/api/v1", tags=["notifications"])
settings = Settings()


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    include_dismissed: bool = Query(False),
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[NotificationOut]:
    user_id: int | None = None
    if not request.headers.getlist("authorization"):
        user = await resolve_session_user(request, session)
        if user is not None:
            user_id = user.id
    return await reminders_service.list_notifications(
        session,
        household_id,
        limit=limit,
        stale_days=settings.stale_valuation_days,
        user_id=user_id,
        include_dismissed=include_dismissed,
    )


@router.post("/notifications/dismiss-all", response_model=NotificationDismissAllOut)
async def dismiss_all_notifications(
    payload: NotificationDismissAllRequest | None = Body(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NotificationDismissAllOut:
    try:
        return await reminders_service.dismiss_all_notifications(
            session,
            user.household_id,
            user.id,
            item_keys=payload.item_keys if payload is not None else None,
            stale_days=settings.stale_valuation_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/notifications/{key}/dismiss", response_model=NotificationDismissOut)
async def dismiss_notification(
    key: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NotificationDismissOut:
    try:
        return await reminders_service.dismiss_notification(session, user.id, key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/notifications/{key}/dismiss", response_model=NotificationDismissOut)
async def restore_notification(
    key: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NotificationDismissOut:
    try:
        return await reminders_service.restore_notification(session, user.id, key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
