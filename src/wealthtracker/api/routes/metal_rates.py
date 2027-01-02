"""Metal-rate REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_current_owner, get_session
from wealthtracker.config import Settings
from wealthtracker.models import MetalRate, User
from wealthtracker.schemas import MetalRateOut, MetalRateOverride, MetalRateStatusOut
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


@router.get("/status", response_model=MetalRateStatusOut)
async def auto_refresh_status(
    household_id: int = Depends(get_current_household),  # requires auth; status is global
) -> MetalRateStatusOut:
    settings = Settings()
    persisted = metal_rates_service.read_auto_refresh_status(settings)
    return MetalRateStatusOut(
        auto_refresh_enabled=bool(
            settings.metal_scheduler_enabled and settings.metal_rates_auto_refresh_enabled
        ),
        refresh_time_ist=settings.metal_rates_refresh_time_ist,
        last_auto_refresh_at=persisted["last_auto_refresh_at"],
        last_auto_refresh_status=persisted["last_auto_refresh_status"],
        last_auto_refresh_error=persisted["last_auto_refresh_error"],
    )


@router.put("/override", response_model=MetalRateOut)
async def set_override(
    payload: MetalRateOverride,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> MetalRate:
    return await metal_rates_service.set_override(
        session, payload, household_id=owner.household_id, actor=owner.email
    )


@router.post("/refresh", response_model=MetalRateOut)
async def refresh_rates(
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> MetalRate:
    """Fetch live gold/silver rates now and revalue all gold/silver holdings."""
    try:
        return await metal_rates_service.refresh_metal_rates(
            session, household_id=owner.household_id, actor=owner.email
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail="Could not fetch live metal rates. Try again later or set a manual override.",
        ) from exc
