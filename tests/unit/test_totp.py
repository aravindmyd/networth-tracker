"""Unit tests for RFC 6238 TOTP and single-use recovery code helpers (#27)."""

from __future__ import annotations

import base64

from wealthtracker.auth.totp import (
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    provisioning_uri,
    totp_code,
    totp_step,
    verify_and_consume_recovery_code,
    verify_totp_code,
)


def test_totp_rfc6238_vector() -> None:
    # RFC 6238 SHA1 test secret: "12345678901234567890"
    secret = base64.b32encode(b"12345678901234567890").decode("ascii")
    # RFC 6238 T=59 -> 8-digit 94287082, 6-digit 287082
    assert totp_code(secret, at=59) == "287082"
    step = verify_totp_code(secret, "287082", at=59)
    assert step == totp_step(59)


def test_totp_window_and_replay_rejection() -> None:
    secret = generate_totp_secret()
    now = 1_700_000_000
    code = totp_code(secret, at=now)
    # Valid within ±1 step clock skew
    step = verify_totp_code(secret, code, at=now + 25, window=1)
    assert step == totp_step(now)
    # Replaying the same step is rejected
    assert verify_totp_code(secret, code, at=now + 25, window=1, last_used_step=step) is None
    # Outside window is rejected
    assert verify_totp_code(secret, code, at=now + 120, window=1) is None


def test_provisioning_uri_format() -> None:
    uri = provisioning_uri("JBSWY3DPEHPK3PXP", "asha@example.com", "Wealth Tracker")
    assert uri.startswith("otpauth://totp/")
    assert "secret=JBSWY3DPEHPK3PXP" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


def test_recovery_codes_single_use() -> None:
    codes = generate_recovery_codes(8)
    assert len(codes) == 8
    hashes = [hash_recovery_code(c) for c in codes]
    # Works case-insensitively without hyphen
    raw = codes[0].replace("-", "").lower()
    remaining = verify_and_consume_recovery_code(raw, hashes)
    assert remaining is not None
    assert len(remaining) == 7
    # Reusing the same code fails
    assert verify_and_consume_recovery_code(codes[0], remaining) is None
    # Wrong code fails
    assert verify_and_consume_recovery_code("ZZZZ-ZZZZ", remaining) is None
