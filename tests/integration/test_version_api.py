"""Public application version endpoint used by the Settings update check."""

from __future__ import annotations

import httpx
from httpx import ASGITransport

from wealthtracker import __version__
from wealthtracker.main import app


async def test_version_is_public_no_store_and_matches_package_version(client):
    response = await client.get("/api/v1/version")

    assert response.status_code == 200
    assert response.json() == {"version": __version__}
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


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
    assert response.json() == {"version": __version__}
    assert response.headers["cache-control"] == "no-store"

    # A completely fresh client with no session works too.
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        anonymous_response = await anonymous.get("/api/v1/version")
    assert anonymous_response.status_code == 200
    assert anonymous_response.json() == {"version": __version__}
    assert anonymous_response.headers["cache-control"] == "no-store"


async def test_version_rejects_unsupported_methods_with_no_store(client):
    response = await client.post("/api/v1/version")
    assert response.status_code == 405
    assert response.headers["cache-control"] == "no-store"
    assert "error" in response.json()
