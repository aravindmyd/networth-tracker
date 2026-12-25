from datetime import date

import pytest

from wealthtracker.domain.investments import (
    KIND_INVESTMENT,
    KIND_REDEMPTION,
    KIND_VALUE_UPDATE,
    InvestmentEntry,
    replay,
    summarize_investment,
)


def test_replay_and_summary_with_growth_and_partial_redemption():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 10), 10_000_000),
        InvestmentEntry(KIND_INVESTMENT, date(2026, 2, 10), 5_000_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 30), 18_000_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 10, 15), 6_000_000),
    ]
    summary = summarize_investment(entries, date(2026, 12, 25))
    rows = summary.pop("rows")
    replayed = [
        (r.kind, r.amount_delta_paise, r.invested_after_paise, r.value_after_paise, r.realised_gain_paise)
        for r in rows
    ]
    assert replayed == [
        (KIND_INVESTMENT, 10_000_000, 10_000_000, 10_000_000, 0),
        (KIND_INVESTMENT, 5_000_000, 15_000_000, 15_000_000, 0),
        (KIND_VALUE_UPDATE, 3_000_000, 15_000_000, 18_000_000, 0),
        # cost removed = 15,000,000 * 6,000,000 / 18,000,000 = 5,000,000
        (KIND_REDEMPTION, -6_000_000, 10_000_000, 12_000_000, 1_000_000),
    ]
    assert summary["total_contributions_paise"] == 15_000_000
    assert summary["total_redemptions_paise"] == 6_000_000
    assert summary["total_realised_gain_paise"] == 1_000_000
    assert summary["invested_paise"] == 10_000_000
    assert summary["current_value_paise"] == 12_000_000
    assert summary["gain_paise"] == 3_000_000
    assert summary["simple_return_pct"] == "20.0%"
    assert summary["xirr_pct"] is not None and summary["xirr_pct"].endswith("%")


def test_value_update_loss_and_rounding_of_cost_basis():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000),
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 2), 10_000),
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 3), 10_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 2, 1), 20_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 3, 1), 10_000),
    ]
    summary = summarize_investment(entries, date(2026, 12, 25))
    rows = summary["rows"]
    assert rows[-1].invested_after_paise == 15_000  # cost removed = 30,000 * 10,000 / 20,000
    assert rows[-1].value_after_paise == 10_000
    assert rows[-1].realised_gain_paise == -5_000
    assert summary["gain_paise"] == -10_000
    assert summary["simple_return_pct"] == "-33.3%"


def test_full_redemption_clears_cost_and_value():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 15_000_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 12, 1), 15_000_000),
    ]
    summary = summarize_investment(entries, date(2026, 12, 25))
    assert summary["invested_paise"] == 0
    assert summary["current_value_paise"] == 0
    assert summary["total_realised_gain_paise"] == 5_000_000
    assert summary["gain_paise"] == 5_000_000
    assert summary["simple_return_pct"] == "50.0%"


def test_value_update_without_contribution_has_no_xirr():
    entries = [InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 1, 1), 5_000_000)]
    summary = summarize_investment(entries, date(2026, 12, 25))
    assert summary["current_value_paise"] == 5_000_000
    assert summary["simple_return_pct"] is None
    assert summary["xirr_pct"] is None


def test_xirr_ten_percent_one_year():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 11_000_000),
    ]
    summary = summarize_investment(entries, date(2027, 1, 1))
    assert summary["xirr_pct"] == "10.0%"


def test_redemption_cannot_exceed_available_value():
    with pytest.raises(ValueError, match="redemption of ₹15,000 exceeds the account value of ₹10,000"):
        replay(
            [
                InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 1_000_000),
                InvestmentEntry(KIND_REDEMPTION, date(2026, 2, 1), 1_500_000),
            ]
        )
    with pytest.raises(ValueError, match="exceeds the account value"):
        replay(
            [
                InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 1_000_000),
                InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 2, 1), 800_000),
                InvestmentEntry(KIND_REDEMPTION, date(2026, 3, 1), 900_000),
            ]
        )


def test_invalid_kinds_and_amounts():
    with pytest.raises(ValueError, match="must be positive"):
        replay([InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 0)])
    with pytest.raises(ValueError, match="must be positive"):
        replay([InvestmentEntry(KIND_REDEMPTION, date(2026, 1, 1), -5)])
    with pytest.raises(ValueError, match="cannot be negative"):
        replay([InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 1, 1), -1)])
    with pytest.raises(ValueError, match="unknown investment entry kind"):
        replay([InvestmentEntry("something", date(2026, 1, 1), 100)])
