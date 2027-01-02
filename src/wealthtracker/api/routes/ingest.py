"""Read-only IMAP email ingest, SMS/webhook receiver, and pending transaction inbox routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import (
    get_current_household,
    get_current_owner,
    get_current_user,
    get_session,
)
from wealthtracker.auth.secrets import encrypt_imap_password
from wealthtracker.config import Settings
from wealthtracker.models import ImapConfig, PendingTransaction, User
from wealthtracker.schemas import (
    ImapConfigOut,
    ImapConfigUpsert,
    ImapTestIn,
    ImapTestOut,
    IngestMessageIn,
    IngestMessageOut,
    IngestPollOut,
    IngestStatusOut,
    PendingConfirmIn,
    PendingConfirmOut,
    PendingIgnoreAllOut,
    PendingTransactionOut,
    PendingTransactionStatus,
)
from wealthtracker.services import expenses as expenses_service
from wealthtracker.services import imap_poller as imap_poller_service
from wealthtracker.services import income as income_service
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])

_MAX_MESSAGE_BODY_BYTES = 16 * 1024
_MAX_PENDING_LIST = 200


@router.get("/status", response_model=IngestStatusOut)
async def get_ingest_status(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> IngestStatusOut:
    """Return safe, non-secret IMAP ingest status and pending inbox count."""
    settings = Settings()
    resolved = await imap_poller_service.resolve_imap_settings(
        session, user.household_id, settings
    )
    pending = await imap_poller_service.count_pending(session, user.household_id)
    return imap_poller_service.get_ingest_status(
        settings, pending_count=pending, resolved=resolved
    )


@router.get("/config", response_model=ImapConfigOut)
async def get_imap_config(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ImapConfigOut:
    """Return effective IMAP configuration (owner-only, password never returned)."""
    settings = Settings()
    resolved = await imap_poller_service.resolve_imap_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.put("/config", response_model=ImapConfigOut)
async def save_imap_config(
    payload: ImapConfigUpsert,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ImapConfigOut:
    """Create or update household IMAP configuration with encrypted app password."""
    settings = Settings()
    host = payload.host.strip()
    username = payload.username.strip()
    folder = payload.folder.strip() or "INBOX"
    sender_allowlist = (
        payload.sender_allowlist.strip() or None if payload.sender_allowlist else None
    )
    if not host or not username:
        raise DomainError("IMAP host and username are required")

    row = await session.scalar(
        select(ImapConfig).where(ImapConfig.household_id == user.household_id)
    )
    submitted_pw = payload.password.strip() if payload.password is not None else ""
    if row is None:
        if not submitted_pw:
            raise DomainError("App password is required when configuring IMAP")
        row = ImapConfig(
            household_id=user.household_id,
            enabled=payload.enabled,
            host=host,
            port=payload.port,
            username=username,
            password_enc=encrypt_imap_password(submitted_pw, settings.secret_key),
            folder=folder,
            poll_interval_minutes=payload.poll_interval_minutes,
            lookback_days=payload.lookback_days,
            sender_allowlist=sender_allowlist,
            updated_at=datetime.now(UTC),
        )
        session.add(row)
    else:
        row.enabled = payload.enabled
        row.host = host
        row.port = payload.port
        row.username = username
        if submitted_pw:
            row.password_enc = encrypt_imap_password(submitted_pw, settings.secret_key)
        elif not row.password_enc:
            raise DomainError("App password is required when configuring IMAP")
        row.folder = folder
        row.poll_interval_minutes = payload.poll_interval_minutes
        row.lookback_days = payload.lookback_days
        row.sender_allowlist = sender_allowlist
        row.updated_at = datetime.now(UTC)

    await session.commit()
    resolved = await imap_poller_service.resolve_imap_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.delete("/config", response_model=ImapConfigOut)
async def delete_imap_config(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ImapConfigOut:
    """Remove saved UI IMAP configuration (falls back to .env if configured)."""
    settings = Settings()
    row = await session.scalar(
        select(ImapConfig).where(ImapConfig.household_id == user.household_id)
    )
    if row is not None:
        await session.delete(row)
        await session.commit()
    resolved = await imap_poller_service.resolve_imap_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.post("/config/test", response_model=ImapTestOut)
async def test_imap_config(
    payload: ImapTestIn | None = None,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ImapTestOut:
    """Test supplied IMAP credentials or saved config in read-only mode."""
    settings = Settings()
    saved = await imap_poller_service.resolve_imap_settings(
        session, user.household_id, settings
    )
    body = payload or ImapTestIn()
    host = body.host.strip() if body.host and body.host.strip() else saved.host
    port = body.port if body.port is not None else saved.port
    username = (
        body.username.strip() if body.username and body.username.strip() else saved.username
    )
    password = (
        body.password.strip() if body.password and body.password.strip() else saved.password
    )
    folder = body.folder.strip() if body.folder and body.folder.strip() else saved.folder
    candidate = imap_poller_service.ResolvedImapConfig(
        source=saved.source,
        enabled=saved.enabled,
        host=host,
        port=port,
        username=username,
        password=password,
        folder=folder,
        poll_interval_minutes=saved.poll_interval_minutes,
        lookback_days=saved.lookback_days,
        sender_allowlist=saved.sender_allowlist,
    )
    return await imap_poller_service.test_imap_connection(candidate)


@router.post("/poll", response_model=IngestPollOut)
async def trigger_imap_poll(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> IngestPollOut:
    """Trigger an immediate read-only IMAP poll for the current household."""
    settings = Settings()
    return await imap_poller_service.poll_household_imap(
        session, user.household_id, settings
    )


@router.get("/pending", response_model=list[PendingTransactionOut])
async def list_pending_transactions(
    status: PendingTransactionStatus | Literal["all"] = Query(default="pending"),
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[PendingTransaction]:
    query = select(PendingTransaction).where(
        PendingTransaction.household_id == household_id
    )
    if status != "all":
        query = query.where(PendingTransaction.status == status)
    query = query.order_by(
        PendingTransaction.occurred_on.desc(),
        PendingTransaction.id.desc(),
    ).limit(_MAX_PENDING_LIST)
    return list((await session.execute(query)).scalars().all())


@router.post("/pending/{pending_id}/confirm", response_model=PendingConfirmOut)
async def confirm_pending_transaction(
    pending_id: int,
    payload: PendingConfirmIn | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> PendingConfirmOut:
    """Confirm a pending transaction into an Expense (debit) or IncomeEntry (credit)."""
    row = await session.scalar(
        select(PendingTransaction).where(
            PendingTransaction.id == pending_id,
            PendingTransaction.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Pending transaction not found")
    if row.status != "pending":
        raise ConflictError(f"Transaction is already {row.status}")

    edit = payload or PendingConfirmIn()
    direction = edit.direction or row.direction
    merchant = (edit.merchant or row.merchant).strip()
    if not merchant:
        raise DomainError("Merchant / label is required")
    amount_paise = edit.amount_paise if edit.amount_paise is not None else row.amount_paise
    occurred_on = edit.occurred_on if edit.occurred_on is not None else row.occurred_on
    payment_method = edit.payment_method or row.payment_method or "upi"
    category_id = (
        edit.category_id
        if "category_id" in edit.model_fields_set
        else row.suggested_category_id
    )

    expense_id: int | None = None
    income_entry_id: int | None = None

    if direction == "debit":
        expense = await expenses_service.create_expense(
            session,
            household_id,
            on=occurred_on,
            label=merchant,
            amount_paise=amount_paise,
            category_id=category_id,
            owner=edit.owner,
            payment_method=payment_method,
            credit_card_id=edit.credit_card_id,
            note=edit.note,
            source="import",
            external_ref=f"pending:{row.id}:{row.fingerprint[:24]}",
            commit=False,
        )
        expense_id = expense.id
        row.linked_expense_id = expense.id
    else:
        month_key = occurred_on.strftime("%Y-%m")
        income_category = (edit.income_category or "other").strip().lower()
        income_entry = await income_service.create_income_entry(
            session,
            household_id,
            month=month_key,
            label=merchant[:120],
            amount_paise=amount_paise,
            category=income_category,
            owner=edit.owner,
            received_on=occurred_on,
            note=edit.note,
        )
        income_entry_id = income_entry.id
        # Re-fetch row after income service commit.
        row = await session.scalar(
            select(PendingTransaction).where(
                PendingTransaction.id == pending_id,
                PendingTransaction.household_id == household_id,
            )
        )
        if row is None:
            raise NotFoundError("Pending transaction not found")
        row.linked_income_entry_id = income_entry_id

    row.status = "confirmed"
    row.direction = direction
    row.merchant = merchant[:200]
    row.amount_paise = amount_paise
    row.occurred_on = occurred_on
    row.payment_method = payment_method
    row.raw_snippet = None
    row.resolved_at = datetime.now(UTC)

    await session.commit()
    await session.refresh(row)

    return PendingConfirmOut(
        pending=PendingTransactionOut.model_validate(row),
        expense_id=expense_id,
        income_entry_id=income_entry_id,
    )


@router.post("/pending/ignore-all", response_model=PendingIgnoreAllOut)
async def ignore_all_pending_transactions(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> PendingIgnoreAllOut:
    """Ignore all pending transactions for the household and clear their raw snippets."""
    now = datetime.now(UTC)
    result = await session.execute(
        update(PendingTransaction)
        .where(
            PendingTransaction.household_id == household_id,
            PendingTransaction.status == "pending",
        )
        .values(status="ignored", raw_snippet=None, resolved_at=now)
    )
    await session.commit()
    return PendingIgnoreAllOut(ignored_count=int(result.rowcount or 0))  # type: ignore[attr-defined]


@router.post("/pending/{pending_id}/ignore", response_model=PendingTransactionOut)
async def ignore_pending_transaction(
    pending_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> PendingTransaction:
    """Ignore a pending transaction and clear its raw snippet."""
    row = await session.scalar(
        select(PendingTransaction).where(
            PendingTransaction.id == pending_id,
            PendingTransaction.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Pending transaction not found")
    if row.status != "pending":
        raise ConflictError(f"Transaction is already {row.status}")

    row.status = "ignored"
    row.raw_snippet = None
    row.resolved_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(row)
    return row


@router.post("/message", response_model=IngestMessageOut)
async def ingest_message_webhook(
    request: Request,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> IngestMessageOut:
    """Receive an SMS or email alert from Tasker, MacroDroid, or iOS Shortcuts (max 16 KB)."""
    raw = await request.body()
    if len(raw) > _MAX_MESSAGE_BODY_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Message payload exceeds the 16 KB limit",
        )
    try:
        payload = IngestMessageIn.model_validate_json(raw)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="Invalid ingest message payload",
        ) from exc

    row, created, dropped = await imap_poller_service.ingest_message_text(
        session,
        household_id,
        source=payload.source,
        body=payload.body,
        subject=payload.subject,
        sender=payload.sender,
        is_html=payload.is_html,
        fallback_date=payload.received_on,
    )
    if dropped:
        return IngestMessageOut(status="dropped", pending=None)
    if created and row is not None:
        return IngestMessageOut(
            status="queued",
            pending=PendingTransactionOut.model_validate(row),
        )
    return IngestMessageOut(
        status="duplicate",
        pending=PendingTransactionOut.model_validate(row) if row is not None else None,
    )
