"""Integration tests for expenses schema migration, CRUD, and Money Flow summary."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.dml import Delete

from wealthtracker.domain.dates import business_today
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    BusinessTransaction,
    CreditCard,
    Household,
    IncomeRecord,
    InsurancePolicy,
    InvestmentTransaction,
    Loan,
    LoanPayment,
    Owner,
    PremiumPayment,
)
from wealthtracker.resources import resolve_migrations_dir
from wealthtracker.schemas import LoanCreate, LoanType, PaymentCreate, PrepaymentCreate
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError
from wealthtracker.services.expenses import (
    DEFAULT_EXPENSE_CATEGORIES,
    compute_money_flow_summary,
    create_category,
    create_expense,
    delete_category,
    delete_expense,
    ensure_default_categories,
    list_categories,
    list_expenses,
    update_category,
    update_expense,
)
from wealthtracker.services.loans import (
    create_loan,
    household_today,
    mark_next_emi_paid,
    record_payment,
    record_prepayment,
)

PREVIOUS_HEAD = "e7c4a9b2f1d6"
HEAD = "b3f8a1c2d4e5"


def _alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_expenses_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "expenses_migration.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _alembic_config()

    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as conn:
        tables_before = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert "expense_categories" not in tables_before
    assert "expenses" not in tables_before

    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as conn:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        tables_after = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        indexes_cat = {
            row[1] for row in conn.execute("PRAGMA index_list(expense_categories)")
        }
        indexes_exp = {row[1] for row in conn.execute("PRAGMA index_list(expenses)")}
    assert rev == (HEAD,)
    assert {"expense_categories", "expenses"} <= tables_after
    assert "ix_expense_categories_household_id" in indexes_cat
    assert "uq_expense_categories_household_lower_name" in indexes_cat
    assert "ix_expenses_household_id" in indexes_exp
    assert "ix_expenses_on" in indexes_exp
    assert "ix_expenses_category_id" in indexes_exp
    assert "uq_expenses_household_source_external_ref" in indexes_exp

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as conn:
        rev_down = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        tables_down = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert rev_down == (PREVIOUS_HEAD,)
    assert "expense_categories" not in tables_down
    assert "expenses" not in tables_down

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (HEAD,)


async def _seed_household(session, name: str = "Demo Household") -> Household:
    hh = Household(name=name)
    session.add(hh)
    await session.flush()
    return hh


async def test_category_crud_and_validation(session):
    hh1 = await _seed_household(session, "HH1")
    hh2 = await _seed_household(session, "HH2")
    await session.commit()

    groceries = await create_category(
        session,
        hh1.id,
        name="Groceries",
        bucket="needs",
        color="#22c55e",
        monthly_budget_paise=1_500_000,
        sort_order=1,
    )
    assert groceries.name == "Groceries"
    assert groceries.bucket == "needs"
    assert groceries.color == "#22c55e"
    assert groceries.monthly_budget_paise == 1_500_000

    # Duplicate case-insensitive name in same household fails
    with pytest.raises(ConflictError):
        await create_category(session, hh1.id, name="groceries", bucket="wants")

    # Same name in a different household succeeds
    hh2_cat = await create_category(session, hh2.id, name="groceries", bucket="wants")
    assert hh2_cat.household_id == hh2.id

    # Invalid bucket rejected
    with pytest.raises(DomainError):
        await create_category(session, hh1.id, name="Misc", bucket="invalid_bucket")

    # Negative budget rejected
    with pytest.raises(DomainError):
        await create_category(
            session, hh1.id, name="Misc", bucket="wants", monthly_budget_paise=-100
        )

    # Update bucket and clear nullable fields
    updated = await update_category(
        session,
        hh1.id,
        groceries.id,
        bucket="wants",
        color=None,
        monthly_budget_paise=None,
        sort_order=5,
    )
    assert updated.bucket == "wants"
    assert updated.color is None
    assert updated.monthly_budget_paise is None
    assert updated.sort_order == 5

    # Cross-household update fails
    with pytest.raises(NotFoundError):
        await update_category(session, hh2.id, groceries.id, name="Hijacked")

    cats = await list_categories(session, hh1.id)
    assert [c.id for c in cats] == [groceries.id]

    actions = (
        (
            await session.execute(
                select(ActivityEvent.action)
                .where(ActivityEvent.household_id == hh1.id)
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    assert actions == ["expense_category.created", "expense_category.updated"]


async def test_category_rename_budget_loan_guard_delete_and_isolation(session):
    hh1 = await _seed_household(session, "Category HH1")
    hh2 = await _seed_household(session, "Category HH2")
    await session.commit()

    food = await create_category(session, hh1.id, name="Groceries", bucket="needs")
    dining = await create_category(
        session, hh1.id, name="Dining", bucket="wants", monthly_budget_paise=200_000
    )

    # Rename, case-only rename, and case-insensitive duplicate rejection.
    renamed = await update_category(session, hh1.id, food.id, name="Food")
    assert renamed.name == "Food"
    with pytest.raises(ConflictError, match="already exists"):
        await update_category(session, hh1.id, dining.id, name="fOoD")
    same_case = await update_category(session, hh1.id, food.id, name="FOOD")
    assert same_case.name == "FOOD"
    with pytest.raises(DomainError):
        await update_category(session, hh1.id, food.id, name="   ")

    # Budget set, clear, negative/overflow rejection, and untouched when omitted.
    budgeted = await update_category(session, hh1.id, dining.id, monthly_budget_paise=350_000)
    assert budgeted.monthly_budget_paise == 350_000
    still_budgeted = await update_category(session, hh1.id, dining.id, name="Dining Out")
    assert still_budgeted.monthly_budget_paise == 350_000
    cleared = await update_category(session, hh1.id, dining.id, monthly_budget_paise=None)
    assert cleared.monthly_budget_paise is None
    with pytest.raises(DomainError, match="non-negative"):
        await update_category(session, hh1.id, dining.id, monthly_budget_paise=-1)
    with pytest.raises(DomainError, match="too large"):
        await update_category(session, hh1.id, dining.id, monthly_budget_paise=2**63)

    # Loan safeguard: categories with expenses cannot move to Loan; empty ones can.
    await create_expense(
        session,
        hh1.id,
        on=date(2026, 10, 1),
        label="Market run",
        amount_paise=50_000,
        category_id=food.id,
    )
    await create_expense(
        session,
        hh1.id,
        on=date(2026, 10, 2),
        label="Second run",
        amount_paise=25_000,
        category_id=food.id,
    )
    with pytest.raises(DomainError, match="cannot be changed to Loan"):
        await update_category(session, hh1.id, food.id, bucket="loan")
    loan_cat = await update_category(session, hh1.id, dining.id, bucket="loan")
    assert loan_cat.bucket == "loan"

    # Used category delete conflicts with the reference count and remains intact.
    with pytest.raises(ConflictError, match="used by 2 expenses"):
        await delete_category(session, hh1.id, food.id)
    assert food.id in {c.id for c in await list_categories(session, hh1.id)}

    # Cross-household delete is not found and cannot remove another household's row.
    with pytest.raises(NotFoundError):
        await delete_category(session, hh2.id, dining.id)

    await delete_category(session, hh1.id, dining.id)
    remaining = await list_categories(session, hh1.id)
    assert [c.id for c in remaining] == [food.id]

    deleted_events = (
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == hh1.id,
                    ActivityEvent.action == "expense_category.deleted",
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(deleted_events) == 1
    assert deleted_events[0].entity_type == "expense_category"
    assert deleted_events[0].entity_id == dining.id
    assert deleted_events[0].before_json["name"] == "Dining Out"


async def test_delete_category_conditional_rowcount_fallback(session, monkeypatch):
    hh = await _seed_household(session, "Delete Fallback HH")
    await session.commit()
    category = await create_category(session, hh.id, name="Retry Me", bucket="wants")

    original_execute = session.execute

    class _ZeroRowcountResult:
        rowcount = 0

    async def fake_execute(statement, *args, **kwargs):
        if isinstance(statement, Delete):
            return _ZeroRowcountResult()
        return await original_execute(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", fake_execute)
    with pytest.raises(ConflictError, match="could not be deleted; retry"):
        await delete_category(session, hh.id, category.id)
    assert category.id in {c.id for c in await list_categories(session, hh.id)}


async def test_delete_category_rowcount_zero_missing_row_raises_not_found(session, monkeypatch):
    hh = await _seed_household(session, "Delete Missing Row HH")
    await session.commit()
    hh_id = hh.id
    category = await create_category(session, hh_id, name="Vanishing Category", bucket="wants")
    category_id = category.id
    stale_category = (await list_categories(session, hh_id))[0]

    original_execute = session.execute
    original_scalar = session.scalar

    class _ZeroRowcountResult:
        rowcount = 0

    async def fake_execute(statement, *args, **kwargs):
        if isinstance(statement, Delete):
            return _ZeroRowcountResult()
        return await original_execute(statement, *args, **kwargs)

    scalar_calls = 0

    async def fake_scalar(statement, *args, **kwargs):
        nonlocal scalar_calls
        scalar_calls += 1
        if scalar_calls == 1:
            return stale_category
        if scalar_calls == 2:
            return None
        return await original_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", fake_execute)
    monkeypatch.setattr(session, "scalar", fake_scalar)
    with pytest.raises(NotFoundError, match="Expense category not found"):
        await delete_category(session, hh_id, category_id)
    monkeypatch.undo()
    assert category_id in {c.id for c in await list_categories(session, hh_id)}


async def test_delete_category_integrity_error_uses_captured_name(session, monkeypatch):
    hh = await _seed_household(session, "Delete FK Race HH")
    await session.commit()
    hh_id = hh.id
    category = await create_category(session, hh_id, name="Racing Category", bucket="needs")
    category_id = category.id

    async def failing_commit():
        raise IntegrityError("DELETE FROM expense_categories", {}, Exception("FK violation"))

    monkeypatch.setattr(session, "commit", failing_commit)
    with pytest.raises(ConflictError, match="Racing Category.*used by expenses"):
        await delete_category(session, hh_id, category_id)
    monkeypatch.undo()

    remaining = await list_categories(session, hh_id)
    assert category_id in {c.id for c in remaining}
    deleted_events = (
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == hh_id,
                    ActivityEvent.action == "expense_category.deleted",
                )
            )
        )
        .scalars()
        .all()
    )
    assert deleted_events == []


async def test_ensure_default_categories_is_idempotent_and_preserves_custom_categories(session):
    hh = await _seed_household(session, "Default Backfill HH")
    await session.commit()

    custom_groceries = await create_category(
        session, hh.id, name="groceries", bucket="wants", sort_order=1
    )
    travel = await create_category(session, hh.id, name="Travel", bucket="excluded")

    created = await ensure_default_categories(session, hh.id)
    assert {c.name for c in created} == {
        spec["name"] for spec in DEFAULT_EXPENSE_CATEGORIES if spec["name"] != "Groceries"
    }

    cats = await list_categories(session, hh.id)
    by_name = {c.name.lower(): c for c in cats}
    assert set(by_name) == {spec["name"].lower() for spec in DEFAULT_EXPENSE_CATEGORIES} | {
        "travel"
    }
    assert by_name["groceries"].id == custom_groceries.id
    assert by_name["groceries"].bucket == "wants"
    assert by_name["travel"].id == travel.id
    assert by_name["travel"].bucket == "excluded"
    assert by_name["investments"].bucket == "investment"
    assert all(c.bucket != "loan" for c in cats)
    assert len(cats) == len(DEFAULT_EXPENSE_CATEGORIES) + 1

    # Re-running the ensure (and listing categories again) creates no duplicates or updates.
    assert await ensure_default_categories(session, hh.id) == []
    relisted = await list_categories(session, hh.id)
    assert [c.id for c in relisted] == [c.id for c in cats]


async def test_list_categories_is_read_only_and_does_not_recreate_renamed_defaults(session):
    hh = await _seed_household(session, "Read Only List HH")
    hh_id = hh.id
    await session.commit()

    # Reading categories for a directly-created household does not seed defaults.
    with patch.object(
        session, "commit", side_effect=AssertionError("list_categories must not commit")
    ):
        assert await list_categories(session, hh_id) == []

    await ensure_default_categories(session, hh_id)
    categories = await list_categories(session, hh_id)
    groceries = next(c for c in categories if c.name == "Groceries")
    await update_category(session, hh_id, groceries.id, name="Food", bucket="wants")
    stable_count = len(categories)

    await create_category(
        session, hh_id, name="Pending Custom", bucket="wants", commit=False
    )
    with patch.object(
        session, "commit", side_effect=AssertionError("list_categories must not commit")
    ):
        listed = await list_categories(session, hh_id)
    names = {c.name for c in listed}
    assert "Groceries" not in names
    assert "Food" in names
    assert "Pending Custom" in names
    assert len(listed) == stable_count + 1
    assert next(c for c in listed if c.name == "Food").bucket == "wants"

    # The pending insert was not committed by the read; rolling back removes it.
    await session.rollback()
    after_rollback = await list_categories(session, hh_id)
    rollback_names = {c.name for c in after_rollback}
    assert "Pending Custom" not in rollback_names
    assert "Groceries" not in rollback_names
    assert len(after_rollback) == stable_count


async def test_expense_crud_filters_and_dedupe(session):
    hh = await _seed_household(session)
    other_hh = await _seed_household(session, "Other HH")
    session.add(Owner(household_id=hh.id, name="Alex"))
    session.add(Owner(household_id=hh.id, name="Sam"))
    card = CreditCard(household_id=hh.id, name="Everyday Card", due_day=15)
    asset = Asset(household_id=hh.id, category="cash", name="Checking")
    session.add_all([card, asset])
    await session.commit()

    needs_cat = await create_category(session, hh.id, name="Groceries", bucket="needs")
    wants_cat = await create_category(session, hh.id, name="Dining", bucket="wants")

    # Amount must be positive
    with pytest.raises(DomainError):
        await create_expense(session, hh.id, on=date(2026, 5, 1), label="Bad", amount_paise=0)
    with pytest.raises(DomainError):
        await create_expense(session, hh.id, on=date(2026, 5, 1), label="Bad", amount_paise=-500)

    e1 = await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 3),
        label="Fresh Market",
        amount_paise=250_000,
        category_id=needs_cat.id,
        owner="alex",
        payment_method="upi",
        asset_id=asset.id,
        note="Weekly vegetables",
        source="import",
        external_ref="row-001",
    )
    assert e1.owner == "Alex"

    # Duplicate external_ref for same (household_id, source) is rejected
    with pytest.raises(ConflictError):
        await create_expense(
            session,
            hh.id,
            on=date(2026, 5, 3),
            label="Fresh Market Dup",
            amount_paise=250_000,
            source="import",
            external_ref="row-001",
        )

    e2 = await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 12),
        label="Cafe Dinner",
        amount_paise=180_000,
        category_id=wants_cat.id,
        owner="Sam",
        payment_method="credit_card",
        credit_card_id=card.id,
    )
    await create_expense(
        session,
        hh.id,
        on=date(2026, 4, 28),
        label="April Coffee",
        amount_paise=40_000,
        category_id=wants_cat.id,
        owner="Alex",
        payment_method="cash",
    )

    # Filters
    may_rows = await list_expenses(session, hh.id, month="2026-05")
    assert [r.id for r in may_rows] == [e2.id, e1.id]

    needs_rows = await list_expenses(session, hh.id, bucket="needs")
    assert [r.id for r in needs_rows] == [e1.id]

    card_rows = await list_expenses(session, hh.id, payment_method="credit_card")
    assert [r.id for r in card_rows] == [e2.id]

    owner_rows = await list_expenses(session, hh.id, owner="alex")
    assert len(owner_rows) == 2

    search_rows = await list_expenses(session, hh.id, q="vegetables")
    assert [r.id for r in search_rows] == [e1.id]

    cat_rows = await list_expenses(session, hh.id, category_id=wants_cat.id, limit=1)
    assert [r.id for r in cat_rows] == [e2.id]

    # Cross-household reference check
    with pytest.raises(NotFoundError):
        await create_expense(
            session,
            other_hh.id,
            on=date(2026, 5, 1),
            label="Cross HH",
            amount_paise=10_000,
            category_id=needs_cat.id,
        )

    # Update & clear nullable field
    updated = await update_expense(
        session,
        hh.id,
        e1.id,
        amount_paise=300_000,
        note=None,
        credit_card_id=card.id,
    )
    assert updated.amount_paise == 300_000
    assert updated.note is None
    assert updated.credit_card_id == card.id

    await delete_expense(session, hh.id, e2.id)
    remaining = await list_expenses(session, hh.id, month="2026-05")
    assert [r.id for r in remaining] == [e1.id]

    # Activity trail recorded
    actions = (
        (
            await session.execute(
                select(ActivityEvent.action)
                .where(
                    ActivityEvent.household_id == hh.id,
                    ActivityEvent.entity_type == "expense",
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    assert actions == [
        "expense.created",
        "expense.created",
        "expense.created",
        "expense.updated",
        "expense.removed",
    ]


async def test_compute_money_flow_summary_and_zero_double_counting(session):
    hh = await _seed_household(session)
    session.add_all([Owner(household_id=hh.id, name="Alex"), Owner(household_id=hh.id, name="Sam")])

    # Income: 200,000 INR total in 2026-05 (120k Alex + 80k Sam)
    session.add_all(
        [
            IncomeRecord(
                household_id=hh.id, month="2026-05", owner="Alex", take_home_paise=12_000_000
            ),
            IncomeRecord(
                household_id=hh.id, month="2026-05", owner="Sam", take_home_paise=8_000_000
            ),
            # Different month should be excluded when month="2026-05"
            IncomeRecord(
                household_id=hh.id, month="2026-04", owner="Alex", take_home_paise=10_000_000
            ),
        ]
    )

    # Loan payments: regular (30k) + prepayment (10k) = 40k INR in 2026-05
    loan = Loan(
        household_id=hh.id,
        type="personal",
        name="Home Loan",
        owner="Alex",
        principal_paise=100_000_000,
    )
    session.add(loan)
    await session.flush()
    session.add_all(
        [
            LoanPayment(
                loan_id=loan.id,
                on=date(2026, 5, 5),
                amount_paise=3_000_000,
                is_prepayment=False,
            ),
            LoanPayment(
                loan_id=loan.id,
                on=date(2026, 5, 20),
                amount_paise=1_000_000,
                is_prepayment=True,
            ),
            LoanPayment(
                loan_id=loan.id,
                on=date(2026, 4, 5),
                amount_paise=3_000_000,
                is_prepayment=False,
            ),
        ]
    )

    # Investments: 25k MF (50/50 Alex/Sam) + 15k Business (Alex) = 40k INR in 2026-05
    mf_asset = Asset(
        household_id=hh.id,
        category="mutual_funds",
        name="Index Fund",
        owner_allocations={"Alex": 50, "Sam": 50},
    )
    biz_asset = Asset(
        household_id=hh.id,
        category="business",
        name="Side Business",
        owner_allocations={"Alex": 100},
    )
    session.add_all([mf_asset, biz_asset])
    await session.flush()
    session.add_all(
        [
            InvestmentTransaction(
                asset_id=mf_asset.id,
                kind="investment",
                on=date(2026, 5, 10),
                amount_paise=2_500_000,
            ),
            # Ignored kinds
            InvestmentTransaction(
                asset_id=mf_asset.id,
                kind="redemption",
                on=date(2026, 5, 11),
                amount_paise=500_000,
            ),
            InvestmentTransaction(
                asset_id=mf_asset.id,
                kind="value_update",
                on=date(2026, 5, 12),
                amount_paise=9_000_000,
            ),
            BusinessTransaction(
                asset_id=biz_asset.id,
                kind="investment",
                owner="Alex",
                on=date(2026, 5, 15),
                amount_paise=1_500_000,
            ),
            BusinessTransaction(
                asset_id=biz_asset.id,
                kind="profit",
                owner="Alex",
                on=date(2026, 5, 16),
                amount_paise=600_000,
            ),
        ]
    )

    # Insurance: 5k INR in 2026-05
    policy = InsurancePolicy(
        household_id=hh.id,
        category="health",
        name="Family Health",
        owner="Alex",
        premium_paise=500_000,
    )
    session.add(policy)
    await session.flush()
    session.add(
        PremiumPayment(
            policy_id=policy.id,
            on=date(2026, 5, 18),
            amount_paise=500_000,
        )
    )
    await session.commit()

    # Categories across all 5 buckets
    c_needs = await create_category(session, hh.id, name="Groceries", bucket="needs")
    c_wants = await create_category(session, hh.id, name="Dining", bucket="wants")
    c_loan = await create_category(session, hh.id, name="EMI Import", bucket="loan")
    c_inv = await create_category(session, hh.id, name="SIP Import", bucket="investment")
    c_excl = await create_category(session, hh.id, name="Self Transfer", bucket="excluded")

    # 9 extra wants categories to verify top_categories is capped at 8
    extra_cats = []
    for idx in range(9):
        extra_cats.append(
            await create_category(session, hh.id, name=f"Cat {idx:02d}", bucket="wants")
        )

    await create_expense(
        session, hh.id, on=date(2026, 5, 2), label="Groc", amount_paise=2_000_000, category_id=c_needs.id, owner="Alex"
    )
    await create_expense(
        session, hh.id, on=date(2026, 5, 4), label="Dinner", amount_paise=1_000_000, category_id=c_wants.id, owner="Sam"
    )
    # Uncategorized counts under wants
    await create_expense(
        session, hh.id, on=date(2026, 5, 6), label="Misc", amount_paise=100_000, category_id=None, owner="Alex"
    )
    # Excluded/loan/investment categories must NOT be double-counted anywhere
    await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 5),
        label="Imported EMI",
        amount_paise=3_000_000,
        category_id=c_loan.id,
        owner="Alex",
        source="import",
        allow_loan_category=True,
    )
    await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 10),
        label="Imported SIP",
        amount_paise=2_500_000,
        category_id=c_inv.id,
        owner="Alex",
    )
    await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 14),
        label="Bank Transfer",
        amount_paise=5_000_000,
        category_id=c_excl.id,
        owner="Alex",
    )
    for idx, cat in enumerate(extra_cats):
        await create_expense(
            session,
            hh.id,
            on=date(2026, 5, 20),
            label=f"Item {idx}",
            amount_paise=(idx + 1) * 10_000,
            category_id=cat.id,
            owner="Sam",
        )

    # Extra needs = 2,000,000; wants = 1,000,000 + 100,000 + sum(1..9)*10,000 (450,000) = 1,550,000
    summary = await compute_money_flow_summary(session, hh.id, month="2026-05")
    assert summary["scope"] == "month"
    assert summary["month"] == "2026-05"
    assert summary["income_paise"] == 20_000_000
    assert summary["needs_paise"] == 2_000_000
    assert summary["wants_paise"] == 1_550_000
    assert summary["spent_paise"] == 3_550_000
    assert summary["insurance_paise"] == 500_000
    assert summary["loan_repayment_paise"] == 4_000_000
    assert summary["invested_paise"] == 4_000_000
    assert summary["excluded_loan_paise"] == 3_000_000
    assert summary["excluded_investment_paise"] == 2_500_000
    assert summary["excluded_other_paise"] == 5_000_000
    assert summary["total_outflow_paise"] == 12_050_000
    assert summary["cash_in_hand_paise"] == 7_950_000
    assert summary["spent_pct"] == 17.75
    assert summary["loan_repayment_pct"] == 20.0
    assert summary["invested_pct"] == 20.0
    assert summary["insurance_pct"] == 2.5
    assert summary["cash_in_hand_pct"] == 39.75
    assert summary["expense_count"] == 12
    assert summary["total_expense_count"] == 15

    # by_category sorted desc, top_categories capped at 8
    assert len(summary["by_category"]) == 12
    assert len(summary["top_categories"]) == 8
    assert summary["by_category"][0]["name"] == "Groceries"
    assert summary["by_category"][1]["name"] == "Dining"

    # Owner scoping (Alex: 120k income, 40k loan, 12.5k MF + 15k biz = 27.5k inv, 5k ins, 21k spent)
    alex_summary = await compute_money_flow_summary(session, hh.id, month="2026-05", owner="alex")
    assert alex_summary["income_paise"] == 12_000_000
    assert alex_summary["loan_repayment_paise"] == 4_000_000
    assert alex_summary["invested_paise"] == 2_750_000
    assert alex_summary["insurance_paise"] == 500_000
    assert alex_summary["needs_paise"] == 2_000_000
    assert alex_summary["wants_paise"] == 100_000
    assert alex_summary["spent_paise"] == 2_100_000
    assert alex_summary["cash_in_hand_paise"] == 2_650_000

    # All-time includes April income (100k) and April loan payment (30k)
    all_time = await compute_money_flow_summary(session, hh.id, month=None)
    assert all_time["scope"] == "all"
    assert all_time["income_paise"] == 30_000_000
    assert all_time["loan_repayment_paise"] == 7_000_000

    # Zero income -> percentages are None
    empty_month = await compute_money_flow_summary(session, hh.id, month="2026-06")
    assert empty_month["income_paise"] == 0
    assert empty_month["spent_pct"] is None
    assert empty_month["loan_repayment_pct"] is None
    assert empty_month["invested_pct"] is None
    assert empty_month["insurance_pct"] is None
    assert empty_month["cash_in_hand_pct"] is None


async def test_update_expense_validation_leaves_row_unchanged(session):
    hh = await _seed_household(session, "Atomic Update HH")
    session.add(Owner(household_id=hh.id, name="Alex"))
    cat = await create_category(session, hh.id, name="Groceries", bucket="needs")
    exp = await create_expense(
        session,
        hh.id,
        on=date(2026, 5, 1),
        label="Original Label",
        amount_paise=100_000,
        category_id=cat.id,
        owner="Alex",
        payment_method="upi",
        note="Original note",
    )
    await session.commit()

    # Invalid payment_method after valid earlier fields must not mutate row
    with pytest.raises(DomainError):
        await update_expense(
            session,
            hh.id,
            exp.id,
            on=date(2026, 5, 15),
            label="Changed Label",
            amount_paise=999_999,
            category_id=None,
            payment_method="invalid_method",
            note="Changed note",
        )

    assert exp.on == date(2026, 5, 1)
    assert exp.label == "Original Label"
    assert exp.amount_paise == 100_000
    assert exp.category_id == cat.id
    assert exp.owner == "Alex"
    assert exp.payment_method == "upi"
    assert exp.note == "Original note"
    assert exp not in session.dirty

    # Invalid category_id after valid earlier fields must not mutate row
    with pytest.raises(NotFoundError):
        await update_expense(
            session,
            hh.id,
            exp.id,
            on=date(2026, 5, 20),
            label="Should Not Apply",
            amount_paise=555_555,
            category_id=999999,
        )

    assert exp.on == date(2026, 5, 1)
    assert exp.label == "Original Label"
    assert exp.amount_paise == 100_000
    assert exp.category_id == cat.id
    assert exp not in session.dirty

    # Verify DB state is also unchanged after expiring the session
    hh_id = hh.id
    cat_id = cat.id
    session.expire_all()
    rows = await list_expenses(session, hh_id)
    assert len(rows) == 1
    assert rows[0].on == date(2026, 5, 1)
    assert rows[0].label == "Original Label"
    assert rows[0].amount_paise == 100_000
    assert rows[0].category_id == cat_id
    assert rows[0].payment_method == "upi"
    assert rows[0].note == "Original note"


async def test_money_flow_excludes_opening_paid_and_future_loan_payments(session):
    hh = await _seed_household(session, "Loan Paid Only HH")
    session.add(Owner(household_id=hh.id, name="Alex"))
    await session.flush()

    today = await household_today(session, hh.id)
    current_month = today.strftime("%Y-%m")
    future_date = today + timedelta(days=10)
    future_month = future_date.strftime("%Y-%m")

    # Creating a loan with opening_paid_instalments must NOT inflate Money Flow.
    loan = await create_loan(
        session,
        LoanCreate(
            household_id=hh.id,
            type=LoanType.personal,
            name="Home Loan",
            owner="Alex",
            principal_paise=500_000_000,
            annual_rate_pct="8.5",
            tenure_months=120,
            first_due_on=today - timedelta(days=90),
            opening_paid_instalments=2,
        ),
    )

    summary_month = await compute_money_flow_summary(session, hh.id, month=current_month)
    summary_all = await compute_money_flow_summary(session, hh.id, month=None)
    assert summary_month["loan_repayment_paise"] == 0
    assert summary_all["loan_repayment_paise"] == 0

    # Future-dated LoanPayment rows (e.g., imported/scheduled) must NOT count until due/paid.
    session.add(
        LoanPayment(
            loan_id=loan.id,
            on=future_date,
            amount_paise=20_994_900,
            principal_paise=15_000_000,
            interest_paise=5_994_900,
            is_prepayment=False,
        )
    )
    await session.commit()

    future_summary = await compute_money_flow_summary(session, hh.id, month=future_month)
    all_summary = await compute_money_flow_summary(session, hh.id, month=None)
    assert future_summary["loan_repayment_paise"] == 0
    assert all_summary["loan_repayment_paise"] == 0


async def test_money_flow_counts_recorded_loan_payments_and_prepayments(session):
    hh = await _seed_household(session, "Loan Recorded HH")
    session.add(Owner(household_id=hh.id, name="Alex"))
    await session.flush()

    pay_date = business_today()
    current_month = pay_date.strftime("%Y-%m")

    loan = await create_loan(
        session,
        LoanCreate(
            household_id=hh.id,
            type=LoanType.personal,
            name="Car Loan",
            owner="Alex",
            principal_paise=100_000_000,
            annual_rate_pct="9.0",
            tenure_months=60,
            first_due_on=pay_date - timedelta(days=30),
            opening_paid_instalments=0,
        ),
    )

    p1 = await record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=2_000_000, on=pay_date),
        household_id=hh.id,
    )
    p2 = await mark_next_emi_paid(
        session,
        loan.id,
        on=pay_date,
        household_id=hh.id,
    )
    p3 = await record_prepayment(
        session,
        loan.id,
        PrepaymentCreate(amount_paise=5_000_000, on=pay_date, mode="reduce_tenure"),
        household_id=hh.id,
    )

    expected = p1.amount_paise + p2.amount_paise + p3.amount_paise
    summary = await compute_money_flow_summary(session, hh.id, month=current_month)
    assert summary["loan_repayment_paise"] == expected


async def test_create_category_appends_after_existing_and_preserves_explicit_order(session):
    hh = await _seed_household(session, "Append Category HH")
    await ensure_default_categories(session, hh.id)
    defaults = await list_categories(session, hh.id)
    max_default = max(row.sort_order for row in defaults)

    appended = await create_category(session, hh.id, name="Appended", bucket="wants")
    assert appended.sort_order == max_default + 10

    explicit = await create_category(
        session, hh.id, name="Explicit Zero", bucket="needs", sort_order=0
    )
    assert explicit.sort_order == 0

    ordered = await list_categories(session, hh.id)
    assert ordered[0].name == "Explicit Zero"
    assert ordered[-1].name == "Appended"
    assert [row.name for row in ordered].index("Investments") < [row.name for row in ordered].index("Appended")
