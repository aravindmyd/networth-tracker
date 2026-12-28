"""Integration tests for TOTP 2FA enrollment, login gate, replay rejection, and recovery codes (#27)."""

from __future__ import annotations

from httpx import AsyncClient

from wealthtracker.auth.totp import totp_code

PASSWORD = "WealthLedger#2026"


async def _register_with_csrf(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "2FA Test",
            "name": "Asha",
            "email": "twofa@example.com",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_totp_full_lifecycle(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)

    # Initially disabled
    status = (await client.get("/api/v1/auth/2fa")).json()
    assert status == {"enabled": False, "enabled_at": None, "recovery_codes_remaining": 0}

    # Setup returns secret + otpauth URI
    setup = (await client.post("/api/v1/auth/2fa/setup", headers=headers)).json()
    secret = setup["secret"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/")

    # Invalid code rejected on confirm
    bad_confirm = await client.post(
        "/api/v1/auth/2fa/confirm",
        json={"code": "000000"},
        headers=headers,
    )
    assert bad_confirm.status_code == 400

    # Confirm enables 2FA and returns 8 recovery codes
    code_now = totp_code(secret)
    confirmed = await client.post(
        "/api/v1/auth/2fa/confirm",
        json={"code": code_now},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    recovery_codes = confirmed.json()["recovery_codes"]
    assert len(recovery_codes) == 8

    status_on = (await client.get("/api/v1/auth/2fa")).json()
    assert status_on["enabled"] is True
    assert status_on["recovery_codes_remaining"] == 8

    # Login without 2FA code returns 401 with X-2FA-Required header
    no_code = await client.post(
        "/api/v1/auth/login",
        json={"email": "twofa@example.com", "password": PASSWORD},
    )
    assert no_code.status_code == 401
    assert no_code.headers.get("X-2FA-Required") == "true"

    # Replaying the exact code used during confirm is rejected
    replay = await client.post(
        "/api/v1/auth/login",
        json={"email": "twofa@example.com", "password": PASSWORD, "totp_code": code_now},
    )
    assert replay.status_code == 401

    # Single-use recovery code works once, then fails
    rc_ok = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "twofa@example.com",
            "password": PASSWORD,
            "totp_code": recovery_codes[0],
        },
    )
    assert rc_ok.status_code == 200, rc_ok.text
    rc_reuse = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "twofa@example.com",
            "password": PASSWORD,
            "totp_code": recovery_codes[0],
        },
    )
    assert rc_reuse.status_code == 401

    # Remaining recovery code count decremented to 7
    status_after_rc = (await client.get("/api/v1/auth/2fa")).json()
    assert status_after_rc["recovery_codes_remaining"] == 7

    # Disable using another recovery code restores password-only login
    headers2 = {"X-CSRF-Token": client.cookies["wt_csrf"]}
    disabled = await client.post(
        "/api/v1/auth/2fa/disable",
        json={"code": recovery_codes[1]},
        headers=headers2,
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json() == {"disabled": True}

    normal_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "twofa@example.com", "password": PASSWORD},
    )
    assert normal_login.status_code == 200, normal_login.text
