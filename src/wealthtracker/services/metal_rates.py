"""Metal rate service: latest rate and manual overrides."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import MetalRate
from wealthtracker.schemas import MetalRateOverride


def _dec(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


async def latest_rate(session: AsyncSession) -> MetalRate | None:
    return await session.scalar(select(MetalRate).order_by(MetalRate.id.desc()).limit(1))


async def set_override(session: AsyncSession, payload: MetalRateOverride) -> MetalRate:
    rate = MetalRate(
        gold24k_per_gram=_dec(payload.gold24k_per_gram),
        gold22k_per_gram=_dec(payload.gold22k_per_gram),
        gold18k_per_gram=_dec(payload.gold18k_per_gram),
        silver999_per_gram=_dec(payload.silver999_per_gram),
        source="manual override",
        override=True,
    )
    session.add(rate)
    await session.commit()
    return rate
