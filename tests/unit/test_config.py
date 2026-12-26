"""Application settings parsing and validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from wealthtracker.config import Settings


@pytest.fixture(autouse=True)
def _clear_stale_setting(monkeypatch):
    monkeypatch.delenv("WT_STALE_VALUATION_DAYS", raising=False)


def test_stale_valuation_days_default():
    assert Settings(_env_file=None).stale_valuation_days == 45


def test_stale_valuation_days_reads_environment(monkeypatch):
    monkeypatch.setenv("WT_STALE_VALUATION_DAYS", "30")
    assert Settings(_env_file=None).stale_valuation_days == 30


@pytest.mark.parametrize("value", [1, 45, 3650])
def test_stale_valuation_days_accepts_bounds(value):
    assert Settings(_env_file=None, stale_valuation_days=value).stale_valuation_days == value


@pytest.mark.parametrize("value", [0, -1, 3651, "abc", "4.5", "", "   "])
def test_stale_valuation_days_rejects_invalid_or_blank(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, stale_valuation_days=value)
