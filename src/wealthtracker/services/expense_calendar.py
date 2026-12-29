"""Complete calendar totals and a unified, paginated day ledger."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import date
from typing import Any

from sqlalchemy import Integer, String, and_, false, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import ExpenseCategory, Loan, LoanPayment
from wealthtracker.services.errors import DomainError
from wealthtracker.services.expenses import (
    _build_expenses_query,
    _escape_like,
    _resolve_owner_scope,
)
from wealthtracker.services.loans import household_today


async def _calendar_rows(
    session: AsyncSession,
    household_id: int,
    *,
    date_from: date,
    date_to: date,
    category_id: int | None,
    bucket: str | None,
    owner: str | None,
    view_id: int | None,
    payment_method: str | None,
    credit_card_id: int | None,
    q: str | None,
):
    if date_from > date_to:
        raise DomainError("date_from must be on or before date_to")
    if (date_to - date_from).days > 61:
        raise DomainError("calendar range cannot exceed 62 days")
    owners = await _resolve_owner_scope(session, household_id, owner=owner, view_id=view_id)
    expenses = _build_expenses_query(
        household_id, date_from=date_from, date_to=date_to, category_id=category_id,
        bucket=bucket, owners=owners, payment_method=payment_method,
        credit_card_id=credit_card_id, q=q,
    ).order_by(None).subquery()
    legacy_loan = select(ExpenseCategory.id).where(
        ExpenseCategory.id == expenses.c.category_id,
        ExpenseCategory.household_id == household_id,
        ExpenseCategory.bucket == "loan",
    ).exists()
    expense_query = select(
        literal("expense").label("kind"), expenses.c.id, expenses.c.on, expenses.c.label,
        expenses.c.amount_paise, expenses.c.owner, expenses.c.category_id,
        expenses.c.payment_method, expenses.c.credit_card_id, expenses.c.note,
        literal(None, type_=Integer).label("loan_id"),
    ).where(~legacy_loan)

    loan_query = (
        select(
            literal("loan_payment").label("kind"), LoanPayment.id, LoanPayment.on,
            Loan.name.label("label"), LoanPayment.amount_paise, Loan.owner,
            literal(None, type_=Integer).label("category_id"),
            literal(None, type_=String).label("payment_method"),
            literal(None, type_=Integer).label("credit_card_id"), LoanPayment.note,
            Loan.id.label("loan_id"),
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .where(
            Loan.household_id == household_id, LoanPayment.on >= date_from,
            LoanPayment.on <= date_to,
            LoanPayment.on <= await household_today(session, household_id),
        )
    )
    if owners is not None:
        loan_query = loan_query.where(func.lower(Loan.owner).in_(owners) if owners else false())
    if category_id is not None or (bucket is not None and bucket != "loan"):
        loan_query = loan_query.where(false())
    if payment_method is not None or credit_card_id is not None:
        loan_query = loan_query.where(false())
    if q is not None and q.strip():
        pattern = f"%{_escape_like(q.strip().lower())}%"
        loan_query = loan_query.where(or_(
            func.lower(Loan.name).like(pattern, escape="\\"),
            func.lower(func.coalesce(LoanPayment.note, "")).like(pattern, escape="\\"),
        ))
    return union_all(expense_query, loan_query).subquery()


async def calendar_totals(session: AsyncSession, household_id: int, **filters: Any):
    rows = await _calendar_rows(session, household_id, **filters)
    query = select(rows.c.on, func.sum(rows.c.amount_paise).label("total_paise")).group_by(
        rows.c.on
    ).order_by(rows.c.on)
    return [dict(row._mapping) for row in (await session.execute(query)).all()]


def _encode_cursor(on: date, kind: str, item_id: int) -> str:
    value = json.dumps([on.isoformat(), kind, item_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode_cursor(cursor: str, on: date) -> tuple[str, int]:
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (
            not isinstance(value, list) or len(value) != 3 or value[0] != on.isoformat()
            or value[1] not in ("expense", "loan_payment")
            or type(value[2]) is not int or value[2] <= 0
        ):
            raise ValueError("invalid cursor")
        return value[1], value[2]
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError) as exc:
        raise DomainError("invalid cursor") from exc


async def calendar_entries(
    session: AsyncSession, household_id: int, *, on: date, limit: int,
    cursor: str | None, **filters: Any,
) -> tuple[list[dict[str, Any]], str | None]:
    rows = await _calendar_rows(session, household_id, date_from=on, date_to=on, **filters)
    query = select(rows)
    if cursor is not None:
        kind, item_id = _decode_cursor(cursor, on)
        query = query.where(or_(rows.c.kind < kind, and_(rows.c.kind == kind, rows.c.id < item_id)))
    query = query.order_by(rows.c.kind.desc(), rows.c.id.desc()).limit(limit + 1)
    result = [dict(row._mapping) for row in (await session.execute(query)).all()]
    next_cursor = None
    if len(result) > limit:
        result = result[:limit]
        last = result[-1]
        next_cursor = _encode_cursor(on, last["kind"], last["id"])
    return result, next_cursor
