from datetime import date
from decimal import Decimal

import pytest

from wealthtracker.domain.investments import (
    KIND_INVESTMENT,
    KIND_REDEMPTION,
    KIND_VALUE_UPDATE,
    InvestmentEntry,
    allocate_by_shares,
    format_share_pct,
    parse_member_shares,
    replay,
    summarize_investment,
    summarize_member_investments,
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


def _by_owner(members):
    return {member["owner"]: member for member in members}


def test_member_ledgers_fifty_fifty_reconcile_and_xirr():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 10), 10_000_000),
        InvestmentEntry(KIND_INVESTMENT, date(2026, 2, 10), 5_000_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 30), 18_000_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 10, 15), 6_000_000),
    ]
    household = summarize_investment(entries, date(2026, 12, 25))
    shares = parse_member_shares({"Jothika": 50, "Aravindh": 50})
    assert [name for name, _ in shares] == ["Aravindh", "Jothika"]
    members = _by_owner(summarize_member_investments(entries, shares, date(2026, 12, 25)))

    aravindh = members["Aravindh"]
    jothika = members["Jothika"]
    assert aravindh["share_pct"] == "50.0%"
    assert jothika["share_pct"] == "50.0%"
    assert aravindh["total_contributions_paise"] == 7_500_000
    assert jothika["total_contributions_paise"] == 7_500_000
    assert aravindh["total_redemptions_paise"] == 3_000_000
    assert jothika["total_redemptions_paise"] == 3_000_000
    assert aravindh["total_realised_gain_paise"] == 500_000
    assert jothika["total_realised_gain_paise"] == 500_000
    assert aravindh["invested_paise"] == 5_000_000
    assert jothika["invested_paise"] == 5_000_000
    assert aravindh["current_value_paise"] == 6_000_000
    assert jothika["current_value_paise"] == 6_000_000
    assert aravindh["gain_paise"] == 1_500_000
    assert jothika["gain_paise"] == 1_500_000
    assert aravindh["simple_return_pct"] == "20.0%"
    assert jothika["simple_return_pct"] == "20.0%"
    assert aravindh["xirr_pct"] == household["xirr_pct"]
    assert jothika["xirr_pct"] == household["xirr_pct"]
    assert aravindh["xirr_covered"] is True
    assert aravindh["xirr_cash_flow_count"] == 4

    # Every member total reconciles exactly to the household ledger.
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
    ):
        assert (
            aravindh[key] + jothika[key] == household[key]
        ), key

    rows = aravindh["transactions"]
    assert [row["kind"] for row in rows] == [
        KIND_INVESTMENT,
        KIND_INVESTMENT,
        KIND_VALUE_UPDATE,
        KIND_REDEMPTION,
    ]
    assert [row["value_after_paise"] for row in rows] == [
        5_000_000,
        7_500_000,
        9_000_000,
        6_000_000,
    ]
    assert rows[-1]["amount_paise"] == 3_000_000
    assert rows[-1]["amount_delta_paise"] == -3_000_000
    assert rows[-1]["realised_gain_paise"] == 500_000


def test_member_ledgers_three_owner_rounding_reconciles_without_drift():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_001),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 15_005),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 10, 1), 7_003),
    ]
    household = summarize_investment(entries, date(2027, 1, 1))
    shares = parse_member_shares({"Chitra": 34, "Asha": 33, "Ben": 33})
    members = summarize_member_investments(entries, shares, date(2027, 1, 1))
    by_owner = _by_owner(members)
    # Deterministic largest-remainder pennies: sorted owners Asha, Ben, Chitra.
    assert by_owner["Asha"]["total_contributions_paise"] == 3_300
    assert by_owner["Ben"]["total_contributions_paise"] == 3_300
    assert by_owner["Chitra"]["total_contributions_paise"] == 3_401
    assert by_owner["Asha"]["total_redemptions_paise"] == 2_311
    assert by_owner["Ben"]["total_redemptions_paise"] == 2_311
    assert by_owner["Chitra"]["total_redemptions_paise"] == 2_381

    for member in members:
        assert member["current_value_paise"] >= 0
        assert member["invested_paise"] >= 0
        assert member["total_realised_gain_paise"] == sum(
            row["realised_gain_paise"] for row in member["transactions"]
        )
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
    ):
        assert sum(member[key] for member in members) == household[key], key


def test_member_redemption_is_capped_so_no_member_balance_goes_negative():
    # With 1/3/96 shares, allocating 51 paise gives the 1% owner 0 paise; a naive
    # largest-remainder allocation of a 40-paise redemption would give them 1 paise.
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 51),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 2, 1), 40),
    ]
    shares = parse_member_shares({"Chitra": 96, "Asha": 1, "Ben": 3})
    members = _by_owner(summarize_member_investments(entries, shares, date(2026, 12, 25)))
    assert members["Asha"]["current_value_paise"] == 0
    assert members["Asha"]["total_redemptions_paise"] == 0
    assert sum(m["current_value_paise"] for m in members.values()) == 11
    assert sum(m["total_redemptions_paise"] for m in members.values()) == 40
    for member in members.values():
        assert member["current_value_paise"] >= 0
        for row in member["transactions"]:
            assert row["value_after_paise"] >= 0


def test_member_value_update_loss_is_allocated_without_negative_balances():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 7_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 9, 1), 0),
    ]
    household = summarize_investment(entries, date(2026, 12, 25))
    shares = parse_member_shares({"Aravindh": 60, "Jothika": 40})
    members = summarize_member_investments(entries, shares, date(2026, 12, 25))
    _by_owner(members)
    assert household["current_value_paise"] == 0
    assert household["gain_paise"] == -10_000
    assert all(member["current_value_paise"] == 0 for member in members)
    assert sum(member["current_value_paise"] for member in members) == 0
    assert sum(member["gain_paise"] for member in members) == household["gain_paise"]
    # Value updates do not change cost basis.
    assert all(member["invested_paise"] > 0 for member in members)
    # Loss then total loss leaves only outflows, so no XIRR solution exists.
    assert all(member["xirr_pct"] is None for member in members)
    assert all(member["xirr_covered"] is False for member in members)


def test_member_ledgers_handle_zero_value_update_only_and_unassigned():
    only_value = [InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 1, 1), 5_000_000)]
    shares = parse_member_shares({"Aravindh": 50, "Jothika": 50})
    members = _by_owner(
        summarize_member_investments(only_value, shares, date(2026, 12, 25))
    )
    for member in members.values():
        assert member["current_value_paise"] == 2_500_000
        assert member["total_contributions_paise"] == 0
        assert member["simple_return_pct"] is None
        assert member["xirr_pct"] is None
        assert member["xirr_covered"] is False
        assert member["xirr_cash_flow_count"] == 1

    assert parse_member_shares({}) == []
    assert parse_member_shares({"Ghost": 0, "Bad": -1, "Maybe": True, "Blank": ""}) == []
    assert summarize_member_investments(only_value, [], date(2026, 12, 25)) == []


def test_member_shares_rounding_ties_and_legacy_partial_or_over_allocations():
    # Penny ties go to the alphabetically earlier canonical owner (case-insensitive sort).
    shares = parse_member_shares({"zeta": 50, "Alpha": 50})
    assert [name for name, _ in shares] == ["Alpha", "zeta"]
    assert allocate_by_shares(1, shares) == {"Alpha": 1, "zeta": 0}

    # Legacy partial allocation: only the allocated share is attributed.
    partial = [("A", Decimal(50)), ("B", Decimal(25))]
    assert allocate_by_shares(101, partial) == {"A": 51, "B": 25}
    assert sum(allocate_by_shares(101, partial).values()) == 76

    # Legacy fractional shares are kept, and over-100 totals are normalised so total flows
    # never exceed the household amount.
    fractional = parse_member_shares({"A": 12.5, "B": 33.333})
    assert [share for _, share in fractional] == [Decimal("12.5"), Decimal("33.333")]
    over = [("A", Decimal(60)), ("B", Decimal(60))]
    assert sum(allocate_by_shares(100, over).values()) == 100

    # Partial member flows stay proportionally below the household ledger and never negative.
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 12_000),
    ]
    household = summarize_investment(entries, date(2026, 12, 25))
    members = summarize_member_investments(entries, partial, date(2026, 12, 25))
    assert sum(m["current_value_paise"] for m in members) == 9_000
    assert sum(m["current_value_paise"] for m in members) < household["current_value_paise"]
    assert all(m["current_value_paise"] >= 0 for m in members)


def test_partial_split_redemption_cost_basis_is_scaled_to_allocated_share():
    # 10% legacy allocation: household contributes 100 then redeems 40 at no gain
    # (household cost removed 40, household invested/value 60). Member A owns only 10%,
    # so its contribution is 10, redemption 4 and cost removed must also scale to 4.
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 100),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 6, 1), 40),
    ]
    household = summarize_investment(entries, date(2026, 12, 25))
    assert household["total_realised_gain_paise"] == 0
    members = _by_owner(
        summarize_member_investments(
            entries, parse_member_shares({"A": 10}), date(2026, 12, 25)
        )
    )
    member = members["A"]
    assert member["total_contributions_paise"] == 10
    assert member["total_redemptions_paise"] == 4
    assert member["invested_paise"] == 6
    assert member["current_value_paise"] == 6
    assert member["total_realised_gain_paise"] == 0
    assert member["gain_paise"] == 0
    assert member["transactions"][-1]["realised_gain_paise"] == 0
    assert member["transactions"][-1]["invested_after_paise"] == 6
    assert member["transactions"][-1]["value_after_paise"] == 6

    # 50%+25%=75% legacy split: flows and cost removal both scale to 75%.
    two = _by_owner(
        summarize_member_investments(
            entries,
            parse_member_shares({"A": 50, "B": 25}),
            date(2026, 12, 25),
        )
    )
    assert two["A"]["total_contributions_paise"] == 50
    assert two["B"]["total_contributions_paise"] == 25
    assert two["A"]["total_redemptions_paise"] == 20
    assert two["B"]["total_redemptions_paise"] == 10
    assert two["A"]["invested_paise"] == 30
    assert two["B"]["invested_paise"] == 15
    assert two["A"]["total_realised_gain_paise"] == 0
    assert two["B"]["total_realised_gain_paise"] == 0
    assert two["A"]["current_value_paise"] == 30
    assert two["B"]["current_value_paise"] == 15
    assert sum(m["current_value_paise"] for m in two.values()) == 45


def test_fractional_partial_split_scales_redemption_cost_basis_and_formats_shares():
    # Three owners at 33.33% each (99.99% total): partial flows attribute 99.99%,
    # scaled cost removal keeps realised gain proportional/zero in the no-gain case.
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 6, 1), 4_000),
    ]
    shares = parse_member_shares({"A": 33.33, "B": 33.33, "C": 33.33})
    members = summarize_member_investments(entries, shares, date(2026, 12, 25))
    by_owner = _by_owner(members)
    assert [m["share_pct"] for m in members] == ["33.33%", "33.33%", "33.33%"]
    assert sum(m["total_contributions_paise"] for m in members) == 9_999
    assert sum(m["total_redemptions_paise"] for m in members) == 4_000
    assert sum(m["invested_paise"] for m in members) == 5_999
    assert sum(m["current_value_paise"] for m in members) == 5_999
    assert sum(m["total_realised_gain_paise"] for m in members) == 0
    for member in members:
        assert member["total_realised_gain_paise"] == 0
        assert member["invested_paise"] >= 0
        assert member["current_value_paise"] >= 0
    # Contributions are exact at 33.33% each; pending redemption pennies sort to owner A.
    assert by_owner["A"]["total_contributions_paise"] == 3_333
    assert by_owner["B"]["total_contributions_paise"] == 3_333
    assert by_owner["C"]["total_contributions_paise"] == 3_333
    assert by_owner["A"]["total_redemptions_paise"] == 1_334
    assert by_owner["B"]["total_redemptions_paise"] == 1_333
    assert by_owner["C"]["total_redemptions_paise"] == 1_333
    assert [m["invested_paise"] for m in members] == [1_999, 2_000, 2_000]


def test_format_share_pct_preserves_fractional_remainders_and_boundaries():
    assert format_share_pct(Decimal("100")) == "100.0%"
    assert format_share_pct(Decimal("0")) == "0.0%"
    assert format_share_pct(Decimal("50.5")) == "50.5%"
    assert format_share_pct(Decimal("99.99")) == "99.99%"
    assert format_share_pct(Decimal("0.01")) == "0.01%"
    assert format_share_pct(Decimal("100.04")) == "100.04%"
    assert format_share_pct(Decimal("99.9999")) == "99.9999%"
    assert format_share_pct(Decimal("0.0004")) == "0.0004%"


def test_member_redemption_with_embedded_loss_and_negative_realised_gain():
    # Household contributes 10,000, loses half in a value update to 5,000, then redeems
    # 2,000 -> cost removed 4,000, realised loss -2,000 (cost removed > redemption).
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 7, 1), 5_000),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 10, 1), 2_000),
    ]
    household = summarize_investment(entries, date(2026, 12, 25))
    assert household["total_realised_gain_paise"] == -2_000
    assert household["invested_paise"] == 6_000
    assert household["current_value_paise"] == 3_000
    shares = parse_member_shares({"Aravindh": 50, "Jothika": 50})
    members = _by_owner(summarize_member_investments(entries, shares, date(2026, 12, 25)))
    for member in members.values():
        assert member["total_contributions_paise"] == 5_000
        assert member["total_redemptions_paise"] == 1_000
        assert member["total_realised_gain_paise"] == -1_000
        assert member["invested_paise"] == 3_000
        assert member["current_value_paise"] == 1_500
        assert member["gain_paise"] == -2_500
        assert member["simple_return_pct"] == "-50.0%"
        redemption_row = member["transactions"][-1]
        assert redemption_row["amount_paise"] == 1_000
        assert redemption_row["realised_gain_paise"] == -1_000
        assert redemption_row["invested_after_paise"] == 3_000
        assert redemption_row["value_after_paise"] == 1_500
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
    ):
        assert sum(m[key] for m in members.values()) == household[key], key


def test_member_negative_xirr_is_reported_not_hidden():
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 10_000_000),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 7, 1), 5_000_000),
    ]
    shares = parse_member_shares({"Aravindh": 50, "Jothika": 50})
    members = summarize_member_investments(entries, shares, date(2027, 1, 1))
    for member in members:
        assert member["xirr_pct"] == "-50.0%"
        assert member["xirr_covered"] is True
        assert member["xirr_cash_flow_count"] == 2
        assert member["current_value_paise"] == 2_500_000


def test_member_ledgers_seven_owners_reconcile_with_large_rounding_sequences():
    names = [f"Owner {index}" for index in range(1, 8)]
    allocations = {
        names[0]: 14,
        names[1]: 14,
        names[2]: 14,
        names[3]: 14,
        names[4]: 14,
        names[5]: 15,
        names[6]: 15,
    }
    entries = [
        InvestmentEntry(KIND_INVESTMENT, date(2026, 1, 1), 1_000_001),
        InvestmentEntry(KIND_INVESTMENT, date(2026, 2, 1), 333_333),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 6, 1), 1_777_777),
        InvestmentEntry(KIND_REDEMPTION, date(2026, 9, 1), 444_445),
        InvestmentEntry(KIND_VALUE_UPDATE, date(2026, 11, 1), 1_111_111),
    ]
    household = summarize_investment(entries, date(2027, 1, 1))
    shares = parse_member_shares(allocations)
    members = summarize_member_investments(entries, shares, date(2027, 1, 1))
    assert len(members) == 7
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
    ):
        assert sum(member[key] for member in members) == household[key], key
    for member in members:
        assert member["current_value_paise"] >= 0
        assert member["invested_paise"] >= 0
        assert member["total_realised_gain_paise"] == sum(
            row["realised_gain_paise"] for row in member["transactions"]
        )
        for row in member["transactions"]:
            assert row["value_after_paise"] >= 0
            assert row["invested_after_paise"] >= 0
