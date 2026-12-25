"""Metal-rate REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import MetalRate
from wealthtracker.schemas import MetalRateOut, MetalRateOverride
from wealthtracker.services import metal_rates as metal_rates_service

router = APIRouter(prefix="/api/v1/metal-rates", tags=["metal-rates"])


@router.get("/latest", response_model=MetalRateOut)
async def latest_rate(
    household_id: int = Depends(get_current_household),  # requires auth; rate itself is global
    session: AsyncSession = Depends(get_session),
) -> MetalRate:
    rate = await metal_rates_service.latest_rate(session)
    if rate is None:
        raise HTTPException(status_code=404, detail="no metal rate available")
    return rate


@router.put("/override", response_model=MetalRateOut)
async def set_override(
    payload: MetalRateOverride,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> MetalRate:
    return await metal_rates_service.set_override(session, payload)
