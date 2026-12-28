"""Unit tests for credit card domain helpers and statement password encryption."""

from datetime import date

import pytest
from cryptography.fernet import InvalidToken

from wealthtracker.auth.secrets import (
    decrypt_statement_password,
    encrypt_statement_password,
)
from wealthtracker.domain.credit_cards import (
    clamp_day,
    compute_due_date,
    compute_own_pocket_paise,
    compute_utilization_pct,
)


def test_clamp_day_regular_and_month_end():
    assert clamp_day(2026, 4, 31) == date(2026, 4, 30)
    assert clamp_day(2026, 1, 31) == date(2026, 1, 31)
    assert clamp_day(2026, 6, 15) == date(2026, 6, 15)


def test_clamp_day_february_leap_and_non_leap():
    assert clamp_day(2024, 2, 31) == date(2024, 2, 29)
    assert clamp_day(2024, 2, 29) == date(2024, 2, 29)
    assert clamp_day(2025, 2, 31) == date(2025, 2, 28)
    assert clamp_day(2025, 2, 29) == date(2025, 2, 28)


def test_clamp_day_invalid():
    with pytest.raises(ValueError):
        clamp_day(2026, 0, 10)
    with pytest.raises(ValueError):
        clamp_day(2026, 13, 10)
    with pytest.raises(ValueError):
        clamp_day(2026, 1, 0)
    with pytest.raises(ValueError):
        clamp_day(2026, 1, 32)


def test_compute_due_date_same_month_and_rollover():
    assert compute_due_date("2026-05", due_day=25, statement_day=5) == date(2026, 5, 25)
    assert compute_due_date("2026-05", due_day=5, statement_day=20) == date(2026, 6, 5)
    assert compute_due_date("2026-05", due_day=15, statement_day=15) == date(2026, 6, 15)
    assert compute_due_date("2026-12", due_day=5, statement_day=20) == date(2027, 1, 5)
    assert compute_due_date("2025-01", due_day=31, statement_day=31) == date(2025, 2, 28)
    assert compute_due_date("2024-01", due_day=31, statement_day=31) == date(2024, 2, 29)
    assert compute_due_date("2026-04", due_day=31) == date(2026, 4, 30)


def test_compute_due_date_invalid_format():
    with pytest.raises(ValueError):
        compute_due_date("2026-5", due_day=10)
    with pytest.raises(ValueError):
        compute_due_date("2026-13", due_day=10)


def test_compute_own_pocket_paise():
    assert compute_own_pocket_paise(100_000, []) == 100_000
    assert compute_own_pocket_paise(100_000, [25_000, 30_000]) == 45_000
    assert compute_own_pocket_paise(100_000, [100_000]) == 0

    with pytest.raises(ValueError):
        compute_own_pocket_paise(100_000, [-1])
    with pytest.raises(ValueError):
        compute_own_pocket_paise(100_000, [60_000, 50_000])


def test_compute_utilization_pct():
    assert compute_utilization_pct(25_000, 100_000) == 25.0
    assert compute_utilization_pct(33_333, 100_000) == 33.33
    assert compute_utilization_pct(0, 100_000) == 0.0
    assert compute_utilization_pct(10_000, None) is None
    assert compute_utilization_pct(10_000, 0) is None
    assert compute_utilization_pct(10_000, -500) is None


def test_statement_password_encrypt_decrypt_roundtrip_and_wrong_key():
    plaintext = "SAMPLE-PASS-1234"
    secret = "household-secret-key-alpha"
    token = encrypt_statement_password(plaintext, secret)
    assert token != plaintext
    assert decrypt_statement_password(token, secret) == plaintext

    with pytest.raises(InvalidToken):
        decrypt_statement_password(token, "wrong-secret-key-beta")
