"""Tests for configurable daily metal-rate auto-refresh (issue #472)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from wealthtracker.config import Settings, parse_ist_time
from wealthtracker.jobs import scheduler as scheduler_module
from wealthtracker.models import MetalRate
from wealthtracker.services import metal_rates as metal_rates_service


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("00:00", (0, 0)),
        ("09:05", (9, 5)),
        ("10:00", (10, 0)),
        ("11:30", (11, 30)),
        ("23:59", (23, 59)),
        ("  14:45  ", (14, 45)),
    ],
)
def test_parse_ist_time_valid(raw: str, expected: tuple[int, int]) -> None:
    assert parse_ist_time(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "9:00",
        "10:5",
        "24:00",
        "12:60",
        "-1:00",
        "10:00:00",
        "10am",
        "noon",
        None,
        1000,
    ],
)
def test_parse_ist_time_invalid(raw: object) -> None:
    with pytest.raises(ValueError):
        parse_ist_time(raw)  # type: ignore[arg-type]


def test_settings_refresh_time_ist_validation_and_legacy_fallback() -> None:
    default_settings = Settings(_env_file=None)
    assert default_settings.metal_rates_auto_refresh_enabled is True
    assert default_settings.metal_rates_refresh_time_ist == "10:00"

    custom = Settings(_env_file=None, metal_rates_refresh_time_ist="11:15")
    assert custom.metal_rates_refresh_time_ist == "11:15"

    legacy = Settings(_env_file=None, metal_rate_refresh_hour=14)
    assert legacy.metal_rates_refresh_time_ist == "14:00"

    override = Settings(
        _env_file=None,
        metal_rate_refresh_hour=14,
        metal_rates_refresh_time_ist="08:45",
    )
    assert override.metal_rates_refresh_time_ist == "08:45"

    with pytest.raises(ValidationError, match="WT_METAL_RATES_REFRESH_TIME_IST"):
        Settings(_env_file=None, metal_rates_refresh_time_ist="25:00")


def test_scheduler_registers_metal_job_at_configured_ist_time() -> None:
    settings = Settings(
        _env_file=None,
        metal_rates_auto_refresh_enabled=True,
        metal_rates_refresh_time_ist="11:30",
    )
    scheduler = scheduler_module.create_scheduler(settings)
    job = scheduler.get_job("daily_metal_rate_refresh")
    assert job is not None
    trigger_text = str(job.trigger)
    assert "hour='11'" in trigger_text
    assert "minute='30'" in trigger_text
    assert str(job.trigger.timezone) == "Asia/Kolkata"


def test_scheduler_skips_metal_job_when_auto_refresh_disabled() -> None:
    settings = Settings(
        _env_file=None,
        metal_rates_auto_refresh_enabled=False,
        metal_rates_refresh_time_ist="11:30",
    )
    scheduler = scheduler_module.create_scheduler(settings)
    assert scheduler.get_job("daily_metal_rate_refresh") is None
    assert scheduler.get_job("send_reminders") is not None


class _DummySessionCtx:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *_args: object) -> None:
        return None


async def test_run_metal_rate_refresh_records_success_and_sanitized_failure(
    tmp_path: Path,
) -> None:
    settings = Settings(_env_file=None, uploads_dir=str(tmp_path / "uploads"))
    fake_rate = MetalRate(
        id=42,
        gold24k_per_gram=Decimal("10000.00"),
        gold22k_per_gram=Decimal("9160.00"),
        gold18k_per_gram=Decimal("7500.00"),
        silver999_per_gram=Decimal("120.00"),
        source="goodreturns.in Chennai",
        override=False,
    )

    with (
        patch.object(
            scheduler_module, "session_factory", return_value=lambda: _DummySessionCtx()
        ),
        patch.object(
            metal_rates_service,
            "refresh_metal_rates",
            new=AsyncMock(return_value=fake_rate),
        ) as refresh_mock,
    ):
        await scheduler_module.run_metal_rate_refresh(settings)

    refresh_mock.assert_awaited_once()
    assert refresh_mock.call_args.kwargs.get("settings") is settings
    status = metal_rates_service.read_auto_refresh_status(settings)
    assert status["last_auto_refresh_status"] == "ok"
    assert status["last_auto_refresh_error"] is None
    assert status["last_auto_refresh_at"] is not None

    with (
        patch.object(
            scheduler_module, "session_factory", return_value=lambda: _DummySessionCtx()
        ),
        patch.object(
            metal_rates_service,
            "refresh_metal_rates",
            new=AsyncMock(side_effect=RuntimeError("secret-token-leak-test")),
        ),
        patch.object(
            scheduler_module, "_notify_job_failure", new=AsyncMock()
        ) as alert_mock,
    ):
        await scheduler_module.run_metal_rate_refresh(settings)

    alert_mock.assert_awaited_once()
    failed = metal_rates_service.read_auto_refresh_status(settings)
    assert failed["last_auto_refresh_status"] == "error"
    assert failed["last_auto_refresh_error"] == "RuntimeError"
    assert "secret-token-leak-test" not in str(failed["last_auto_refresh_error"])
    assert failed["last_auto_refresh_at"] is not None


async def test_metal_rates_status_endpoint(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("WT_METAL_SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("WT_METAL_RATES_AUTO_REFRESH_ENABLED", "true")
    monkeypatch.setenv("WT_METAL_RATES_REFRESH_TIME_IST", "11:15")

    res = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Metal User",
            "email": "metal-status@example.com",
            "password": "Str0ng!Password#1",
            "household_name": "Metal Status Home",
        },
    )
    assert res.status_code == 200, res.text

    initial = await client.get("/api/v1/metal-rates/status")
    assert initial.status_code == 200
    assert initial.json() == {
        "auto_refresh_enabled": True,
        "refresh_time_ist": "11:15",
        "last_auto_refresh_at": None,
        "last_auto_refresh_status": None,
        "last_auto_refresh_error": None,
    }

    settings = Settings(_env_file=None, uploads_dir=str(uploads_dir))
    recorded_at = datetime(2026, 1, 2, 5, 45, tzinfo=UTC)
    metal_rates_service.write_auto_refresh_status(
        settings, status="ok", error=None, at=recorded_at
    )

    updated = await client.get("/api/v1/metal-rates/status")
    assert updated.status_code == 200
    body = updated.json()
    assert body["auto_refresh_enabled"] is True
    assert body["refresh_time_ist"] == "11:15"
    assert body["last_auto_refresh_status"] == "ok"
    assert body["last_auto_refresh_error"] is None
    assert body["last_auto_refresh_at"].startswith("2026-01-02T05:45:00")

    monkeypatch.setenv("WT_METAL_RATES_AUTO_REFRESH_ENABLED", "false")
    disabled = await client.get("/api/v1/metal-rates/status")
    assert disabled.status_code == 200
    assert disabled.json()["auto_refresh_enabled"] is False
