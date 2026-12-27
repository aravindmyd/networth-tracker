from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from wealthtracker.domain.deposits import (
    DepositValidationError,
    compute_deposit_summary,
    deposit_cash_flows,
    deposit_effective_values,
    deposit_terms_present,
    normalize_deposit_details,
)

TODAY = date(2026, 12, 26)
FD_BASE = {
    "principal_paise": 100_000,
    "annual_rate_pct": "12",
    "start_on": "2025-01-01",
    "tenure_months": 12,
}
RD_BASE = {
    "monthly_installment_paise": 500_000,
    "annual_rate_pct": "7",
    "start_on": "2025-01-15",
    "tenure_months": 12,
}


def test_fd_normalizes_terms_preserves_unrelated_keys_and_defaults_quarterly():
    details = normalize_deposit_details(
        {
            **FD_BASE,
            "annual_rate_pct": "7.2500",
            "tenure_months": "12",
            "asset_class": "debt",
            "custom": {"keep": True},
        },
        category="fd",
        today=TODAY,
    )
    assert details == {
        "principal_paise": 100_000,
        "annual_rate_pct": "7.25",
        "start_on": "2025-01-01",
        "tenure_months": 12,
        "maturity_on": "2026-01-01",
        "compounding_frequency": "quarterly",
        "payout_frequency": "cumulative",
        "asset_class": "debt",
        "custom": {"keep": True},
    }


def test_maturity_date_can_be_supplied_and_clamps_month_end():
    details = normalize_deposit_details(
        {
            "principal_paise": 100_000,
            "annual_rate_pct": 7,
            "start_on": "2025-01-31",
            "maturity_on": "2025-02-28",
        },
        category="fd",
        today=TODAY,
    )
    assert details["tenure_months"] == 1
    assert details["maturity_on"] == "2025-02-28"


def test_matching_maturity_and_tenure_accepted_and_mismatch_rejected():
    matching = normalize_deposit_details(
        {**FD_BASE, "maturity_on": "2026-01-01"}, category="fd", today=TODAY
    )
    assert matching["maturity_on"] == "2026-01-01"
    with pytest.raises(DepositValidationError, match="must equal"):
        normalize_deposit_details(
            {**FD_BASE, "maturity_on": "2026-02-01"}, category="fd", today=TODAY
        )
    with pytest.raises(DepositValidationError, match="whole number of months"):
        normalize_deposit_details(
            {
                "principal_paise": 100_000,
                "annual_rate_pct": 7,
                "start_on": "2025-01-31",
                "maturity_on": "2025-02-27",
            },
            category="fd",
            today=TODAY,
        )


def test_legacy_details_or_blank_terms_stay_manual_mode():
    legacy = {"custom": "x", "asset_class": "debt"}
    assert normalize_deposit_details(legacy, category="fd", today=TODAY) == legacy
    assert deposit_terms_present(legacy) is False
    cleared = normalize_deposit_details(
        {**legacy, "principal_paise": None, "annual_rate_pct": " "},
        category="fd",
        today=TODAY,
    )
    assert cleared == legacy
    assert compute_deposit_summary(legacy, "fd", as_of=TODAY) is None
    assert deposit_effective_values(legacy, "fd", as_of=TODAY) is None


def test_periodic_fd_requires_simple_compounding_and_defaults_to_simple():
    periodic = normalize_deposit_details(
        {
            **FD_BASE,
            "payout_frequency": "periodic",
            "compounding_frequency": None,
        },
        category="fd",
        today=TODAY,
    )
    assert periodic["compounding_frequency"] == "simple"
    assert periodic["payout_frequency"] == "periodic"
    with pytest.raises(DepositValidationError, match="simple"):
        normalize_deposit_details(
            {**FD_BASE, "payout_frequency": "periodic", "compounding_frequency": "quarterly"},
            category="fd",
            today=TODAY,
        )
    with pytest.raises(DepositValidationError, match="cumulative"):
        normalize_deposit_details(
            {**RD_BASE, "payout_frequency": "periodic"}, category="rd", today=TODAY
        )


@pytest.mark.parametrize(
    "value,message",
    [
        (-1, "greater than zero"),
        (0, "greater than zero"),
        (1.5, "integer amount"),
        ("abc", "integer amount"),
        (True, "integer amount"),
        (9_000_000_000_000_001, "must not exceed"),
        (float("inf"), "integer amount"),
    ],
)
def test_fd_amount_bounds(value, message):
    with pytest.raises(DepositValidationError, match=message):
        normalize_deposit_details(
            {**FD_BASE, "principal_paise": value}, category="fd", today=TODAY
        )


@pytest.mark.parametrize(
    "value,message",
    [
        (-0.01, "between 0 and 100"),
        (100.01, "between 0 and 100"),
        (7.12345, "at most 4 decimal"),
        ("abc", "percentage"),
        (True, "between 0 and 100"),
        (float("nan"), "finite"),
    ],
)
def test_rate_validation_and_precision(value, message):
    with pytest.raises(DepositValidationError, match=message):
        normalize_deposit_details(
            {**FD_BASE, "annual_rate_pct": value}, category="fd", today=TODAY
        )
    assert (
        normalize_deposit_details(
            {**FD_BASE, "annual_rate_pct": 0}, category="fd", today=TODAY
        )["annual_rate_pct"]
        == "0"
    )
    assert (
        normalize_deposit_details(
            {**FD_BASE, "annual_rate_pct": "100"}, category="fd", today=TODAY
        )["annual_rate_pct"]
        == "100"
    )


def test_start_date_future_and_tenure_bounds_rejected():
    with pytest.raises(DepositValidationError, match="start_on cannot be in the future"):
        normalize_deposit_details(
            {**FD_BASE, "start_on": "2026-12-27", "tenure_months": 1},
            category="fd",
            today=TODAY,
        )
    for tenure in (0, -1, 601, 1.5, "abc", True):
        with pytest.raises(DepositValidationError):
            normalize_deposit_details(
                {**FD_BASE, "tenure_months": tenure}, category="fd", today=TODAY
            )
    with pytest.raises(DepositValidationError, match="required"):
        normalize_deposit_details(
            {**FD_BASE, "tenure_months": None, "maturity_on": None},
            category="fd",
            today=TODAY,
        )


def test_required_fields_wrong_kind_and_non_object_rejected():
    with pytest.raises(DepositValidationError, match="principal_paise is required"):
        normalize_deposit_details(
            {"annual_rate_pct": 7, "start_on": "2025-01-01", "tenure_months": 12},
            category="fd",
            today=TODAY,
        )
    with pytest.raises(DepositValidationError, match="monthly_installment_paise is required"):
        normalize_deposit_details(
            {"annual_rate_pct": 7, "start_on": "2025-01-01", "tenure_months": 12},
            category="rd",
            today=TODAY,
        )
    with pytest.raises(DepositValidationError, match="only valid for RD"):
        normalize_deposit_details(
            {**FD_BASE, "monthly_installment_paise": 100}, category="fd", today=TODAY
        )
    with pytest.raises(DepositValidationError, match="only valid for FD"):
        normalize_deposit_details(
            {**RD_BASE, "principal_paise": 100}, category="rd", today=TODAY
        )
    with pytest.raises(DepositValidationError, match="JSON object"):
        normalize_deposit_details([], category="fd", today=TODAY)
    with pytest.raises(DepositValidationError, match="maturity_on must be after"):
        normalize_deposit_details(
            {
                "principal_paise": 100,
                "annual_rate_pct": 7,
                "start_on": "2025-02-01",
                "maturity_on": "2025-01-01",
            },
            category="fd",
            today=TODAY,
        )


def test_fd_compounding_formulas_and_maturity_cap():
    expected = {
        "simple": 112_000,
        "annual": 112_000,
        "half_yearly": 112_360,
        "quarterly": 112_551,
        "monthly": 112_683,
    }
    for frequency, maturity in expected.items():
        details = normalize_deposit_details(
            {**FD_BASE, "compounding_frequency": frequency},
            category="fd",
            today=TODAY,
        )
        summary = compute_deposit_summary(details, "fd", as_of=date(2026, 1, 1))
        assert summary is not None
        assert summary["maturity_value_paise"] == maturity, frequency
        assert summary["current_value_paise"] == maturity
        assert summary["invested_paise"] == 100_000
        assert summary["accrued_interest_paise"] == maturity - 100_000
        assert summary["total_interest_paise"] == maturity - 100_000
        assert summary["progress_pct"] == "100.0%"
        assert summary["status"] == "matured"

    quarterly = normalize_deposit_details(FD_BASE, category="fd", today=TODAY)
    mid = compute_deposit_summary(quarterly, "fd", as_of=date(2025, 7, 2))
    assert mid is not None
    assert mid["current_value_paise"] == 106_073
    assert mid["maturity_value_paise"] == 112_551
    assert mid["accrued_interest_paise"] == 6_073
    assert mid["progress_pct"] == "49.9%"
    assert mid["status"] == "active"
    after = compute_deposit_summary(quarterly, "fd", as_of=date(2026, 6, 1))
    assert after is not None and after["current_value_paise"] == 112_551
    before = compute_deposit_summary(quarterly, "fd", as_of=date(2024, 12, 31))
    assert before is not None
    assert before["current_value_paise"] == 100_000
    assert before["progress_pct"] == "0.0%"
    assert before["status"] == "upcoming"


def test_fd_periodic_payout_excludes_paid_interest_from_current_value():
    details = normalize_deposit_details(
        {
            **FD_BASE,
            "payout_frequency": "periodic",
            "compounding_frequency": "simple",
        },
        category="fd",
        today=TODAY,
    )
    summary = compute_deposit_summary(details, "fd", as_of=date(2025, 7, 2))
    assert summary is not None
    assert summary["maturity_value_paise"] == 100_000
    assert summary["current_value_paise"] == 100_000
    assert summary["invested_paise"] == 100_000
    assert summary["accrued_interest_paise"] == 0
    assert summary["total_interest_paise"] == 12_000


def test_fd_act365_leap_year_and_half_up_paise_precision():
    leap = normalize_deposit_details(
        {
            "principal_paise": 100_000,
            "annual_rate_pct": 10,
            "start_on": "2024-01-01",
            "tenure_months": 12,
            "compounding_frequency": "annual",
        },
        category="fd",
        today=TODAY,
    )
    summary = compute_deposit_summary(leap, "fd", as_of=date(2025, 1, 1))
    assert summary is not None
    # 366 actual days / 365 convention.
    assert summary["maturity_value_paise"] == 110_029

    leap_day = normalize_deposit_details(
        {
            "principal_paise": 100_000,
            "annual_rate_pct": 10,
            "start_on": "2024-02-29",
            "tenure_months": 12,
            "compounding_frequency": "annual",
        },
        category="fd",
        today=TODAY,
    )
    assert leap_day["maturity_on"] == "2025-02-28"
    feb = compute_deposit_summary(leap_day, "fd", as_of=date(2025, 2, 28))
    assert feb is not None and feb["maturity_value_paise"] == 110_000

    simple = normalize_deposit_details(
        {
            "principal_paise": 100,
            "annual_rate_pct": 1,
            "start_on": "2025-01-01",
            "tenure_months": 12,
            "compounding_frequency": "simple",
        },
        category="fd",
        today=TODAY,
    )
    # 182 days -> 100.4986 rounds to 100; 183 days -> 100.5014 rounds half-up to 101.
    day182 = compute_deposit_summary(simple, "fd", as_of=date(2025, 7, 2))
    day183 = compute_deposit_summary(simple, "fd", as_of=date(2025, 7, 3))
    assert day182 is not None and day182["current_value_paise"] == 100
    assert day183 is not None and day183["current_value_paise"] == 101


def test_zero_rate_deposit_returns_principal():
    details = normalize_deposit_details(
        {**FD_BASE, "annual_rate_pct": 0}, category="fd", today=TODAY
    )
    summary = compute_deposit_summary(details, "fd", as_of=date(2026, 1, 1))
    assert summary is not None
    assert summary["maturity_value_paise"] == 100_000
    assert summary["current_value_paise"] == 100_000
    assert summary["total_interest_paise"] == 0


def test_rd_quarterly_maturity_accrual_installments_and_status():
    details = normalize_deposit_details(RD_BASE, category="rd", today=TODAY)
    assert details["compounding_frequency"] == "quarterly"
    assert details["payout_frequency"] == "cumulative"
    assert details["maturity_on"] == "2026-01-15"

    mat = compute_deposit_summary(details, "rd", as_of=date(2026, 1, 15))
    assert mat is not None
    assert mat["maturity_value_paise"] == 6_232_004
    assert mat["current_value_paise"] == 6_232_004
    assert mat["invested_paise"] == 6_000_000
    assert mat["total_committed_paise"] == 6_000_000
    assert mat["accrued_interest_paise"] == 232_004
    assert mat["total_interest_paise"] == 232_004
    assert mat["installments_paid"] == 12
    assert mat["installments_total"] == 12
    assert mat["status"] == "matured"

    mid = compute_deposit_summary(details, "rd", as_of=date(2025, 6, 15))
    assert mid is not None
    assert mid["installments_paid"] == 6
    assert mid["invested_paise"] == 3_000_000
    assert mid["current_value_paise"] == 3_043_711
    assert mid["accrued_interest_paise"] == 43_711
    assert mid["progress_pct"] == "41.4%"
    assert mid["status"] == "active"

    start_day = compute_deposit_summary(details, "rd", as_of=date(2025, 1, 15))
    assert start_day is not None
    assert start_day["installments_paid"] == 1
    assert start_day["invested_paise"] == 500_000
    assert start_day["current_value_paise"] == 500_000
    assert start_day["accrued_interest_paise"] == 0

    before = compute_deposit_summary(details, "rd", as_of=date(2025, 1, 14))
    assert before is not None
    assert before["installments_paid"] == 0
    assert before["invested_paise"] == 0
    assert before["current_value_paise"] == 0
    assert before["status"] == "upcoming"
    assert before["progress_pct"] == "0.0%"

    after = compute_deposit_summary(details, "rd", as_of=date(2026, 6, 1))
    assert after is not None
    assert after["current_value_paise"] == 6_232_004
    assert after["installments_paid"] == 12


def test_rd_simple_interest_variant():
    details = normalize_deposit_details(
        {**RD_BASE, "compounding_frequency": "simple"}, category="rd", today=TODAY
    )
    summary = compute_deposit_summary(details, "rd", as_of=date(2026, 1, 15))
    assert summary is not None
    assert summary["maturity_value_paise"] == 6_228_411
    assert summary["total_interest_paise"] == 228_411


def test_deposit_cash_flows_for_xirr():
    fd = normalize_deposit_details(FD_BASE, category="fd", today=TODAY)
    flows = deposit_cash_flows(fd, "fd", as_of=date(2025, 7, 2))
    assert flows == [(date(2025, 1, 1), -100_000), (date(2025, 7, 2), 106_073)]
    matured_flows = deposit_cash_flows(fd, "fd", as_of=date(2026, 6, 1))
    assert matured_flows == [(date(2025, 1, 1), -100_000), (date(2026, 1, 1), 112_551)]

    periodic = normalize_deposit_details(
        {**FD_BASE, "payout_frequency": "periodic"}, category="fd", today=TODAY
    )
    periodic_matured = deposit_cash_flows(periodic, "fd", as_of=date(2026, 6, 1))
    assert periodic_matured == [(date(2025, 1, 1), -100_000), (date(2026, 1, 1), 112_000)]

    rd = normalize_deposit_details(RD_BASE, category="rd", today=TODAY)
    rd_flows = deposit_cash_flows(rd, "rd", as_of=date(2025, 3, 15))
    assert rd_flows is not None
    assert rd_flows[:3] == [
        (date(2025, 1, 15), -500_000),
        (date(2025, 2, 15), -500_000),
        (date(2025, 3, 15), -500_000),
    ]
    assert rd_flows[-1][0] == date(2025, 3, 15)
    assert rd_flows[-1][1] > 0
    assert deposit_cash_flows(rd, "rd", as_of=date(2025, 1, 1)) == []
    assert deposit_cash_flows(legacy := {"custom": 1}, "rd", as_of=TODAY) is None
    assert legacy == {"custom": 1}


def test_maturity_value_overflow_bound_rejected():
    with pytest.raises(DepositValidationError, match="exceeds"):
        normalize_deposit_details(
            {
                "principal_paise": 9_000_000_000_000_000,
                "annual_rate_pct": 100,
                "start_on": "2025-01-01",
                "tenure_months": 600,
                "compounding_frequency": "monthly",
            },
            category="fd",
            today=TODAY,
        )


def test_rate_canonicalization_parser_parity_and_low_years():
    # Canonical decimal output matches frontend parseDepositRatePct (including .5 -> 0.5).
    assert (
        normalize_deposit_details(
            {**FD_BASE, "annual_rate_pct": ".5"}, category="fd", today=TODAY
        )["annual_rate_pct"]
        == "0.5"
    )
    assert (
        normalize_deposit_details(
            {**FD_BASE, "annual_rate_pct": "0007.50"}, category="fd", today=TODAY
        )["annual_rate_pct"]
        == "7.5"
    )
    for invalid in ("1e1", "1E+1", "+7.5", "-0", "1_0", "7.", ".", "5e-1"):
        with pytest.raises(DepositValidationError, match="percentage"):
            normalize_deposit_details(
                {**FD_BASE, "annual_rate_pct": invalid}, category="fd", today=TODAY
            )
    low_year = normalize_deposit_details(
        {
            "principal_paise": 100,
            "annual_rate_pct": 0,
            "start_on": "0099-01-01",
            "tenure_months": 1,
            "compounding_frequency": "simple",
        },
        category="fd",
        today=TODAY,
    )
    assert low_year["start_on"] == "0099-01-01"
    assert low_year["maturity_on"] == "0099-02-01"
    low_leap = normalize_deposit_details(
        {
            "principal_paise": 100,
            "annual_rate_pct": 0,
            "start_on": "0004-01-31",
            "tenure_months": 1,
        },
        category="fd",
        today=TODAY,
    )
    assert low_leap["maturity_on"] == "0004-02-29"


@pytest.mark.parametrize(
    "start_on",
    ["9999-12-31", "9999-01-31", "9998-12-31"],
)
def test_far_future_start_calendar_overflow_is_validation_error(start_on):
    with pytest.raises(DepositValidationError, match="outside the supported calendar range"):
        normalize_deposit_details(
            {
                "principal_paise": 100_000,
                "annual_rate_pct": 7,
                "start_on": start_on,
                "tenure_months": 600,
            },
            category="fd",
            today=TODAY,
        )

    # Supplied maturity_date-only derivation also converts overflow to validation error.
    with pytest.raises(DepositValidationError, match="outside the supported calendar range"):
        normalize_deposit_details(
            {
                "principal_paise": 100_000,
                "annual_rate_pct": 7,
                "start_on": "9999-12-30",
                "maturity_on": "9999-12-31",
            },
            category="fd",
            today=TODAY,
        )


@pytest.mark.parametrize(
    "details",
    [
        {**FD_BASE, "principal_paise": 0},
        {**FD_BASE, "annual_rate_pct": 500},
        {**FD_BASE, "start_on": "9999-12-31", "tenure_months": 1},
        {
            "principal_paise": 9_000_000_000_000_000,
            "annual_rate_pct": 100,
            "start_on": "2025-01-01",
            "tenure_months": 600,
            "payout_frequency": "periodic",
            "compounding_frequency": "simple",
        },
        {
            "principal_paise": 9_000_000_000_000_000,
            "annual_rate_pct": 100,
            "start_on": "2025-01-01",
            "tenure_months": 600,
            "compounding_frequency": "monthly",
        },
    ],
)
def test_shared_overlap_fixture_rejects_invalid_vectors(details):
    with pytest.raises(DepositValidationError):
        normalize_deposit_details(details, category="fd", today=TODAY)


def test_shared_frontend_deposit_vectors_match_domain():
    """Checked-in JSON vectors generated from the Python domain formulas, consumed by Node.

    The fixture lives at tests/fixtures/deposit_vectors.json (588 valid + 14 invalid cases)
    and guarantees server and frontend preview helpers stay in lockstep.
    """
    fixture_path = Path(__file__).resolve().parents[2] / "fixtures" / "deposit_vectors.json"
    data = json.loads(fixture_path.read_text())
    assert data["valid"], "fixture must contain valid vectors"
    assert data["invalid"], "fixture must contain invalid/overflow vectors"
    fixture_today = date.fromisoformat(data["today"])
    for case in data["valid"]:
        normalized = normalize_deposit_details(
            case["details"], category=case["category"], today=fixture_today
        )
        summary = compute_deposit_summary(
            normalized, case["category"], as_of=date.fromisoformat(case["as_of"])
        )
        assert summary == case["summary"], case["name"]
    for case in data["invalid"]:
        with pytest.raises(DepositValidationError):
            normalize_deposit_details(
                case["details"], category=case["category"], today=fixture_today
            )
