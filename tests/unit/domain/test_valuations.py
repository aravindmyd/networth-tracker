"""Stale-valuation domain rules."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from wealthtracker.domain.valuations import ValuationStatus, valuation_status


def test_valuation_status_boundaries_and_missing_dates():
    today = date(2026, 12, 26)
    threshold = 45
    assert valuation_status(
        category="real_estate",
        status="active",
        valuation_on=None,
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=None, stale=False)
    assert valuation_status(
        category="real_estate",
        status="active",
        valuation_on=today,
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=0, stale=False)
    assert valuation_status(
        category="real_estate",
        status="active",
        valuation_on=today - timedelta(days=threshold),
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=threshold, stale=False)
    assert valuation_status(
        category="real_estate",
        status="active",
        valuation_on=today - timedelta(days=threshold + 1),
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=threshold + 1, stale=True)


def test_valuation_status_exclusions_statuses_and_future_dates():
    today = date(2026, 12, 26)
    old = today - timedelta(days=100)
    threshold = 45
    # Business value comes from the ledger, never a manual valuation date.
    assert valuation_status(
        category="business",
        status="active",
        valuation_on=old,
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=None, stale=False)
    # Inactive assets keep their age but are never flagged stale.
    for status in ("sold", "archived"):
        assert valuation_status(
            category="real_estate",
            status=status,
            valuation_on=old,
            today=today,
            stale_days=threshold,
        ) == ValuationStatus(age_days=100, stale=False)
    # Investment-ledger categories use valuation_on from their latest value update.
    assert valuation_status(
        category="stocks",
        status="active",
        valuation_on=old,
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=100, stale=True)
    # Future-dated valuations clamp to age 0 rather than a negative age.
    assert valuation_status(
        category="other",
        status="active",
        valuation_on=today + timedelta(days=3),
        today=today,
        stale_days=threshold,
    ) == ValuationStatus(age_days=0, stale=False)


def test_valuation_status_rejects_non_positive_threshold():
    with pytest.raises(ValueError, match="stale_days"):
        valuation_status(
            category="other",
            status="active",
            valuation_on=date(2026, 1, 1),
            today=date(2026, 12, 26),
            stale_days=0,
        )
