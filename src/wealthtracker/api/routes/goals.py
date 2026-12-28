"""Financial goals REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.schemas import (
    GoalCreate,
    GoalDetailOut,
    GoalListOut,
    GoalStatus,
    GoalSummaryOut,
    GoalUpdate,
)
from wealthtracker.services import goals as goals_service

router = APIRouter(prefix="/api/v1", tags=["goals"])


def _reject_owner_and_view(owner: str | None, view_id: int | None) -> None:
    if owner and owner.strip() and view_id is not None:
        raise HTTPException(status_code=400, detail="use either owner or view_id, not both")


# Summary must be registered BEFORE /goals/{goal_id}.


@router.get("/goals", response_model=GoalListOut)
async def list_goals(
    status: GoalStatus | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _reject_owner_and_view(owner, view_id)
    return await goals_service.list_goals(
        session, household_id, status=status, owner=owner, view_id=view_id
    )


@router.get("/goals/summary", response_model=GoalSummaryOut)
async def get_goals_summary(
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _reject_owner_and_view(owner, view_id)
    return await goals_service.goals_summary(
        session, household_id, owner=owner, view_id=view_id
    )


@router.get("/goals/{goal_id}", response_model=GoalDetailOut)
async def get_goal(
    goal_id: int,
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _reject_owner_and_view(owner, view_id)
    return await goals_service.get_goal(
        session, household_id, goal_id, owner=owner, view_id=view_id
    )


@router.post("/goals", response_model=GoalDetailOut)
async def create_goal(
    payload: GoalCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await goals_service.create_goal(session, household_id, payload)


@router.patch("/goals/{goal_id}", response_model=GoalDetailOut)
async def update_goal(
    goal_id: int,
    payload: GoalUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await goals_service.update_goal(session, household_id, goal_id, payload)


@router.delete("/goals/{goal_id}")
async def delete_goal(
    goal_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await goals_service.delete_goal(session, household_id, goal_id)
    return {"status": "removed"}
