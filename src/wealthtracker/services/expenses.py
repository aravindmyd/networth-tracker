"""Expenses service: categories, CRUD, and Money Flow aggregation."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import (
    Asset,
    BusinessTransaction,
    CreditCard,
    Expense,
    ExpenseCategory,
    IncomeRecord,
    InsurancePolicy,
    InvestmentTransaction,
    Loan,
    LoanPayment,
    PremiumPayment,
)
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError
from wealthtracker.services.income import validate_month

VALID_BUCKETS: frozenset[str] = frozenset({"needs", "wants", "loan", "investment", "excluded"})
VALID_PAYMENT_METHODS: frozenset[str] = frozenset(
    {"upi", "bank", "cash", "credit_card", "debit_card", "other"}
)
VALID_SOURCES: frozenset[str] = frozenset({"web", "import", "agent"})

_UNSET: Any = object()


def _month_bounds(month: str) -> tuple[date, date]:
    validate_month(month)
    year = int(month[:4])
    mon = int(month[5:7])
    start = date(year, mon, 1)
    end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return start, end


def _validate_bucket(bucket: str) -> str:
    value = bucket.strip().lower()
    if value not in VALID_BUCKETS:
        allowed = ", ".join(sorted(VALID_BUCKETS))
        raise DomainError(f"Invalid bucket '{bucket}'. Must be one of: {allowed}")
    return value


def _validate_payment_method(payment_method: str) -> str:
    value = payment_method.strip().lower()
    if value not in VALID_PAYMENT_METHODS:
        allowed = ", ".join(sorted(VALID_PAYMENT_METHODS))
        raise DomainError(f"Invalid payment_method '{payment_method}'. Must be one of: {allowed}")
    return value


def _validate_source(source: str) -> str:
    value = source.strip().lower()
    if value not in VALID_SOURCES:
        allowed = ", ".join(sorted(VALID_SOURCES))
        raise DomainError(f"Invalid source '{source}'. Must be one of: {allowed}")
    return value


def _pct(part: int, whole: int) -> float | None:
    if whole <= 0:
        return None
    return round((part / whole) * 100.0, 2)


def _clean_optional_text(value: str | None, *, max_length: int, field: str) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise DomainError(f"{field} must be at most {max_length} characters")
    return cleaned


def _owner_share_pct(allocations: dict[str, Any] | None, owner_lower: str) -> float:
    if not allocations:
        return 0.0
    for key, raw_pct in allocations.items():
        if key.strip().lower() == owner_lower:
            try:
                return max(0.0, float(raw_pct))
            except (TypeError, ValueError):
                return 0.0
    return 0.0


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


async def list_categories(session: AsyncSession, household_id: int) -> list[ExpenseCategory]:
    query = (
        select(ExpenseCategory)
        .where(ExpenseCategory.household_id == household_id)
        .order_by(ExpenseCategory.sort_order, func.lower(ExpenseCategory.name), ExpenseCategory.id)
    )
    return list((await session.execute(query)).scalars().all())


async def create_category(
    session: AsyncSession,
    household_id: int,
    *,
    name: str,
    bucket: str,
    color: str | None = None,
    monthly_budget_paise: int | None = None,
    sort_order: int = 0,
    commit: bool = True,
    audit: bool = True,
) -> ExpenseCategory:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise DomainError("Category name is required")
    if len(cleaned_name) > 80:
        raise DomainError("Category name must be at most 80 characters")

    clean_bucket = _validate_bucket(bucket)
    clean_color = _clean_optional_text(color, max_length=16, field="color")
    if monthly_budget_paise is not None and monthly_budget_paise < 0:
        raise DomainError("monthly_budget_paise must be non-negative")

    existing = await session.scalar(
        select(ExpenseCategory.id).where(
            ExpenseCategory.household_id == household_id,
            func.lower(ExpenseCategory.name) == cleaned_name.lower(),
        )
    )
    if existing is not None:
        raise ConflictError(f"Expense category '{cleaned_name}' already exists")

    row = ExpenseCategory(
        household_id=household_id,
        name=cleaned_name,
        bucket=clean_bucket,
        color=clean_color,
        monthly_budget_paise=monthly_budget_paise,
        sort_order=sort_order,
    )
    session.add(row)
    await session.flush()

    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="expense_category",
            entity_id=row.id,
            action="expense_category.created",
            summary=f"Created expense category '{row.name}' ({row.bucket})",
            after={"name": row.name, "bucket": row.bucket},
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


async def update_category(
    session: AsyncSession,
    household_id: int,
    category_id: int,
    *,
    name: str = _UNSET,
    bucket: str = _UNSET,
    color: str | None = _UNSET,
    monthly_budget_paise: int | None = _UNSET,
    sort_order: int = _UNSET,
    commit: bool = True,
    audit: bool = True,
) -> ExpenseCategory:
    row = await session.scalar(
        select(ExpenseCategory).where(
            ExpenseCategory.id == category_id,
            ExpenseCategory.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Expense category not found")

    before = {"name": row.name, "bucket": row.bucket}

    if name is not _UNSET:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise DomainError("Category name is required")
        if len(cleaned_name) > 80:
            raise DomainError("Category name must be at most 80 characters")
        dup = await session.scalar(
            select(ExpenseCategory.id).where(
                ExpenseCategory.household_id == household_id,
                ExpenseCategory.id != row.id,
                func.lower(ExpenseCategory.name) == cleaned_name.lower(),
            )
        )
        if dup is not None:
            raise ConflictError(f"Expense category '{cleaned_name}' already exists")
        row.name = cleaned_name

    if bucket is not _UNSET:
        row.bucket = _validate_bucket(bucket)

    if color is not _UNSET:
        row.color = _clean_optional_text(color, max_length=16, field="color")

    if monthly_budget_paise is not _UNSET:
        if monthly_budget_paise is not None and monthly_budget_paise < 0:
            raise DomainError("monthly_budget_paise must be non-negative")
        row.monthly_budget_paise = monthly_budget_paise

    if sort_order is not _UNSET:
        row.sort_order = sort_order

    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="expense_category",
            entity_id=row.id,
            action="expense_category.updated",
            summary=f"Updated expense category '{row.name}' ({row.bucket})",
            before=before,
            after={"name": row.name, "bucket": row.bucket},
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


# ---------------------------------------------------------------------------
# Expenses CRUD
# ---------------------------------------------------------------------------


async def _validate_expense_refs(
    session: AsyncSession,
    household_id: int,
    *,
    category_id: int | None,
    asset_id: int | None,
    credit_card_id: int | None,
) -> None:
    if category_id is not None:
        cat_ok = await session.scalar(
            select(ExpenseCategory.id).where(
                ExpenseCategory.id == category_id,
                ExpenseCategory.household_id == household_id,
            )
        )
        if cat_ok is None:
            raise NotFoundError("Expense category not found")

    if asset_id is not None:
        asset_ok = await session.scalar(
            select(Asset.id).where(
                Asset.id == asset_id,
                Asset.household_id == household_id,
            )
        )
        if asset_ok is None:
            raise NotFoundError("Asset not found")

    if credit_card_id is not None:
        card_ok = await session.scalar(
            select(CreditCard.id).where(
                CreditCard.id == credit_card_id,
                CreditCard.household_id == household_id,
            )
        )
        if card_ok is None:
            raise NotFoundError("Credit card not found")


async def list_expenses(
    session: AsyncSession,
    household_id: int,
    month: str | None = None,
    category_id: int | None = None,
    bucket: str | None = None,
    owner: str | None = None,
    payment_method: str | None = None,
    q: str | None = None,
    limit: int = 50,
) -> list[Expense]:
    query = select(Expense).where(Expense.household_id == household_id)

    if month is not None:
        start, end = _month_bounds(month)
        query = query.where(Expense.on >= start, Expense.on < end)

    if category_id is not None:
        query = query.where(Expense.category_id == category_id)

    if bucket is not None:
        clean_bucket = _validate_bucket(bucket)
        query = query.outerjoin(
            ExpenseCategory, Expense.category_id == ExpenseCategory.id
        ).where(ExpenseCategory.bucket == clean_bucket)

    if owner is not None and owner.strip():
        query = query.where(func.lower(Expense.owner) == owner.strip().lower())

    if payment_method is not None:
        clean_method = _validate_payment_method(payment_method)
        query = query.where(Expense.payment_method == clean_method)

    if q is not None and q.strip():
        pattern = f"%{q.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(Expense.label).like(pattern),
                func.lower(func.coalesce(Expense.note, "")).like(pattern),
            )
        )

    capped_limit = max(1, min(limit, 500))
    query = query.order_by(Expense.on.desc(), Expense.id.desc()).limit(capped_limit)
    return list((await session.execute(query)).scalars().all())


async def create_expense(
    session: AsyncSession,
    household_id: int,
    *,
    on: date,
    label: str,
    amount_paise: int,
    category_id: int | None = None,
    owner: str | None = None,
    payment_method: str = "upi",
    asset_id: int | None = None,
    credit_card_id: int | None = None,
    note: str | None = None,
    source: str = "web",
    external_ref: str | None = None,
    commit: bool = True,
    audit: bool = True,
) -> Expense:
    cleaned_label = label.strip()
    if not cleaned_label:
        raise DomainError("Expense label is required")
    if len(cleaned_label) > 200:
        raise DomainError("Expense label must be at most 200 characters")
    if amount_paise <= 0:
        raise DomainError("amount_paise must be greater than zero")

    clean_method = _validate_payment_method(payment_method)
    clean_source = _validate_source(source)
    clean_note = _clean_optional_text(note, max_length=500, field="note")
    clean_ref = _clean_optional_text(external_ref, max_length=120, field="external_ref")

    await _validate_expense_refs(
        session,
        household_id,
        category_id=category_id,
        asset_id=asset_id,
        credit_card_id=credit_card_id,
    )

    if clean_ref is not None:
        dup = await session.scalar(
            select(Expense.id).where(
                Expense.household_id == household_id,
                Expense.source == clean_source,
                Expense.external_ref == clean_ref,
            )
        )
        if dup is not None:
            raise ConflictError(
                f"Expense with external_ref '{clean_ref}' already exists for source '{clean_source}'"
            )

    owner_name = await resolve_owner_name(session, household_id, owner)

    row = Expense(
        household_id=household_id,
        on=on,
        label=cleaned_label,
        amount_paise=amount_paise,
        category_id=category_id,
        owner=owner_name,
        payment_method=clean_method,
        asset_id=asset_id,
        credit_card_id=credit_card_id,
        note=clean_note,
        source=clean_source,
        external_ref=clean_ref,
    )
    session.add(row)
    await session.flush()

    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="expense",
            entity_id=row.id,
            action="expense.created",
            summary=f"Added expense '{row.label}' on {row.on.isoformat()}",
            source=clean_source,
            after={
                "on": row.on.isoformat(),
                "label": row.label,
                "amount_paise": row.amount_paise,
                "category_id": row.category_id,
                "payment_method": row.payment_method,
            },
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


async def update_expense(
    session: AsyncSession,
    household_id: int,
    expense_id: int,
    *,
    on: date = _UNSET,
    label: str = _UNSET,
    amount_paise: int = _UNSET,
    category_id: int | None = _UNSET,
    owner: str | None = _UNSET,
    payment_method: str = _UNSET,
    asset_id: int | None = _UNSET,
    credit_card_id: int | None = _UNSET,
    note: str | None = _UNSET,
    commit: bool = True,
    audit: bool = True,
) -> Expense:
    row = await session.scalar(
        select(Expense).where(
            Expense.id == expense_id,
            Expense.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Expense not found")

    before = {
        "on": row.on.isoformat(),
        "label": row.label,
        "amount_paise": row.amount_paise,
        "category_id": row.category_id,
        "payment_method": row.payment_method,
    }

    if on is not _UNSET:
        row.on = on

    if label is not _UNSET:
        cleaned_label = label.strip()
        if not cleaned_label:
            raise DomainError("Expense label is required")
        if len(cleaned_label) > 200:
            raise DomainError("Expense label must be at most 200 characters")
        row.label = cleaned_label

    if amount_paise is not _UNSET:
        if amount_paise <= 0:
            raise DomainError("amount_paise must be greater than zero")
        row.amount_paise = amount_paise

    next_category_id = row.category_id if category_id is _UNSET else category_id
    next_asset_id = row.asset_id if asset_id is _UNSET else asset_id
    next_credit_card_id = row.credit_card_id if credit_card_id is _UNSET else credit_card_id
    await _validate_expense_refs(
        session,
        household_id,
        category_id=None if category_id is _UNSET else category_id,
        asset_id=None if asset_id is _UNSET else asset_id,
        credit_card_id=None if credit_card_id is _UNSET else credit_card_id,
    )
    row.category_id = next_category_id
    row.asset_id = next_asset_id
    row.credit_card_id = next_credit_card_id

    if owner is not _UNSET:
        row.owner = await resolve_owner_name(session, household_id, owner)

    if payment_method is not _UNSET:
        row.payment_method = _validate_payment_method(payment_method)

    if note is not _UNSET:
        row.note = _clean_optional_text(note, max_length=500, field="note")

    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="expense",
            entity_id=row.id,
            action="expense.updated",
            summary=f"Updated expense '{row.label}' on {row.on.isoformat()}",
            before=before,
            after={
                "on": row.on.isoformat(),
                "label": row.label,
                "amount_paise": row.amount_paise,
                "category_id": row.category_id,
                "payment_method": row.payment_method,
            },
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


async def delete_expense(
    session: AsyncSession,
    household_id: int,
    expense_id: int,
    *,
    commit: bool = True,
    audit: bool = True,
) -> None:
    row = await session.scalar(
        select(Expense).where(
            Expense.id == expense_id,
            Expense.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Expense not found")

    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="expense",
            entity_id=row.id,
            action="expense.removed",
            summary=f"Removed expense '{row.label}' on {row.on.isoformat()}",
            before={
                "on": row.on.isoformat(),
                "label": row.label,
                "amount_paise": row.amount_paise,
                "category_id": row.category_id,
            },
        )
    await session.delete(row)
    if commit:
        await session.commit()
    else:
        await session.flush()


# ---------------------------------------------------------------------------
# Money Flow aggregation
# ---------------------------------------------------------------------------


async def compute_money_flow_summary(
    session: AsyncSession,
    household_id: int,
    month: str | None = None,
    owner: str | None = None,
) -> dict[str, Any]:
    """Aggregate household Money Flow across income, loans, investments, insurance, and expenses."""
    date_bounds: tuple[date, date] | None = _month_bounds(month) if month is not None else None
    owner_lower = owner.strip().lower() if owner and owner.strip() else None

    # 1. Income from income_records
    income_q = select(func.coalesce(func.sum(IncomeRecord.take_home_paise), 0)).where(
        IncomeRecord.household_id == household_id
    )
    if month is not None:
        income_q = income_q.where(IncomeRecord.month == month)
    if owner_lower is not None:
        income_q = income_q.where(func.lower(IncomeRecord.owner) == owner_lower)
    income_paise = int((await session.scalar(income_q)) or 0)

    # 2. Loan repayment from loan_payments (regular + prepayments)
    loan_q = (
        select(func.coalesce(func.sum(LoanPayment.amount_paise), 0))
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .where(Loan.household_id == household_id)
    )
    if date_bounds is not None:
        loan_q = loan_q.where(LoanPayment.on >= date_bounds[0], LoanPayment.on < date_bounds[1])
    if owner_lower is not None:
        loan_q = loan_q.where(func.lower(Loan.owner) == owner_lower)
    loan_repayment_paise = int((await session.scalar(loan_q)) or 0)

    # 3. Invested from investment_transactions (kind='investment')
    #    + business_transactions (kind='investment')
    inv_q = (
        select(InvestmentTransaction.amount_paise, Asset.owner_allocations)
        .join(Asset, InvestmentTransaction.asset_id == Asset.id)
        .where(
            Asset.household_id == household_id,
            InvestmentTransaction.kind == "investment",
        )
    )
    if date_bounds is not None:
        inv_q = inv_q.where(
            InvestmentTransaction.on >= date_bounds[0],
            InvestmentTransaction.on < date_bounds[1],
        )
    inv_rows = (await session.execute(inv_q)).all()
    if owner_lower is None:
        invested_from_assets_paise = sum(int(amount) for amount, _ in inv_rows)
    else:
        invested_from_assets_paise = sum(
            round(int(amount) * (_owner_share_pct(alloc, owner_lower) / 100.0))
            for amount, alloc in inv_rows
        )

    biz_q = (
        select(func.coalesce(func.sum(BusinessTransaction.amount_paise), 0))
        .join(Asset, BusinessTransaction.asset_id == Asset.id)
        .where(
            Asset.household_id == household_id,
            BusinessTransaction.kind == "investment",
        )
    )
    if date_bounds is not None:
        biz_q = biz_q.where(
            BusinessTransaction.on >= date_bounds[0],
            BusinessTransaction.on < date_bounds[1],
        )
    if owner_lower is not None:
        biz_q = biz_q.where(func.lower(BusinessTransaction.owner) == owner_lower)
    invested_from_business_paise = int((await session.scalar(biz_q)) or 0)
    invested_paise = invested_from_assets_paise + invested_from_business_paise

    # 4. Insurance from premium_payments
    ins_q = (
        select(func.coalesce(func.sum(PremiumPayment.amount_paise), 0))
        .join(InsurancePolicy, PremiumPayment.policy_id == InsurancePolicy.id)
        .where(InsurancePolicy.household_id == household_id)
    )
    if date_bounds is not None:
        ins_q = ins_q.where(
            PremiumPayment.on >= date_bounds[0],
            PremiumPayment.on < date_bounds[1],
        )
    if owner_lower is not None:
        ins_q = ins_q.where(func.lower(InsurancePolicy.owner) == owner_lower)
    insurance_paise = int((await session.scalar(ins_q)) or 0)

    # 5. Spent (needs + wants) from expenses, excluding loan/investment/excluded categories
    exp_q = (
        select(
            Expense.amount_paise,
            ExpenseCategory.id,
            ExpenseCategory.name,
            ExpenseCategory.bucket,
            ExpenseCategory.color,
        )
        .outerjoin(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .where(Expense.household_id == household_id)
    )
    if date_bounds is not None:
        exp_q = exp_q.where(Expense.on >= date_bounds[0], Expense.on < date_bounds[1])
    if owner_lower is not None:
        exp_q = exp_q.where(func.lower(Expense.owner) == owner_lower)

    exp_rows = (await session.execute(exp_q)).all()

    needs_paise = 0
    wants_paise = 0
    excluded_loan_paise = 0
    excluded_investment_paise = 0
    excluded_other_paise = 0
    expense_count = 0
    total_expense_count = len(exp_rows)

    category_totals: dict[int | None, dict[str, Any]] = {}
    for amount_raw, cat_id, cat_name, cat_bucket, cat_color in exp_rows:
        amount = int(amount_raw)
        bucket = (cat_bucket or "wants").lower()

        if bucket == "loan":
            excluded_loan_paise += amount
            continue
        if bucket == "investment":
            excluded_investment_paise += amount
            continue
        if bucket == "excluded":
            excluded_other_paise += amount
            continue

        expense_count += 1
        if bucket == "needs":
            needs_paise += amount
        else:
            bucket = "wants"
            wants_paise += amount

        entry = category_totals.get(cat_id)
        if entry is None:
            entry = {
                "category_id": cat_id,
                "name": cat_name if cat_id is not None else "Uncategorized",
                "bucket": bucket,
                "color": cat_color,
                "amount_paise": 0,
                "count": 0,
            }
            category_totals[cat_id] = entry
        entry["amount_paise"] += amount
        entry["count"] += 1

    spent_paise = needs_paise + wants_paise
    by_category = sorted(
        (
            {
                **entry,
                "pct_of_spent": _pct(entry["amount_paise"], spent_paise),
            }
            for entry in category_totals.values()
        ),
        key=lambda item: (-item["amount_paise"], item["name"].lower()),
    )
    top_categories = by_category[:8]

    total_outflow_paise = (
        needs_paise + wants_paise + insurance_paise + loan_repayment_paise + invested_paise
    )
    cash_in_hand_paise = income_paise - total_outflow_paise

    return {
        "month": month,
        "scope": "month" if month is not None else "all",
        "owner": owner,
        "income_paise": income_paise,
        "needs_paise": needs_paise,
        "wants_paise": wants_paise,
        "spent_paise": spent_paise,
        "insurance_paise": insurance_paise,
        "loan_repayment_paise": loan_repayment_paise,
        "invested_paise": invested_paise,
        "total_outflow_paise": total_outflow_paise,
        "cash_in_hand_paise": cash_in_hand_paise,
        "excluded_loan_paise": excluded_loan_paise,
        "excluded_investment_paise": excluded_investment_paise,
        "excluded_other_paise": excluded_other_paise,
        "expense_count": expense_count,
        "total_expense_count": total_expense_count,
        "needs_pct": _pct(needs_paise, income_paise),
        "wants_pct": _pct(wants_paise, income_paise),
        "spent_pct": _pct(spent_paise, income_paise),
        "insurance_pct": _pct(insurance_paise, income_paise),
        "loan_repayment_pct": _pct(loan_repayment_paise, income_paise),
        "invested_pct": _pct(invested_paise, income_paise),
        "cash_in_hand_pct": _pct(cash_in_hand_paise, income_paise),
        "by_category": by_category,
        "top_categories": top_categories,
    }
