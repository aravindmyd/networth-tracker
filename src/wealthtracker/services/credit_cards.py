"""Credit card and monthly bill service."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.secrets import decrypt_statement_password, encrypt_statement_password
from wealthtracker.domain.credit_cards import compute_due_date, compute_own_pocket_paise
from wealthtracker.domain.dates import business_today
from wealthtracker.models import Asset, CreditCard, CreditCardBill, CreditCardBillSplit
from wealthtracker.schemas import (
    CashTransactionCreate,
    CreditCardBillOut,
    CreditCardBillSplitOut,
    CreditCardBillUpsert,
    CreditCardCreate,
    CreditCardOut,
    CreditCardUpdate,
)
from wealthtracker.services import cash_ledger
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

_LAST4_RE = re.compile(r"^\d{4}$", re.ASCII)
_BILLING_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$", re.ASCII)
_CASH_CATEGORIES = frozenset({"bank", "cash"})
_BILL_STATUSES = frozenset({"unpaid", "partial", "paid"})


def _normalize_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _validate_last4(value: str | None) -> str | None:
    normalized = _normalize_optional(value)
    if normalized is None:
        return None
    if not _LAST4_RE.fullmatch(normalized):
        raise DomainError("last4 must be exactly 4 digits")
    return normalized


def _validate_billing_month(billing_month: str) -> None:
    if not _BILLING_MONTH_RE.fullmatch(billing_month):
        raise DomainError("billing_month must be in YYYY-MM format")


def _card_to_out(card: CreditCard) -> CreditCardOut:
    return CreditCardOut(
        id=card.id,
        household_id=card.household_id,
        name=card.name,
        issuer=card.issuer,
        last4=card.last4,
        owner=card.owner,
        credit_limit_paise=card.credit_limit_paise,
        statement_day=card.statement_day,
        due_day=card.due_day,
        annual_fee_paise=card.annual_fee_paise,
        fee_waiver_spend_paise=card.fee_waiver_spend_paise,
        fee_renewal_month=card.fee_renewal_month,
        has_statement_password=bool(card.statement_password_enc),
        notes=card.notes,
        status=card.status,
        closed_on=card.closed_on,
        created_at=card.created_at,
    )


def _bill_to_out(bill: CreditCardBill, splits: list[CreditCardBillSplit]) -> CreditCardBillOut:
    own_pocket = compute_own_pocket_paise(
        bill.statement_amount_paise, [s.amount_paise for s in splits]
    )
    return CreditCardBillOut(
        id=bill.id,
        household_id=bill.household_id,
        credit_card_id=bill.credit_card_id,
        billing_month=bill.billing_month,
        statement_date=bill.statement_date,
        due_date=bill.due_date,
        statement_amount_paise=bill.statement_amount_paise,
        paid_amount_paise=bill.paid_amount_paise,
        paid_on=bill.paid_on,
        paid_via_app=bill.paid_via_app,
        paid_from_asset_id=bill.paid_from_asset_id,
        status=bill.status,
        note=bill.note,
        own_pocket_paise=own_pocket,
        splits=[CreditCardBillSplitOut.model_validate(s) for s in splits],
        created_at=bill.created_at,
    )


def _compute_bill_status(statement_amount_paise: int, paid_amount_paise: int) -> str:
    if paid_amount_paise >= statement_amount_paise:
        return "paid"
    if paid_amount_paise > 0:
        return "partial"
    return "unpaid"


async def _get_card(session: AsyncSession, card_id: int, household_id: int) -> CreditCard:
    card = await session.get(CreditCard, card_id)
    if card is None or card.household_id != household_id:
        raise NotFoundError("credit card not found")
    return card


async def _get_bill(session: AsyncSession, bill_id: int, household_id: int) -> CreditCardBill:
    bill = await session.get(CreditCardBill, bill_id)
    if bill is None or bill.household_id != household_id:
        raise NotFoundError("credit card bill not found")
    return bill


async def _get_bill_splits(
    session: AsyncSession, bill_id: int
) -> list[CreditCardBillSplit]:
    result = await session.execute(
        select(CreditCardBillSplit)
        .where(CreditCardBillSplit.bill_id == bill_id)
        .order_by(CreditCardBillSplit.id.asc())
    )
    return list(result.scalars().all())


async def list_cards(
    session: AsyncSession,
    household_id: int,
    *,
    status: str | None = None,
) -> list[CreditCardOut]:
    query = select(CreditCard).where(CreditCard.household_id == household_id)
    if status is not None:
        query = query.where(CreditCard.status == status)
    query = query.order_by(CreditCard.name.asc(), CreditCard.id.asc())
    cards = list((await session.execute(query)).scalars().all())
    return [_card_to_out(card) for card in cards]


def _build_card(
    household_id: int,
    payload: CreditCardCreate,
    password_enc: str | None,
    *,
    closed_on: date | None = None,
) -> CreditCard:
    name = payload.name.strip()
    if not name:
        raise DomainError("name cannot be blank")
    return CreditCard(
        household_id=household_id,
        name=name,
        issuer=_normalize_optional(payload.issuer),
        last4=_validate_last4(payload.last4),
        owner=_normalize_optional(payload.owner),
        credit_limit_paise=payload.credit_limit_paise,
        statement_day=payload.statement_day,
        due_day=payload.due_day,
        annual_fee_paise=payload.annual_fee_paise,
        fee_waiver_spend_paise=payload.fee_waiver_spend_paise,
        fee_renewal_month=payload.fee_renewal_month,
        statement_password_enc=password_enc,
        notes=_normalize_optional(payload.notes),
        status=payload.status,
        closed_on=closed_on if payload.status == "closed" else None,
    )


async def create_card(
    session: AsyncSession,
    household_id: int,
    payload: CreditCardCreate,
    *,
    secret_key: str,
) -> CreditCardOut:
    password_enc: str | None = None
    if payload.statement_password:
        password_enc = encrypt_statement_password(payload.statement_password, secret_key)

    card = _build_card(
        household_id,
        payload,
        password_enc,
        closed_on=business_today() if payload.status == "closed" else None,
    )
    session.add(card)
    await session.flush()
    await record_activity(
        session,
        household_id=household_id,
        action="credit_card.created",
        summary=f"Added credit card {card.name}",
        entity_type="credit_card",
        entity_id=card.id,
    )
    await session.commit()
    await session.refresh(card)
    return _card_to_out(card)


async def add_imported_card(
    session: AsyncSession,
    household_id: int,
    payload: CreditCardCreate,
    *,
    closed_on: date | None = None,
) -> CreditCard:
    """Append a card from an import without committing or logging (caller owns the unit)."""
    card = _build_card(household_id, payload, None, closed_on=closed_on)
    session.add(card)
    await session.flush()
    return card


async def add_imported_bill(
    session: AsyncSession,
    household_id: int,
    card: CreditCard,
    billing_month: str,
    *,
    statement_date: date | None,
    due_date: date | None,
    statement_amount_paise: int,
    paid_amount_paise: int,
    paid_on: date | None,
    paid_via_app: str | None,
    note: str | None,
) -> CreditCardBill:
    """Append a statement bill row from a CSV import without splits, commits or logging."""
    _validate_billing_month(billing_month)
    bill = CreditCardBill(
        household_id=household_id,
        credit_card_id=card.id,
        billing_month=billing_month,
        statement_date=statement_date,
        due_date=due_date or compute_due_date(billing_month, card.due_day, card.statement_day),
        statement_amount_paise=statement_amount_paise,
        paid_amount_paise=paid_amount_paise,
        paid_on=paid_on,
        paid_via_app=_normalize_optional(paid_via_app),
        paid_from_asset_id=None,
        status=_compute_bill_status(statement_amount_paise, paid_amount_paise),
        note=_normalize_optional(note),
    )
    session.add(bill)
    await session.flush()
    return bill


async def find_bill(
    session: AsyncSession, card_id: int, billing_month: str
) -> CreditCardBill | None:
    return await session.scalar(
        select(CreditCardBill).where(
            CreditCardBill.credit_card_id == card_id,
            CreditCardBill.billing_month == billing_month,
        )
    )


async def update_card(
    session: AsyncSession,
    household_id: int,
    card_id: int,
    payload: CreditCardUpdate,
    *,
    secret_key: str,
) -> CreditCardOut:
    card = await _get_card(session, card_id, household_id)
    fields = payload.model_fields_set

    if "name" in fields and payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise DomainError("name cannot be blank")
        card.name = name
    if "issuer" in fields:
        card.issuer = _normalize_optional(payload.issuer)
    if "last4" in fields:
        card.last4 = _validate_last4(payload.last4)
    if "owner" in fields:
        card.owner = _normalize_optional(payload.owner)
    if "credit_limit_paise" in fields:
        card.credit_limit_paise = payload.credit_limit_paise
    if "statement_day" in fields:
        card.statement_day = payload.statement_day
    if "due_day" in fields and payload.due_day is not None:
        card.due_day = payload.due_day
    if "annual_fee_paise" in fields and payload.annual_fee_paise is not None:
        card.annual_fee_paise = payload.annual_fee_paise
    if "fee_waiver_spend_paise" in fields:
        card.fee_waiver_spend_paise = payload.fee_waiver_spend_paise
    if "fee_renewal_month" in fields:
        card.fee_renewal_month = payload.fee_renewal_month
    if "statement_password" in fields:
        if payload.statement_password:
            card.statement_password_enc = encrypt_statement_password(
                payload.statement_password, secret_key
            )
        else:
            card.statement_password_enc = None
    if "notes" in fields:
        card.notes = _normalize_optional(payload.notes)
    if "status" in fields and payload.status is not None:
        next_status = payload.status
        if card.status != "closed" and next_status == "closed":
            card.closed_on = business_today()
        elif card.status == "closed" and next_status == "active":
            card.closed_on = None
        card.status = next_status

    await record_activity(
        session,
        household_id=household_id,
        action="credit_card.updated",
        summary=f"Updated credit card {card.name}",
        entity_type="credit_card",
        entity_id=card.id,
    )
    await session.commit()
    await session.refresh(card)
    return _card_to_out(card)


async def delete_card(
    session: AsyncSession,
    household_id: int,
    card_id: int,
) -> None:
    card = await _get_card(session, card_id, household_id)
    bill_ids = list(
        (
            await session.execute(
                select(CreditCardBill.id).where(CreditCardBill.credit_card_id == card.id)
            )
        )
        .scalars()
        .all()
    )
    if bill_ids:
        await session.execute(
            delete(CreditCardBillSplit).where(CreditCardBillSplit.bill_id.in_(bill_ids))
        )
        await session.execute(
            delete(CreditCardBill).where(CreditCardBill.credit_card_id == card.id)
        )
    await session.delete(card)
    await record_activity(
        session,
        household_id=household_id,
        action="credit_card.deleted",
        summary=f"Deleted credit card {card.name}",
        entity_type="credit_card",
        entity_id=card.id,
    )
    await session.commit()


async def get_statement_password(
    session: AsyncSession,
    card_id: int,
    household_id: int,
    secret_key: str,
) -> str | None:
    card = await _get_card(session, card_id, household_id)
    if not card.statement_password_enc:
        return None
    return decrypt_statement_password(card.statement_password_enc, secret_key)


async def list_bills(
    session: AsyncSession,
    household_id: int,
    *,
    billing_month: str | None = None,
    status: str | None = None,
) -> list[CreditCardBillOut]:
    query = select(CreditCardBill).where(CreditCardBill.household_id == household_id)
    if billing_month is not None:
        _validate_billing_month(billing_month)
        query = query.where(CreditCardBill.billing_month == billing_month)
    if status is not None:
        if status not in _BILL_STATUSES:
            raise DomainError("status must be one of: unpaid, partial, paid")
        query = query.where(CreditCardBill.status == status)
    query = query.order_by(CreditCardBill.due_date.asc(), CreditCardBill.id.asc())
    bills = list((await session.execute(query)).scalars().all())
    if not bills:
        return []

    bill_ids = [b.id for b in bills]
    splits_rows = list(
        (
            await session.execute(
                select(CreditCardBillSplit)
                .where(CreditCardBillSplit.bill_id.in_(bill_ids))
                .order_by(CreditCardBillSplit.id.asc())
            )
        )
        .scalars()
        .all()
    )
    splits_by_bill: dict[int, list[CreditCardBillSplit]] = defaultdict(list)
    for split in splits_rows:
        splits_by_bill[split.bill_id].append(split)

    return [_bill_to_out(bill, splits_by_bill[bill.id]) for bill in bills]


async def upsert_bill(
    session: AsyncSession,
    household_id: int,
    card_id: int,
    billing_month: str,
    payload: CreditCardBillUpsert,
) -> CreditCardBillOut:
    _validate_billing_month(billing_month)
    card = await _get_card(session, card_id, household_id)

    split_labels = [s.member_label.strip() for s in payload.splits]
    if any(not label for label in split_labels):
        raise DomainError("split member_label cannot be blank")

    try:
        compute_own_pocket_paise(
            payload.statement_amount_paise, [s.amount_paise for s in payload.splits]
        )
    except ValueError as exc:
        raise DomainError(str(exc)) from exc

    due_date = payload.due_date or compute_due_date(
        billing_month, card.due_day, card.statement_day
    )

    if payload.paid_from_asset_id is not None:
        asset = await session.get(Asset, payload.paid_from_asset_id)
        if asset is None or asset.household_id != household_id:
            raise NotFoundError("paid_from asset not found")
        if asset.category not in _CASH_CATEGORIES:
            raise DomainError("paid_from_asset_id must refer to a bank or cash asset")

    bill = await session.scalar(
        select(CreditCardBill).where(
            CreditCardBill.credit_card_id == card.id,
            CreditCardBill.billing_month == billing_month,
        )
    )

    if bill is None:
        paid_amount = payload.paid_amount_paise if payload.paid_amount_paise is not None else 0
        status = payload.status or _compute_bill_status(
            payload.statement_amount_paise, paid_amount
        )
        bill = CreditCardBill(
            household_id=household_id,
            credit_card_id=card.id,
            billing_month=billing_month,
            statement_date=payload.statement_date,
            due_date=due_date,
            statement_amount_paise=payload.statement_amount_paise,
            paid_amount_paise=paid_amount,
            paid_on=payload.paid_on,
            paid_via_app=_normalize_optional(payload.paid_via_app),
            paid_from_asset_id=payload.paid_from_asset_id,
            status=status,
            note=_normalize_optional(payload.note),
        )
        session.add(bill)
        await session.flush()
    else:
        paid_amount = (
            payload.paid_amount_paise
            if payload.paid_amount_paise is not None
            else bill.paid_amount_paise
        )
        status = payload.status or _compute_bill_status(
            payload.statement_amount_paise, paid_amount
        )
        bill.statement_date = payload.statement_date
        bill.due_date = due_date
        bill.statement_amount_paise = payload.statement_amount_paise
        bill.paid_amount_paise = paid_amount
        bill.paid_on = payload.paid_on
        bill.paid_via_app = _normalize_optional(payload.paid_via_app)
        bill.paid_from_asset_id = payload.paid_from_asset_id
        bill.status = status
        bill.note = _normalize_optional(payload.note)
        await session.flush()

    await session.execute(
        delete(CreditCardBillSplit).where(CreditCardBillSplit.bill_id == bill.id)
    )
    new_splits: list[CreditCardBillSplit] = []
    for label, split_in in zip(split_labels, payload.splits, strict=True):
        split = CreditCardBillSplit(
            bill_id=bill.id,
            member_label=label,
            amount_paise=split_in.amount_paise,
            reimbursed=split_in.reimbursed,
            note=_normalize_optional(split_in.note),
        )
        session.add(split)
        new_splits.append(split)

    await session.flush()
    await record_activity(
        session,
        household_id=household_id,
        action="credit_card_bill.saved",
        summary=f"Saved {card.name} bill for {billing_month}",
        entity_type="credit_card_bill",
        entity_id=bill.id,
    )
    await session.commit()
    await session.refresh(bill)
    for split in new_splits:
        await session.refresh(split)
    return _bill_to_out(bill, new_splits)


async def toggle_split_reimbursed(
    session: AsyncSession,
    household_id: int,
    bill_id: int,
    split_id: int,
    reimbursed: bool,
) -> CreditCardBillSplitOut:
    bill = await _get_bill(session, bill_id, household_id)
    split = await session.get(CreditCardBillSplit, split_id)
    if split is None or split.bill_id != bill.id:
        raise NotFoundError("bill split not found")
    split.reimbursed = reimbursed
    await record_activity(
        session,
        household_id=household_id,
        action="credit_card_bill.split_updated",
        summary=(
            f"Marked {split.member_label} split "
            f"{'reimbursed' if reimbursed else 'pending'} for {bill.billing_month}"
        ),
        entity_type="credit_card_bill",
        entity_id=bill.id,
    )
    await session.commit()
    await session.refresh(split)
    return CreditCardBillSplitOut.model_validate(split)


async def mark_bill_paid(
    session: AsyncSession,
    household_id: int,
    bill_id: int,
    paid_amount_paise: int,
    paid_on: date | None,
    paid_via_app: str | None,
    paid_from_asset_id: int | None = None,
) -> CreditCardBillOut:
    if paid_amount_paise < 0:
        raise DomainError("paid_amount_paise cannot be negative")
    bill = await _get_bill(session, bill_id, household_id)
    card = await _get_card(session, bill.credit_card_id, household_id)

    asset: Asset | None = None
    if paid_from_asset_id is not None:
        asset = await session.get(Asset, paid_from_asset_id)
        if asset is None or asset.household_id != household_id:
            raise NotFoundError("paid_from asset not found")
        if asset.category not in _CASH_CATEGORIES:
            raise DomainError("paid_from_asset_id must refer to a bank or cash asset")

    previous_paid = bill.paid_amount_paise
    withdrawal_delta = paid_amount_paise - previous_paid

    bill.paid_amount_paise = paid_amount_paise
    bill.paid_on = paid_on
    bill.paid_via_app = _normalize_optional(paid_via_app)
    bill.paid_from_asset_id = paid_from_asset_id
    bill.status = _compute_bill_status(bill.statement_amount_paise, paid_amount_paise)

    await record_activity(
        session,
        household_id=household_id,
        action="credit_card_bill.paid",
        summary=f"Recorded payment for {card.name} ({bill.billing_month}): {bill.status}",
        entity_type="credit_card_bill",
        entity_id=bill.id,
    )

    if asset is not None and withdrawal_delta > 0:
        await session.flush()
        await cash_ledger.add_entry(
            session,
            asset.id,
            household_id,
            CashTransactionCreate(
                kind="withdrawal",
                amount_paise=withdrawal_delta,
                on=paid_on,
                counterparty=card.name,
                note=f"Credit card bill {bill.billing_month}",
            ),
        )
    else:
        await session.commit()

    await session.refresh(bill)
    splits = await _get_bill_splits(session, bill.id)
    return _bill_to_out(bill, splits)


async def delete_bill(
    session: AsyncSession,
    household_id: int,
    bill_id: int,
) -> None:
    bill = await _get_bill(session, bill_id, household_id)
    await session.execute(
        delete(CreditCardBillSplit).where(CreditCardBillSplit.bill_id == bill.id)
    )
    await session.delete(bill)
    await record_activity(
        session,
        household_id=household_id,
        action="credit_card_bill.deleted",
        summary=f"Deleted credit card bill for {bill.billing_month}",
        entity_type="credit_card_bill",
        entity_id=bill.id,
    )
    await session.commit()
