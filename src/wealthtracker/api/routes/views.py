"""Custom view routes: saved groups of family members."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_current_owner, get_session
from wealthtracker.models import CustomView, User
from wealthtracker.schemas import CustomViewCreate, CustomViewOut, CustomViewUpdate
from wealthtracker.services import views as views_service

router = APIRouter(prefix="/api/v1/views", tags=["views"])


@router.get("", response_model=list[CustomViewOut])
async def list_views(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[CustomView]:
    return await views_service.list_views(session, household_id)


@router.post("", response_model=CustomViewOut)
async def create_view(
    payload: CustomViewCreate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> CustomView:
    return await views_service.create_view(session, owner.household_id, payload, actor=owner.email)


@router.patch("/{view_id}", response_model=CustomViewOut)
async def update_view(
    view_id: int,
    payload: CustomViewUpdate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> CustomView:
    return await views_service.update_view(session, view_id, owner.household_id, payload, actor=owner.email)


@router.delete("/{view_id}")
async def delete_view(
    view_id: int,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await views_service.remove_view(session, view_id, owner.household_id, actor=owner.email)
    return {"status": "removed"}
