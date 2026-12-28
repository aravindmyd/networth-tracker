"""Unit tests for credit card billing-cycle, bill-split, utilization, and encryption helpers."""

from __future__ import annotations

from datetime import date

import pytest
from cryptography.fernet import InvalidToken

from wealthtracker.auth.secrets import decrypt_statement_password, encrypt_statement_password
from wealthtracker.domain.credit_cards import (
    clamp_day,
    compute_due_date,
    compute_own_pocket_paise,
    compute_utilization_pct,
)


def test_clamp_day_leap_and_non_leap() -> None:
    assert clamp_day(2024, 2, 31) == date(2024, 2, 29)
    assert clamp_day(2026, 2, 31) == date(2026, 2, 28)
    assert clamp_day(2026, 4, 31) == date(2026, 4, 30)
    assert clamp_day(2026, 12, 15) == date(2026, 12, 15)


def test_compute_due_date_rollover_and_validation() -> None:
    assert compute_due_date("2026-12", due_day=10, statement_day=20) == date(2027, 1, 10)
    assert compute_due_date("2026-01", due_day=31, statement_day=31) == date(2026, 2, 28)
    assert compute_due_date("2026-05", due_day=25, statement_day=5) == date(2026, 5, 25)
    assert compute_due_date("2026-02", due_day=30) == date(2026, 2, 28)
    with pytest.raises(ValueError):
        compute_due_date("2026-13", due_day=10)
    with pytest.raises(ValueError):
        compute_due_date("2026-05", due_day=32)
    with pytest.raises(ValueError):
        compute_due_date("2026-05", due_day=10, statement_day=0)


def test_compute_own_pocket_paise() -> None:
    assert compute_own_pocket_paise(100_000, [25_000, 15_000]) == 60_000
    assert compute_own_pocket_paise(0, []) == 0
    with pytest.raises(ValueError):
        compute_own_pocket_paise(-1, [])
    with pytest.raises(ValueError):
        compute_own_pocket_paise(100_000, [-1])
    with pytest.raises(ValueError):
        compute_own_pocket_paise(100_000, [60_000, 50_000])


def test_compute_utilization_pct() -> None:
    assert compute_utilization_pct(50_000, None) is None
    assert compute_utilization_pct(50_000, 0) is None
    assert compute_utilization_pct(-5_000, 100_000) == 0.0
    assert compute_utilization_pct(25_000, 100_000) == 25.0
    assert compute_utilization_pct(125_000, 100_000) == 125.0


def test_statement_password_encrypt_decrypt_and_guards() -> None:
    key = "household-secret-key-alpha"
    token = encrypt_statement_password("SAMPLE-PASS-1234", key)
    assert token != "SAMPLE-PASS-1234"
    assert decrypt_statement_password(token, key) == "SAMPLE-PASS-1234"

    with pytest.raises(InvalidToken):
        decrypt_statement_password(token, "wrong-secret-key-beta")

    for bad_key in ("", "   "):
        with pytest.raises(ValueError):
            encrypt_statement_password("SAMPLE-PASS-1234", bad_key)
        with pytest.raises(ValueError):
            decrypt_statement_password(token, bad_key)
