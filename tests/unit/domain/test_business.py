from datetime import date

import pytest

from wealthtracker.domain.business import BusinessEntry, member_balances, summarize_business
from wealthtracker.domain.returns import xirr


def test_xirr_one_year_ten_percent():
    rate = xirr([(date(2026, 1, 1), -100_000), (date(2027, 1, 1), 110_000)])
    assert rate == pytest.approx(0.10, abs=1e-4)


def test_xirr_same_day_flows():
    assert xirr([(date(2026, 1, 1), -100), (date(2026, 1, 1), 100)]) == 0.0
    assert xirr([(date(2026, 1, 1), -100), (date(2026, 1, 1), 90)]) is None


def test_xirr_no_sign_change_or_empty():
    assert xirr([]) is None
    assert xirr([(date(2026, 1, 1), -100), (date(2026, 2, 1), -50)]) is None
    assert xirr([(date(2026, 1, 1), 100), (date(2026, 2, 1), 50)]) is None


def _entries() -> list[BusinessEntry]:
    return [
        BusinessEntry("investment", "Asha", date(2026, 1, 10), 100_000_000),
        BusinessEntry("investment", "Priya", date(2026, 2, 10), 100_000_000),
        BusinessEntry("profit", "Asha", date(2026, 6, 30), 20_000_000, 12_000_000),
        BusinessEntry("profit", "Priya", date(2026, 6, 30), 20_000_000, 0),
        BusinessEntry("capital_withdrawal", "Asha", date(2026, 10, 15), 30_000_000),
    ]


def test_member_balances():
    assert member_balances(_entries()) == {"asha": 82_000_000, "priya": 100_000_000}


def test_summarize_business_totals_members_and_months():
    summary = summarize_business(_entries(), date(2026, 12, 25))

    assert summary["total_invested_paise"] == 200_000_000
    assert summary["total_profit_paise"] == 40_000_000
    assert summary["total_reinvested_paise"] == 12_000_000
    assert summary["total_profit_taken_paise"] == 28_000_000
    assert summary["total_withdrawn_paise"] == 30_000_000
    assert summary["capital_balance_paise"] == 182_000_000
    assert summary["simple_return_pct"] == "20.0%"
    assert summary["xirr_pct"] is not None
    assert summary["xirr_pct"].endswith("%")

    members = {row["owner"]: row for row in summary["by_owner"]}
    asha = members["Asha"]
    assert (
        asha["invested_paise"],
        asha["profit_paise"],
        asha["reinvested_paise"],
        asha["profit_taken_paise"],
        asha["withdrawn_paise"],
        asha["capital_balance_paise"],
    ) == (100_000_000, 20_000_000, 12_000_000, 8_000_000, 30_000_000, 82_000_000)
    assert asha["simple_return_pct"] == "20.0%"
    assert asha["xirr_pct"] is not None

    priya = members["Priya"]
    assert (
        priya["invested_paise"],
        priya["profit_paise"],
        priya["reinvested_paise"],
        priya["profit_taken_paise"],
        priya["withdrawn_paise"],
        priya["capital_balance_paise"],
    ) == (100_000_000, 20_000_000, 0, 20_000_000, 0, 100_000_000)
    assert priya["simple_return_pct"] == "20.0%"

    months = {row["month"]: row for row in summary["monthly"]}
    assert list(months) == ["2026-01", "2026-02", "2026-06", "2026-10"]
    assert months["2026-01"] == {
        "month": "2026-01",
        "opening_capital_paise": 0,
        "invested_paise": 100_000_000,
        "profit_paise": 0,
        "reinvested_paise": 0,
        "profit_taken_paise": 0,
        "withdrawn_paise": 0,
        "closing_capital_paise": 100_000_000,
        "return_pct": None,
    }
    assert months["2026-02"]["opening_capital_paise"] == 100_000_000
    assert months["2026-02"]["closing_capital_paise"] == 200_000_000
    assert months["2026-02"]["return_pct"] == "0.0%"
    assert months["2026-06"] == {
        "month": "2026-06",
        "opening_capital_paise": 200_000_000,
        "invested_paise": 0,
        "profit_paise": 40_000_000,
        "reinvested_paise": 12_000_000,
        "profit_taken_paise": 28_000_000,
        "withdrawn_paise": 0,
        "closing_capital_paise": 212_000_000,
        "return_pct": "20.0%",
    }
    assert months["2026-10"] == {
        "month": "2026-10",
        "opening_capital_paise": 212_000_000,
        "invested_paise": 0,
        "profit_paise": 0,
        "reinvested_paise": 0,
        "profit_taken_paise": 0,
        "withdrawn_paise": 30_000_000,
        "closing_capital_paise": 182_000_000,
        "return_pct": "0.0%",
    }
