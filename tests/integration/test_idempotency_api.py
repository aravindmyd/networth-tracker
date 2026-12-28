"""Integration tests for API Idempotency-Key replay, conflict, and scoping."""

from __future__ import annotations

from httpx import AsyncClient

PASSWORD = "WealthLedger#2026"


async def _register_with_csrf(client: AsyncClient, email: str, household_name: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": household_name,
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_idempotency_key_replay_conflict_and_validation(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client, "idem1@example.com", "Idem Household 1")
    key = "asset-create-001"
    payload = {
        "category": "cash",
        "name": "Emergency Cash",
        "invested_paise": 50_000,
        "current_value_paise": 50_000,
    }

    first = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**headers, "Idempotency-Key": key},
    )
    assert first.status_code == 200, first.text
    assert first.headers.get("Idempotency-Replayed") is None
    asset_id = first.json()["id"]

    # Replay returns exact same asset and sets Idempotency-Replayed: true
    replay = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**headers, "Idempotency-Key": key},
    )
    assert replay.status_code == 200, replay.text
    assert replay.headers.get("Idempotency-Replayed") == "true"
    assert replay.json()["id"] == asset_id

    # Only one asset was actually created
    assets = (await client.get("/api/v1/assets")).json()
    assert len(assets) == 1

    # Reusing the same key with a different body returns 409 Conflict
    conflict = await client.post(
        "/api/v1/assets",
        json={**payload, "name": "Different Name"},
        headers={**headers, "Idempotency-Key": key},
    )
    assert conflict.status_code == 409, conflict.text

    # Invalid key (whitespace / too long) returns 400
    bad = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**headers, "Idempotency-Key": "bad key with spaces"},
    )
    assert bad.status_code == 400

    too_long = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**headers, "Idempotency-Key": "x" * 201},
    )
    assert too_long.status_code == 400

    # Non-2xx responses are not cached under the key
    fail_key = "fail-then-succeed"
    failed = await client.post(
        "/api/v1/assets",
        json={**payload, "category": "nonexistent"},
        headers={**headers, "Idempotency-Key": fail_key},
    )
    assert failed.status_code >= 400
    succeeded = await client.post(
        "/api/v1/assets",
        json={**payload, "name": "Retry After Failure"},
        headers={**headers, "Idempotency-Key": fail_key},
    )
    assert succeeded.status_code == 200, succeeded.text
    assert succeeded.headers.get("Idempotency-Replayed") is None
