"""Public application version endpoint used by the Settings update check."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from wealthtracker import __version__
from wealthtracker.main import app
from wealthtracker.services import app_updates


@pytest.fixture(autouse=True)
def _clear_release_cache():
    app_updates.clear_release_cache()
    yield
    app_updates.clear_release_cache()


async def test_version_is_public_no_store_and_matches_package_version(client):
    response = await client.get("/api/v1/version")

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == __version__
    assert body["release_check_status"] == "disabled"
    assert body["update_available"] is False
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


async def test_version_reports_newer_latest_release_and_supports_refresh(client, monkeypatch):
    seen_refresh: list[bool] = []

    async def fake_fetch_latest_release(current_version: str, *, refresh: bool = False):
        seen_refresh.append(refresh)
        return app_updates.ReleaseCheckResult(
            latest_version="99.0.0",
            release_url="https://github.com/aravindmyd/networth-tracker/releases/tag/v99.0.0",
            update_available=True,
            release_check_status="ok",
            checked_at="2026-12-29T17:00:00Z",
        )

    monkeypatch.setattr(app_updates, "fetch_latest_release", fake_fetch_latest_release)

    response = await client.get("/api/v1/version")
    assert response.status_code == 200
    assert response.json() == {
        "version": __version__,
        "latest_version": "99.0.0",
        "release_url": "https://github.com/aravindmyd/networth-tracker/releases/tag/v99.0.0",
        "update_available": True,
        "release_check_status": "ok",
        "release_check_error": None,
        "checked_at": "2026-12-29T17:00:00Z",
    }

    refreshed = await client.get("/api/v1/version?refresh=1")
    assert refreshed.status_code == 200
    assert seen_refresh == [False, True]


async def test_version_falls_back_cleanly_when_release_check_is_unavailable(client, monkeypatch):
    async def fake_unavailable(current_version: str, *, refresh: bool = False):
        return app_updates.ReleaseCheckResult(
            release_check_status="unavailable",
            release_check_error="Release check rate-limited.",
            checked_at="2026-12-29T17:00:00Z",
        )

    monkeypatch.setattr(app_updates, "fetch_latest_release", fake_unavailable)

    response = await client.get("/api/v1/version")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == __version__
    assert body["latest_version"] is None
    assert body["update_available"] is False
    assert body["release_check_status"] == "unavailable"
    assert body["release_check_error"] == "Release check rate-limited."


async def test_version_does_not_require_auth_and_survives_logout(client):
    signup = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Owner One",
            "email": "owner@example.com",
            "password": "WealthLedger#2026",
        },
    )
    assert signup.status_code == 200, signup.text
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    assert (await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})).status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    # Signed-out cookie jar still reaches the public endpoint without redirecting.
    response = await client.get("/api/v1/version")
    assert response.status_code == 200
    assert response.json()["version"] == __version__
    assert response.headers["cache-control"] == "no-store"

    # A completely fresh client with no session works too.
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        anonymous_response = await anonymous.get("/api/v1/version")
    assert anonymous_response.status_code == 200
    assert anonymous_response.json()["version"] == __version__
    assert anonymous_response.headers["cache-control"] == "no-store"


async def test_version_rejects_unsupported_methods_with_no_store(client):
    response = await client.post("/api/v1/version")
    assert response.status_code == 405
    assert response.headers["cache-control"] == "no-store"
    assert "error" in response.json()
