"""Unit tests for goal progress helpers (months left, progress rounding, pct scaling)."""

from __future__ import annotations

from datetime import date

import pytest

from wealthtracker.services.goals import _months_left, _pct_scale, _progress_pct

TODAY = date(2026, 12, 28)


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        (date(2026, 12, 28), 0),
        (date(2026, 11, 30), 0),
        (date(2027, 1, 15), 1),
        (date(2027, 1, 28), 1),
        (date(2027, 1, 29), 2),
        (date(2026, 12, 31), 1),
        (date(2027, 6, 15), 6),
    ],
)
def test_months_left_follows_design_rules(target: date, expected: int) -> None:
    assert _months_left(target, TODAY) == expected


def test_progress_pct_rounds_half_up_to_one_decimal() -> None:
    assert _progress_pct(1, 3) == 33.3
    assert _progress_pct(5_000_000, 4_000_000) == 125.0
    assert _progress_pct(0, 1_000) == 0.0


def test_pct_scale_rounds_to_nearest_paisa() -> None:
    assert _pct_scale(1_000_001, 50) == 500_001
    assert _pct_scale(333, 33) == 110
    assert _pct_scale(999, 100) == 999
