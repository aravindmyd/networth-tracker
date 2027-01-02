"""Metal rate service: latest rate, manual overrides and daily live refresh.

Live rates default to Indian retail rates published by GoodReturns for a configured city
(Chennai by default via ``WT_METAL_GOODRETURNS_CITY``; explicit gold/silver URL settings
override the derived city pages). ``WT_METAL_PROVIDER=spot`` switches to the international
spot provider
(gold-api.com XAU/XAG × USD/INR), which excludes Indian import duty/GST/premiums and is
therefore lower than local retail rates. The provider used is recorded in ``MetalRate.source``.
"""

from __future__ import annotations

import asyncio
import contextlib
import html as html_lib
import json
import logging
import os
import re
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings, validate_outbound_url
from wealthtracker.domain.metals import apply_spot_markup, rates_from_spot
from wealthtracker.models import MetalRate
from wealthtracker.schemas import MetalRateOverride
from wealthtracker.services import assets as assets_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError

RatesFetcher = Callable[[Settings], Awaitable[dict[str, Decimal]]]
_TWO_DP = Decimal("0.01")
_HTTP_HEADERS = {"User-Agent": "WealthTracker/0.1"}
_GOODRETURNS_HEADERS = {
    "User-Agent": "WealthTracker/0.1",
    "Accept": "text/html,application/xhtml+xml",
}
_STATUS_FILENAME = "metal_rate_refresh_status.json"
logger = logging.getLogger(__name__)


def metal_refresh_status_path(settings: Settings | None = None) -> Path:
    """Return the lightweight JSON path used to persist auto-refresh status."""
    resolved = settings or Settings()
    uploads_dir = Path(resolved.uploads_dir).expanduser()
    return uploads_dir.parent / _STATUS_FILENAME


def read_auto_refresh_status(settings: Settings | None = None) -> dict[str, Any]:
    """Read the last persisted auto-refresh status without raising on missing/corrupt data."""
    empty: dict[str, Any] = {
        "last_auto_refresh_at": None,
        "last_auto_refresh_status": None,
        "last_auto_refresh_error": None,
    }
    path = metal_refresh_status_path(settings)
    if not path.is_file():
        return empty
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(payload, dict):
        return empty
    raw_at = payload.get("last_auto_refresh_at")
    raw_status = payload.get("last_auto_refresh_status")
    raw_error = payload.get("last_auto_refresh_error")
    return {
        "last_auto_refresh_at": raw_at if isinstance(raw_at, str) and raw_at.strip() else None,
        "last_auto_refresh_status": (
            raw_status if isinstance(raw_status, str) and raw_status.strip() else None
        ),
        "last_auto_refresh_error": (
            raw_error if isinstance(raw_error, str) and raw_error.strip() else None
        ),
    }


def write_auto_refresh_status(
    settings: Settings | None,
    *,
    status: str,
    error: str | None = None,
    at: datetime | None = None,
) -> None:
    """Atomically persist the latest auto-refresh status (best-effort, never raises)."""
    path = metal_refresh_status_path(settings)
    timestamp = (at or datetime.now(UTC)).astimezone(UTC).isoformat()
    payload = {
        "last_auto_refresh_at": timestamp,
        "last_auto_refresh_status": status,
        "last_auto_refresh_error": error,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".metal_rate_status_", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_name, path)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
    except OSError as exc:
        logger.warning(
            "Could not persist metal-rate auto-refresh status (%s)",
            type(exc).__name__,
        )


def _parse_override_rate(value: str | None, label: str) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError(f"{label} must be a positive number in rupees per gram")
    raw = value.strip()
    if not raw:
        raise DomainError(f"{label} must be a positive number in rupees per gram")
    try:
        parsed = Decimal(raw)
    except InvalidOperation as exc:
        raise DomainError(f"{label} must be a positive number in rupees per gram") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise DomainError(f"{label} must be greater than zero")
    if parsed > Decimal("9999999999.99"):
        raise DomainError(f"{label} is too large")
    exponent = parsed.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise DomainError(f"{label} can have at most 2 decimal places")
    return parsed.quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def parse_spot_payloads(
    gold_payload: dict, silver_payload: dict, fx_payload: dict
) -> dict[str, Decimal]:
    """Turn gold-api.com XAU/XAG payloads and an open.er-api USD payload into per-gram INR rates."""
    gold_usd = Decimal(str(gold_payload["price"]))
    silver_usd = Decimal(str(silver_payload["price"]))
    usd_inr = Decimal(str(fx_payload["rates"]["INR"]))
    return rates_from_spot(gold_usd, silver_usd, usd_inr)


# --- GoodReturns (Indian city retail rates) HTML parsing ---


def _plain_text(fragment: str) -> str:
    """Strip tags/scripts, decode entities (e.g. ``&#x20b9;``) and collapse whitespace."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", fragment)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _rupees(raw: str) -> Decimal:
    return Decimal(raw.replace(",", "")).quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def _intro_section(html_text: str) -> str:
    match = re.search(
        r'(?is)<section[^>]*id="gr_top_intro_content"[^>]*>(.*?)</section>', html_text
    )
    return match.group(1) if match else ""


def _table_first_row_cells(html_text: str, heading: str) -> list[str]:
    """Plain-text cells of the first body row in the table following a section heading."""
    table = re.search(rf"(?is){heading}.*?<tbody[^>]*>(.*?)</tbody>", html_text)
    if not table:
        return []
    row = re.search(r"(?is)<tr[^>]*>(.*?)</tr>", table.group(1))
    if not row:
        return []
    return [_plain_text(cell) for cell in re.findall(r"(?is)<td[^>]*>(.*?)</td>", row.group(1))]


def parse_goodreturns_gold_html(html_text: str) -> dict[str, Decimal]:
    """Parse a GoodReturns city gold page into 24K/22K/18K per-gram INR rates.

    Primary source is the intro sentence ("₹12,726 per gram for 24 karat gold…"); fallback is
    the first data row of the "Today Gold Price Per Gram" table. Missing 22K/18K rates are
    derived from 24K using 916/999 and 750/999. Raises ``ValueError`` if 24K cannot be found.
    """
    rates: dict[str, Decimal] = {}
    intro = _plain_text(_intro_section(html_text))
    for key, karat in (
        ("gold24k_per_gram", "24"),
        ("gold22k_per_gram", "22"),
        ("gold18k_per_gram", "18"),
    ):
        match = re.search(
            rf"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s+per gram for\s+{karat}\s+karat", intro, re.I
        )
        if match:
            rates[key] = _rupees(match.group(1))

    if len(rates) < 3:
        cells = _table_first_row_cells(html_text, "Today Gold Price Per Gram")
        for key, cell in zip(
            ("gold24k_per_gram", "gold22k_per_gram", "gold18k_per_gram"), cells[1:4], strict=False
        ):
            amount = re.search(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)", cell)
            if amount:
                rates[key] = _rupees(amount.group(1))

    gold24 = rates.get("gold24k_per_gram")
    if gold24 is None or gold24 <= 0:
        raise ValueError("could not parse 24K gold rate from GoodReturns page")
    rates.setdefault(
        "gold22k_per_gram",
        (gold24 * Decimal("916") / Decimal("999")).quantize(_TWO_DP, rounding=ROUND_HALF_UP),
    )
    rates.setdefault(
        "gold18k_per_gram",
        (gold24 * Decimal("750") / Decimal("999")).quantize(_TWO_DP, rounding=ROUND_HALF_UP),
    )
    return rates


def parse_goodreturns_silver_html(html_text: str) -> Decimal:
    """Parse a GoodReturns city silver page into the 999 per-gram INR rate."""
    intro = _plain_text(_intro_section(html_text))
    value: Decimal | None = None
    per_gram = re.search(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s+per gram", intro, re.I)
    if per_gram:
        value = _rupees(per_gram.group(1))
    else:
        per_kg = re.search(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s+per kilogram", intro, re.I)
        if per_kg:
            value = (_rupees(per_kg.group(1)) / Decimal("1000")).quantize(
                _TWO_DP, rounding=ROUND_HALF_UP
            )
        else:
            cells = _table_first_row_cells(html_text, "Today Silver Price Per Gram")
            if len(cells) > 1:
                amount = re.search(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)", cells[1])
                if amount:
                    value = _rupees(amount.group(1))
    if value is None or value <= 0:
        raise ValueError("could not parse silver rate from GoodReturns page")
    return value


def parse_goodreturns_platinum_html(html_text: str) -> Decimal:
    """Parse a GoodReturns platinum page into the 999 per-gram INR rate.

    Accepts explicit 999-platinum-per-gram context and the dedicated GoodReturns city-page
    intro phrasing ("The price of platinum in <City> today is ₹ X per gram") when no
    950/900/gold/silver qualifier is present in that sentence. Ambiguous pages (950-only,
    other metals, per-10-gram prices, or tables without a 999-platinum label) are rejected
    so the caller treats platinum as unavailable instead of storing a wrong rate.
    """
    intro = _plain_text(_intro_section(html_text))
    amount = r"([0-9][0-9,]*(?:\.[0-9]+)?)"
    value: Decimal | None = None
    patterns = (
        rf"₹\s*{amount}\s+per gram for\s+999(?:\s*\([^)]*\))?\s*(?:purity\s*)?(?:fine\s+)?platinum\b",
        rf"₹\s*{amount}\s+per gram for\s+platinum\s*\(?\s*999\s*\)?",
        rf"999(?:\s*\([^)]*\))?\s*(?:purity\s*)?(?:fine\s+)?platinum\b"
        rf"(?:(?!\b(?:gold|silver)\b)[^₹.]){{0,80}}?₹\s*{amount}\s+per gram\b",
    )
    for pattern in patterns:
        match = re.search(pattern, intro, re.I)
        if match:
            value = _rupees(match.group(1))
            break
    if value is None:
        city_pattern = (
            rf"\bthe\s+price\s+of\s+platinum\s+in\s+[a-z][a-z\s-]*?\s+today\s+is\s+"
            rf"₹\s*{amount}\s+per\s+gram\b"
        )
        for sentence in re.split(r"(?<=[.!?])\s+", intro):
            if re.search(r"\b(?:950|900|gold|silver)\b", sentence, re.I):
                continue
            match = re.search(city_pattern, sentence, re.I)
            if match:
                value = _rupees(match.group(1))
                break
    if value is None:
        value = _platinum_999_from_table(html_text)
    if value is None or value <= 0:
        raise ValueError("could not parse 999 platinum rate from GoodReturns page")
    return value


def _platinum_999_from_table(html_text: str) -> Decimal | None:
    """Parse a explicitly labelled 999-platinum cell from a per-gram platinum table."""
    section = re.search(
        r"(?is)(?:Today\s+)?Platinum\s+Price\s+Per\s+Gram.*?<table[^>]*>(.*?)</table>",
        html_text,
    )
    if not section:
        return None
    rows = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", section.group(1))
    for row in rows:
        cells = [
            _plain_text(cell)
            for cell in re.findall(r"(?is)<t[hd][^>]*>(.*?)</t[hd]>", row)
        ]
        lowered_row = " ".join(cells).lower()
        if re.search(r"\bper\s+10\s*(?:g|gram)|\b10\s*(?:g|gram)\b", lowered_row):
            continue
        for index, cell in enumerate(cells):
            low = cell.lower()
            if "999" not in low or "platinum" not in low:
                continue
            candidates = [cell, *cells[index + 1 :]]
            for candidate in candidates:
                candidate_low = candidate.lower()
                if re.search(r"\bper\s+10\s*(?:g|gram)|\b10\s*(?:g|gram)\b", candidate_low):
                    return None
                match = re.search(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)", candidate)
                if match:
                    return _rupees(match.group(1))
    return None


async def _fetch_goodreturns(settings: Settings) -> dict[str, Decimal]:
    require_https = settings.is_production
    try:
        gold_url = validate_outbound_url(
            settings.metal_goodreturns_gold_url,
            name="WT_METAL_GOODRETURNS_GOLD_URL",
            require_https=require_https,
        )
        silver_url = validate_outbound_url(
            settings.metal_goodreturns_silver_url,
            name="WT_METAL_GOODRETURNS_SILVER_URL",
            require_https=require_https,
        )
        platinum_url = validate_outbound_url(
            settings.metal_goodreturns_platinum_url,
            name="WT_METAL_GOODRETURNS_PLATINUM_URL",
            require_https=require_https,
        )
    except ValueError as exc:
        raise RuntimeError(f"invalid GoodReturns URL: {exc}") from exc

    async with httpx.AsyncClient(
        timeout=20, headers=_GOODRETURNS_HEADERS, follow_redirects=False
    ) as client:
        gold_resp, silver_resp, platinum_resp = await asyncio.gather(
            client.get(gold_url),
            client.get(silver_url),
            client.get(platinum_url),
            return_exceptions=True,
        )
    if isinstance(gold_resp, BaseException):
        raise RuntimeError("GoodReturns request failed for gold rates") from gold_resp
    if isinstance(silver_resp, BaseException):
        raise RuntimeError("GoodReturns request failed for silver rates") from silver_resp
    for response, label in ((gold_resp, "gold"), (silver_resp, "silver")):
        if response.status_code != 200:
            raise RuntimeError(
                f"GoodReturns returned {response.status_code} for {label} rates"
            )
    gold = parse_goodreturns_gold_html(gold_resp.text)
    silver = parse_goodreturns_silver_html(silver_resp.text)
    rates: dict[str, Decimal] = {**gold, "silver999_per_gram": silver}
    # Platinum is optional: if GoodReturns has no page/rate, gold/silver still refresh and
    # platinum jewellery stays explicitly unavailable until a manual override is saved.
    platinum: Decimal | None = None
    if isinstance(platinum_resp, BaseException):
        logger.warning("GoodReturns platinum request failed: %s", type(platinum_resp).__name__)
    elif platinum_resp.status_code != 200:
        logger.warning(
            "GoodReturns platinum rates unavailable (HTTP %s)", platinum_resp.status_code
        )
    else:
        try:
            platinum = parse_goodreturns_platinum_html(platinum_resp.text)
        except ValueError:
            logger.warning("Could not parse platinum rate from GoodReturns page")
    if platinum is not None:
        rates["platinum999_per_gram"] = platinum
    return rates


async def _fetch_spot(settings: Settings) -> dict[str, Decimal]:
    require_https = settings.is_production
    try:
        gold_url = validate_outbound_url(
            settings.metal_rate_gold_url,
            name="WT_METAL_RATE_GOLD_URL",
            require_https=require_https,
        )
        silver_url = validate_outbound_url(
            settings.metal_rate_silver_url,
            name="WT_METAL_RATE_SILVER_URL",
            require_https=require_https,
        )
        fx_url = validate_outbound_url(
            settings.metal_rate_fx_url,
            name="WT_METAL_RATE_FX_URL",
            require_https=require_https,
        )
    except ValueError as exc:
        raise RuntimeError(f"invalid metal rate URL: {exc}") from exc

    async with httpx.AsyncClient(
        timeout=20, headers=_HTTP_HEADERS, follow_redirects=False
    ) as client:
        gold_resp, silver_resp, fx_resp = await asyncio.gather(
            client.get(gold_url),
            client.get(silver_url),
            client.get(fx_url),
        )
    for response, label in ((gold_resp, "gold"), (silver_resp, "silver"), (fx_resp, "usd/inr")):
        if response.status_code != 200:
            raise RuntimeError(f"metal rate provider returned {response.status_code} for {label}")
    rates = parse_spot_payloads(gold_resp.json(), silver_resp.json(), fx_resp.json())
    if settings.metal_spot_markup_pct > 0:
        rates = apply_spot_markup(rates, settings.metal_spot_markup_pct)
    return rates


async def fetch_live_rates(settings: Settings | None = None) -> dict[str, Decimal]:
    """Fetch live per-gram INR rates from the configured provider."""
    settings = settings or Settings()
    provider = settings.metal_provider.strip().lower()
    if provider == "goodreturns":
        return await _fetch_goodreturns(settings)
    if provider == "spot":
        return await _fetch_spot(settings)
    raise RuntimeError(f"unknown metal rate provider: {settings.metal_provider}")


def rate_source(settings: Settings | None = None) -> str:
    """Human-readable source label stored with a live rate.

    The GoodReturns label follows the gold URL: GoodReturns hosts are shown as
    ``goodreturns.in <City>`` derived from the URL path, while other hosts use their
    hostname. Silver-only URL overrides do not change this label.
    """
    settings = settings or Settings()
    provider = settings.metal_provider.strip().lower()
    if provider == "spot":
        markup = settings.metal_spot_markup_pct
        if markup > 0:
            label = format(markup.normalize(), "f")
            return f"gold-api.com spot × USD/INR (+{label}%)"
        return "gold-api.com spot × USD/INR"
    if provider == "goodreturns":
        gold_url = settings.metal_goodreturns_gold_url
        parsed = urlparse(gold_url)
        host = (parsed.hostname or "").lower()
        if host == "goodreturns.in" or host.endswith(".goodreturns.in"):
            slug = parsed.path.rstrip("/").rsplit("/", 1)[-1]
            slug = re.sub(r"(?i)\.html$", "", slug)
            city = re.sub(r"[-_\s]+", " ", slug).strip().title()
            return f"goodreturns.in {city}" if city else "goodreturns.in"
        return host or gold_url or "unknown"
    return settings.metal_provider


async def latest_rate(session: AsyncSession) -> MetalRate | None:
    return await session.scalar(select(MetalRate).order_by(MetalRate.id.desc()).limit(1))


async def set_override(
    session: AsyncSession,
    payload: MetalRateOverride,
    *,
    household_id: int | None = None,
    actor: str | None = None,
) -> MetalRate:
    rate = MetalRate(
        gold24k_per_gram=_parse_override_rate(payload.gold24k_per_gram, "gold24k_per_gram"),
        gold22k_per_gram=_parse_override_rate(payload.gold22k_per_gram, "gold22k_per_gram"),
        gold18k_per_gram=_parse_override_rate(payload.gold18k_per_gram, "gold18k_per_gram"),
        silver999_per_gram=_parse_override_rate(payload.silver999_per_gram, "silver999_per_gram"),
        platinum999_per_gram=_parse_override_rate(
            payload.platinum999_per_gram, "platinum999_per_gram"
        ),
        source="manual override",
        override=True,
    )
    session.add(rate)
    await session.flush()
    await assets_service.revalue_metal_assets(session, rate)
    if household_id is not None:
        await record_activity(
            session,
            household_id=household_id,
            action="metal_rate.override",
            summary="Metal rates overridden manually",
            entity_type="metal_rate",
            entity_id=rate.id,
            actor=actor,
        )
    await session.commit()
    return rate


async def refresh_metal_rates(
    session: AsyncSession,
    settings: Settings | None = None,
    fetcher: RatesFetcher | None = None,
    *,
    household_id: int | None = None,
    actor: str | None = None,
) -> MetalRate:
    """Fetch live rates, store them as a new non-override entry and revalue metal assets."""
    settings = settings or Settings()
    rates = await (fetcher(settings) if fetcher is not None else fetch_live_rates(settings))
    rate = MetalRate(
        gold24k_per_gram=rates["gold24k_per_gram"],
        gold22k_per_gram=rates["gold22k_per_gram"],
        gold18k_per_gram=rates["gold18k_per_gram"],
        silver999_per_gram=rates["silver999_per_gram"],
        platinum999_per_gram=rates.get("platinum999_per_gram"),
        source=rate_source(settings),
        override=False,
    )
    session.add(rate)
    await session.flush()
    await assets_service.revalue_metal_assets(session, rate)
    if household_id is not None:
        await record_activity(
            session,
            household_id=household_id,
            action="metal_rate.refreshed",
            summary="Live metal rates refreshed",
            entity_type="metal_rate",
            entity_id=rate.id,
            actor=actor,
        )
    await session.commit()
    return rate
