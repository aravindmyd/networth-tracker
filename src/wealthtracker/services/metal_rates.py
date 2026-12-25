"""Metal rate service: latest rate, manual overrides and daily live refresh."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings
from wealthtracker.domain.metals import rates_from_spot
from wealthtracker.models import MetalRate
from wealthtracker.schemas import MetalRateOverride
from wealthtracker.services import assets as assets_service

RatesFetcher = Callable[[Settings], Awaitable[dict[str, Decimal]]]


def _dec(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def parse_spot_payloads(
    gold_payload: dict, silver_payload: dict, fx_payload: dict
) -> dict[str, Decimal]:
    """Turn gold-api.com XAU/XAG payloads and an open.er-api USD payload into per-gram INR rates."""
    gold_usd = Decimal(str(gold_payload["price"]))
    silver_usd = Decimal(str(silver_payload["price"]))
    usd_inr = Decimal(str(fx_payload["rates"]["INR"]))
    return rates_from_spot(gold_usd, silver_usd, usd_inr)


async def fetch_live_rates(settings: Settings | None = None) -> dict[str, Decimal]:
    """Fetch spot gold/silver (USD per troy ounce) and USD→INR, returning rupee per-gram rates."""
    settings = settings or Settings()
    headers = {"User-Agent": "WealthTracker/0.1"}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        gold_resp, silver_resp, fx_resp = await asyncio.gather(
            client.get(settings.metal_rate_gold_url),
            client.get(settings.metal_rate_silver_url),
            client.get(settings.metal_rate_fx_url),
        )
    for response, label in ((gold_resp, "gold"), (silver_resp, "silver"), (fx_resp, "usd/inr")):
        if response.status_code != 200:
            raise RuntimeError(f"metal rate provider returned {response.status_code} for {label}")
    return parse_spot_payloads(gold_resp.json(), silver_resp.json(), fx_resp.json())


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
    await session.flush()
    await assets_service.revalue_metal_assets(session, rate)
    await session.commit()
    return rate


async def refresh_metal_rates(
    session: AsyncSession,
    settings: Settings | None = None,
    fetcher: RatesFetcher | None = None,
) -> MetalRate:
    """Fetch live rates, store them as a new non-override entry and revalue metal assets."""
    settings = settings or Settings()
    rates = await (fetcher(settings) if fetcher is not None else fetch_live_rates(settings))
    rate = MetalRate(
        gold24k_per_gram=rates["gold24k_per_gram"],
        gold22k_per_gram=rates["gold22k_per_gram"],
        gold18k_per_gram=rates["gold18k_per_gram"],
        silver999_per_gram=rates["silver999_per_gram"],
        source="gold-api.com spot × USD/INR",
        override=False,
    )
    session.add(rate)
    await session.flush()
    await assets_service.revalue_metal_assets(session, rate)
    await session.commit()
    return rate
