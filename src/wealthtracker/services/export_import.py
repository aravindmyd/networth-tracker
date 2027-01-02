"""Household export and import (JSON backup/restore and CSV module exports).

JSON export is a versioned representation of the current household's ledger (excluding
auth/machine data, global metal rates and reduced activity detail: entity references and
before/after payloads are not exported). Import supports two explicit modes:

- ``merge`` (default): non-destructive; reuses/adds owners, skips existing custom views,
  upserts income by (month, owner), updates unlocked snapshots by month, and appends assets,
  loans, policies and their history as new records.
- ``replace``: destructive full restore of the current household's ledger (owners, custom
  views, assets + ledgers/valuations/disposals, loans + schedules/payments, insurance
  policies + premiums, income, snapshots and activity summaries). Login users, sessions and
  agent tokens are never exported or deleted; global metal rates are never touched.

CSV exports are flat, per-module files with integer paise amounts, ISO dates and JSON-encoded
nested fields; cells that could be interpreted as spreadsheet formulas are prefixed with ``'``.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.domain.amortization import (
    MAX_LOAN_TENURE_MONTHS,
    ScheduleLine,
    StoredPaymentSplit,
    infer_legacy_explicit_splits,
)
from wealthtracker.domain.credit_cards import compute_own_pocket_paise
from wealthtracker.domain.dates import business_today
from wealthtracker.domain.deposits import (
    DEPOSIT_CATEGORIES,
    DepositValidationError,
    compute_deposit_summary,
    normalize_deposit_details,
)
from wealthtracker.domain.investments import InvestmentEntry, replay
from wealthtracker.domain.money import MAX_MONEY_PAISE, paise
from wealthtracker.domain.real_estate import (
    RealEstateValidationError,
    normalize_real_estate_details,
    real_estate_value_paise,
)
from wealthtracker.domain.units_nav import (
    UnitsNavError,
    compute_units_nav_value_paise,
    format_decimal_plain,
    parse_units_nav_pair,
)
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    AssetImage,
    AssetValuation,
    BusinessTransaction,
    CreditCard,
    CreditCardBill,
    CreditCardBillSplit,
    CustomView,
    Disposal,
    EntityDocument,
    Expense,
    ExpenseCategory,
    Goal,
    GoalLink,
    Household,
    IncomeRecord,
    InsurancePolicy,
    InvestmentTransaction,
    Loan,
    LoanPayment,
    LoanScheduleItem,
    MetalRate,
    MonthlySnapshot,
    Owner,
    PremiumPayment,
    User,
)
from wealthtracker.schemas import (
    EXPORT_FORMAT,
    EXPORT_VERSION,
    ExportActivity,
    ExportAsset,
    ExportAssetImage,
    ExportBusinessTransaction,
    ExportCreditCard,
    ExportCreditCardBill,
    ExportCreditCardBillSplit,
    ExportCustomView,
    ExportDisposal,
    ExportDocument,
    ExportExpense,
    ExportExpenseCategory,
    ExportGoal,
    ExportGoalLink,
    ExportHousehold,
    ExportIncome,
    ExportInvestmentTransaction,
    ExportLoan,
    ExportLoanPayment,
    ExportOwner,
    ExportPayload,
    ExportPolicy,
    ExportPremiumPayment,
    ExportScheduleItem,
    ExportSnapshot,
    ExportValuation,
    ImportResult,
)
from wealthtracker.services import asset_images as asset_images_service
from wealthtracker.services import assets as assets_service
from wealthtracker.services import entity_documents as entity_documents_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import (
    DomainError,
    NotFoundError,
    RestoreOutcomeUnconfirmedError,
)
from wealthtracker.services.expenses import (
    VALID_BUCKETS,
    VALID_PAYMENT_METHODS,
    VALID_SOURCES,
)

ImportMode = Literal["merge", "replace"]
MAX_OWNER_NAME_LENGTH = 80
MAX_IMPORT_ROWS = 100_000
INT64_MAX = 2**63 - 1
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_ASSET_CATEGORIES = {
    "business",
    "real_estate",
    "nps",
    "epf",
    "fd",
    "rd",
    "gold",
    "silver",
    "jewellery",
    "stocks",
    "mutual_funds",
    "bank",
    "cash",
    "other",
}
_INVESTMENT_CATEGORIES = ("nps", "epf", "stocks", "mutual_funds")
_ASSET_STATUSES = {"active", "sold", "archived"}
_LOAN_TYPES = {"personal", "shop", "gold", "other"}
_LOAN_STATUSES = {"active", "closed"}
_POLICY_CATEGORIES = {"life", "health", "vehicle", "other"}
_POLICY_FREQUENCIES = {
    "monthly",
    "quarterly",
    "half_yearly",
    "semi_annual",
    "annual",
    "yearly",
    "biennial",
    "triennial",
}
_POLICY_STATUSES = {"active", "lapsed", "matured", "cancelled"}
_BUSINESS_KINDS = {"investment", "profit", "capital_withdrawal"}
_INVESTMENT_KINDS = {"investment", "redemption", "value_update"}
_LIST_LIMITS = {
    "owners": 1000,
    "custom_views": 1000,
    "assets": 20000,
    "loans": 10000,
    "insurance_policies": 10000,
    "income": 20000,
    "snapshots": 5000,
    "goals": 1000,
    "expense_categories": 500,
    "expenses": 50000,
    "credit_cards": 1000,
    "credit_card_bills": 50000,
    "activity": 50000,
}
_PER_ASSET_LIMITS = {
    "owner_allocations": 100,
    "images": 50,
    "documents": 100,
    "valuations": 10000,
    "disposals": 2000,
    "business_transactions": 50000,
    "investment_transactions": 50000,
}
_PER_LOAN_LIMITS = {"schedule": 5000, "payments": 50000, "documents": 100}
_PER_POLICY_LIMITS = {"premiums": 50000, "documents": 100}
_PER_GOAL_LIMITS = {"links": 100}
_PER_CREDIT_CARD_BILL_LIMITS = {"splits": 100}
_CREDIT_CARD_STATUSES = {"active", "closed"}
_BILL_STATUSES = {"unpaid", "partial", "paid"}
_BILL_PAID_FROM_CATEGORIES = {"bank", "cash"}
_SAFE_RESTORED_MEDIA_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:jpg|png|webp|pdf|txt)$")


@dataclass(frozen=True)
class StagedMediaFile:
    """One validated media file ready to be installed during a full restore."""

    kind: Literal["asset_image", "entity_document"]
    entity_type: Literal["asset", "loan", "insurance_policy"]
    entity_index: int
    media_index: int
    source_path: Path
    filename: str
    original_name: str
    content_type: str
    size_bytes: int
    sort_order: int = 0
    uploaded_by: str | None = None
    created_at: datetime | None = None


class MediaRestorePlan:
    """Validated staged media files installed before a replace import transaction.

    Files are copied into private 0700/0600 targets with O_EXCL before the DB transaction
    starts so copies never hold a transaction open. On any DB or filesystem error,
    ``cleanup_installed`` unlinks only the newly installed files; existing household files
    are left untouched until commit succeeds. ``preserve_installed`` keeps new files for
    manual reconciliation when a commit acknowledgement is ambiguous/unconfirmed.
    """

    def __init__(self, uploads_dir: str | Path, files: list[StagedMediaFile]) -> None:
        self.uploads_dir = Path(uploads_dir)
        self.files = list(files)
        self._installed: list[Path] = []
        self._install_complete = False
        self._preserve_installed = False
        self._by_entity: dict[tuple[str, int], list[StagedMediaFile]] = {}
        for item in self.files:
            self._by_entity.setdefault((item.entity_type, item.entity_index), []).append(item)

    @property
    def is_installed(self) -> bool:
        return self._install_complete

    def files_for(
        self, entity_type: Literal["asset", "loan", "insurance_policy"], entity_index: int
    ) -> list[StagedMediaFile]:
        return self._by_entity.get((entity_type, entity_index), [])

    def preserve_installed(self) -> None:
        """Keep newly installed files on disk for reconciliation (ambiguous commit)."""
        self._preserve_installed = True

    def install(self) -> None:
        """Copy validated staged files into the live uploads tree with private permissions."""
        if self._install_complete:
            return
        if not self.files:
            self._install_complete = True
            return
        base = self.uploads_dir.expanduser().resolve()
        if base.exists() and not base.is_dir():
            raise OSError(f"uploads path is not a directory: {base}")
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(base, 0o700)
        docs = base / "documents"
        if docs.is_symlink() or (docs.exists() and not docs.is_dir()):
            raise OSError(f"document storage path is not a directory: {docs}")
        if any(item.kind == "entity_document" for item in self.files):
            docs.mkdir(mode=0o700, exist_ok=True)
            with contextlib.suppress(OSError):
                os.chmod(docs, 0o700)
            if docs.resolve().parent != base:
                raise OSError("document storage directory escapes uploads directory")
        for item in self.files:
            if not _SAFE_RESTORED_MEDIA_NAME_RE.fullmatch(item.filename):
                raise OSError("unsafe restored media filename")
            target_dir = docs if item.kind == "entity_document" else base
            target = (target_dir / item.filename).resolve()
            if target.parent != target_dir.resolve():
                raise OSError("restored media path escapes uploads directory")
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            self._installed.append(target)
            handle = None
            try:
                handle = os.fdopen(fd, "wb")
                with handle as out_handle, item.source_path.open("rb") as src_handle:
                    shutil.copyfileobj(src_handle, out_handle, length=64 * 1024)
            except Exception:
                if handle is None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                raise
            with contextlib.suppress(OSError):
                os.chmod(target, 0o600)
        self._install_complete = True

    def cleanup_installed(self) -> None:
        """Remove only files newly installed by this plan (never pre-existing files)."""
        if self._preserve_installed:
            self._installed.clear()
            self._install_complete = False
            return
        for path in reversed(self._installed):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        self._installed.clear()
        self._install_complete = False


_COMMIT_PROBE_ATTEMPTS = 4
_COMMIT_PROBE_DELAY_SECONDS = 0.05


async def _rollback_session_best_effort(session: AsyncSession) -> bool:
    """Roll back a request session; returns True only when rollback was confirmed.

    A failed rollback still attempts ``session.close()`` to release the connection and
    returns False; commit-failure handling also requires fresh-session probes to confirm no
    restored rows/audit before treating a failed commit as not committed.
    """
    with anyio.CancelScope(shield=True):
        try:
            await session.rollback()
            return True
        except Exception:
            with contextlib.suppress(Exception):
                await session.close()
            return False
    return False


async def _cleanup_installed_media(media_plan: MediaRestorePlan | None) -> None:
    if media_plan is None:
        return
    with anyio.CancelScope(shield=True):
        try:
            await anyio.to_thread.run_sync(
                media_plan.cleanup_installed, abandon_on_cancel=False
            )
        except Exception:
            with contextlib.suppress(Exception):
                media_plan.cleanup_installed()


async def _rollback_and_cleanup_media(
    session: AsyncSession, media_plan: MediaRestorePlan | None
) -> None:
    with anyio.CancelScope(shield=True):
        await _rollback_session_best_effort(session)
        await _cleanup_installed_media(media_plan)


async def _probe_restore_commit_once(
    household_id: int,
    completion_event_id: int | None,
    media_plan: MediaRestorePlan | None,
) -> bool:
    """Return True when a fresh DB session sees the restored rows/audit committed."""
    probe_factory = session_factory()
    async with probe_factory() as probe:
        if completion_event_id is not None:
            found = await probe.scalar(
                select(ActivityEvent.id).where(
                    ActivityEvent.id == completion_event_id,
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action == "household.full_restore_completed",
                )
            )
            return found is not None
        if media_plan is not None and media_plan.files:
            filenames = [item.filename for item in media_plan.files]
            image_count = await probe.scalar(
                select(func.count())
                .select_from(AssetImage)
                .where(AssetImage.filename.in_(filenames))
            )
            doc_count = await probe.scalar(
                select(func.count())
                .select_from(EntityDocument)
                .where(EntityDocument.filename.in_(filenames))
            )
            return (image_count or 0) + (doc_count or 0) > 0
        return False


async def _confirm_restore_commit(
    household_id: int,
    completion_event_id: int | None,
    media_plan: MediaRestorePlan | None,
) -> Literal["committed", "not_committed", "unknown"]:
    """Retry a fresh-session commit probe with a short bounded wait.

    A single immediate absence is not proof of rollback because a commit can still land
    just after the acknowledgement error. Retry several times with a short sleep and return
    ``"committed"`` only when a probe positively observes the restored rows/audit. Any
    absence, probe error or other outcome is not treated as proof of non-commit: commit
    exceptions are conservatively handled as unconfirmed (newly installed files preserved),
    regardless of whether the DBAPI/dialect reports the SQLAlchemy transaction as ended.
    """
    probe_failed = False
    for attempt in range(_COMMIT_PROBE_ATTEMPTS):
        try:
            with anyio.CancelScope(shield=True):
                if await _probe_restore_commit_once(
                    household_id, completion_event_id, media_plan
                ):
                    return "committed"
        except Exception:
            probe_failed = True
        if attempt < _COMMIT_PROBE_ATTEMPTS - 1:
            with anyio.CancelScope(shield=True):
                await anyio.sleep(_COMMIT_PROBE_DELAY_SECONDS)
    if probe_failed:
        return "unknown"
    return "not_committed"


def _canonical_decimal(value: Decimal | None) -> Decimal | None:
    text = format_decimal_plain(value)
    return Decimal(text) if text is not None else None


def _has_real_estate_rate_details(details: object) -> bool:
    """Whether details carry rate fields that require strict real-estate validation."""
    if not isinstance(details, dict):
        return False
    return details.get("rate_paise_per_sqft") is not None or details.get(
        "rate_history"
    ) is not None

CSV_EXPORT_MODULES = (
    "assets",
    "valuations",
    "loans",
    "loan_payments",
    "insurance",
    "premiums",
    "income",
    "expenses",
    "credit_cards",
    "credit_card_bills",
    "business_transactions",
    "investment_transactions",
    "snapshots",
    "owners",
    "custom_views",
    "goals",
)

_CSV_HEADERS: dict[str, list[str]] = {
    "assets": [
        "id",
        "category",
        "name",
        "status",
        "acquired_on",
        "valuation_on",
        "invested_paise",
        "current_value_paise",
        "monthly_investment_paise",
        "units",
        "nav_paise",
        "owner_allocations",
        "notes",
        "details",
    ],
    "valuations": ["id", "asset_id", "asset_name", "on", "value_paise", "source", "note"],
    "loans": [
        "id",
        "type",
        "name",
        "lender",
        "owner",
        "principal_paise",
        "annual_rate_pct",
        "tenure_months",
        "emi_paise",
        "first_due_on",
        "start_on",
        "maturity_on",
        "opening_paid_instalments",
        "outstanding_principal_paise",
        "remaining_total_paise",
        "status",
        "closed_on",
        "closure_type",
        "collateral",
    ],
    "loan_payments": [
        "id",
        "loan_id",
        "loan_name",
        "on",
        "amount_paise",
        "principal_paise",
        "interest_paise",
        "fees_paise",
        "mode",
        "note",
        "is_prepayment",
    ],
    "insurance": [
        "id",
        "category",
        "name",
        "owner",
        "insurer",
        "policy_no",
        "covered",
        "sum_insured_paise",
        "premium_paise",
        "frequency",
        "next_due_on",
        "status",
        "due_rule",
    ],
    "premiums": ["id", "policy_id", "policy_name", "on", "amount_paise", "period_covered", "note"],
    "income": ["id", "month", "owner", "take_home_paise"],
    "expenses": [
        "id",
        "on",
        "label",
        "amount_paise",
        "category_id",
        "category_name",
        "owner",
        "payment_method",
        "asset_id",
        "asset_name",
        "credit_card_id",
        "credit_card_name",
        "note",
        "source",
        "external_ref",
    ],
    "credit_cards": [
        "id",
        "name",
        "issuer",
        "last4",
        "owner",
        "credit_limit_paise",
        "statement_day",
        "due_day",
        "annual_fee_paise",
        "fee_waiver_spend_paise",
        "fee_renewal_month",
        "notes",
        "status",
        "closed_on",
    ],
    "credit_card_bills": [
        "id",
        "credit_card_id",
        "credit_card_name",
        "billing_month",
        "statement_date",
        "due_date",
        "statement_amount_paise",
        "paid_amount_paise",
        "paid_on",
        "paid_via_app",
        "paid_from_asset_id",
        "paid_from_asset_name",
        "status",
        "note",
        "own_pocket_paise",
        "splits",
    ],
    "business_transactions": [
        "id",
        "asset_id",
        "asset_name",
        "kind",
        "owner",
        "on",
        "amount_paise",
        "reinvested_paise",
        "note",
    ],
    "investment_transactions": [
        "id",
        "asset_id",
        "asset_name",
        "kind",
        "on",
        "amount_paise",
        "units",
        "nav_paise",
        "note",
    ],
    "snapshots": [
        "id",
        "month",
        "source",
        "assets_paise",
        "liabilities_paise",
        "net_worth_paise",
        "invested_paise",
        "note",
        "locked",
    ],
    "owners": ["id", "name", "active"],
    "custom_views": ["id", "name", "members"],
    "goals": [
        "id",
        "name",
        "target_amount_paise",
        "target_date",
        "owner",
        "status",
        "notes",
        "sort_order",
        "links",
    ],
}


# ---------------------------------------------------------------------------
# Export helpers
# ---------------------------------------------------------------------------


async def _rows_by_key(
    session: AsyncSession, model: Any, column: Any, keys: list[int], order_by: Any
) -> dict[int, list[Any]]:
    grouped: dict[int, list[Any]] = {key: [] for key in keys}
    if not keys:
        return grouped
    rows = (
        (
            await session.execute(
                select(model).where(column.in_(keys)).order_by(*order_by)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        grouped.setdefault(getattr(row, column.key), []).append(row)
    return grouped


async def build_export(session: AsyncSession, household_id: int) -> ExportPayload:
    """Build the full JSON export for a household (excluding auth/machine data)."""
    household = await session.get(Household, household_id)
    if household is None:
        raise NotFoundError("household not found")

    owners = list(
        (
            await session.execute(
                select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
            )
        )
        .scalars()
        .all()
    )
    views = list(
        (
            await session.execute(
                select(CustomView)
                .where(CustomView.household_id == household_id)
                .order_by(CustomView.id)
            )
        )
        .scalars()
        .all()
    )
    assets = list(
        (
            await session.execute(
                select(Asset).where(Asset.household_id == household_id).order_by(Asset.id)
            )
        )
        .scalars()
        .all()
    )
    asset_ids = [asset.id for asset in assets]
    valuations = await _rows_by_key(
        session,
        AssetValuation,
        AssetValuation.asset_id,
        asset_ids,
        [AssetValuation.on, AssetValuation.id],
    )
    disposals = await _rows_by_key(
        session,
        Disposal,
        Disposal.asset_id,
        asset_ids,
        [Disposal.on, Disposal.id],
    )
    business_txns = await _rows_by_key(
        session,
        BusinessTransaction,
        BusinessTransaction.asset_id,
        asset_ids,
        [BusinessTransaction.on, BusinessTransaction.id],
    )
    investment_txns = await _rows_by_key(
        session,
        InvestmentTransaction,
        InvestmentTransaction.asset_id,
        asset_ids,
        [InvestmentTransaction.on, InvestmentTransaction.id],
    )
    asset_images = await _rows_by_key(
        session,
        AssetImage,
        AssetImage.asset_id,
        asset_ids,
        [AssetImage.sort_order, AssetImage.id],
    )
    document_rows = (
        (
            await session.execute(
                select(EntityDocument)
                .where(EntityDocument.household_id == household_id)
                .order_by(EntityDocument.created_at, EntityDocument.id)
            )
        )
        .scalars()
        .all()
    )
    documents_by_asset: dict[int, list[ExportDocument]] = {}
    documents_by_loan: dict[int, list[ExportDocument]] = {}
    documents_by_policy: dict[int, list[ExportDocument]] = {}
    for row in document_rows:
        exported_document = ExportDocument(
            original_name=row.original_name,
            content_type=row.content_type,
            size_bytes=int(row.size_bytes or 0),
            uploaded_by=row.uploaded_by,
            created_at=row.created_at,
        )
        if row.asset_id is not None:
            documents_by_asset.setdefault(row.asset_id, []).append(exported_document)
        elif row.loan_id is not None:
            documents_by_loan.setdefault(row.loan_id, []).append(exported_document)
        elif row.insurance_policy_id is not None:
            documents_by_policy.setdefault(row.insurance_policy_id, []).append(
                exported_document
            )

    export_assets: list[ExportAsset] = []
    for asset in assets:
        effective_current, effective_invested = assets_service.effective_asset_values(asset)
        export_assets.append(
            ExportAsset(
                category=asset.category,
                name=asset.name,
                owner_allocations=dict(asset.owner_allocations or {}),
                acquired_on=asset.acquired_on,
                invested_paise=effective_invested,
                current_value_paise=effective_current,
                monthly_investment_paise=int(asset.monthly_investment_paise or 0),
                units=_canonical_decimal(asset.units),
                nav_paise=_canonical_decimal(asset.nav_paise),
                valuation_on=asset.valuation_on,
                status=asset.status,
                notes=asset.notes,
                details=dict(asset.details or {}),
                images=[
                    ExportAssetImage(
                        original_name=row.original_name,
                        content_type=row.content_type,
                        size_bytes=int(row.size_bytes or 0),
                        sort_order=int(row.sort_order or 0),
                        created_at=row.created_at,
                    )
                    for row in asset_images.get(asset.id, [])
                ],
                documents=documents_by_asset.get(asset.id, []),
                valuations=[
                    ExportValuation(
                        on=row.on,
                        value_paise=int(row.value_paise),
                        source=row.source,
                        note=row.note,
                    )
                    for row in valuations.get(asset.id, [])
                ],
                disposals=[
                    ExportDisposal(
                        on=row.on,
                        quantity_sold=row.quantity_sold,
                        proceeds_paise=int(row.proceeds_paise),
                        expenses_paise=int(row.expenses_paise or 0),
                        cost_basis_paise=int(row.cost_basis_paise or 0),
                        note=row.note,
                    )
                    for row in disposals.get(asset.id, [])
                ],
                business_transactions=[
                    ExportBusinessTransaction(
                        kind=row.kind,
                        owner=row.owner,
                        on=row.on,
                        amount_paise=int(row.amount_paise),
                        reinvested_paise=int(row.reinvested_paise or 0),
                        note=row.note,
                    )
                    for row in business_txns.get(asset.id, [])
                ],
                investment_transactions=[
                    ExportInvestmentTransaction(
                        kind=row.kind,
                        on=row.on,
                        amount_paise=int(row.amount_paise),
                        units=_canonical_decimal(row.units),
                        nav_paise=_canonical_decimal(row.nav_paise),
                        note=row.note,
                    )
                    for row in investment_txns.get(asset.id, [])
                ],
            )
        )

    loans = list(
        (
            await session.execute(
                select(Loan).where(Loan.household_id == household_id).order_by(Loan.id)
            )
        )
        .scalars()
        .all()
    )
    loan_ids = [loan.id for loan in loans]
    schedules = await _rows_by_key(
        session,
        LoanScheduleItem,
        LoanScheduleItem.loan_id,
        loan_ids,
        [LoanScheduleItem.number, LoanScheduleItem.id],
    )
    payments = await _rows_by_key(
        session,
        LoanPayment,
        LoanPayment.loan_id,
        loan_ids,
        [LoanPayment.on, LoanPayment.id],
    )
    export_loans = [
        ExportLoan(
            type=loan.type,
            name=loan.name,
            lender=loan.lender,
            owner=loan.owner,
            principal_paise=int(loan.principal_paise),
            annual_rate_pct=Decimal(loan.annual_rate_pct),
            tenure_months=int(loan.tenure_months),
            emi_paise=int(loan.emi_paise),
            base_tenure_months=int(loan.base_tenure_months),
            base_emi_paise=int(loan.base_emi_paise),
            first_due_on=loan.first_due_on,
            start_on=loan.start_on,
            maturity_on=loan.maturity_on,
            opening_paid_instalments=int(loan.opening_paid_instalments),
            outstanding_principal_paise=int(loan.outstanding_principal_paise),
            remaining_total_paise=int(loan.remaining_total_paise),
            status=loan.status,
            closed_on=loan.closed_on,
            closure_type=loan.closure_type,
            collateral=dict(loan.collateral or {}),
            schedule=[
                ExportScheduleItem(
                    number=int(item.number),
                    due_on=item.due_on,
                    emi_paise=int(item.emi_paise),
                    principal_paise=int(item.principal_paise),
                    interest_paise=int(item.interest_paise),
                    balance_paise=int(item.balance_paise),
                )
                for item in schedules.get(loan.id, [])
            ],
            payments=[
                ExportLoanPayment(
                    on=payment.on,
                    amount_paise=int(payment.amount_paise),
                    principal_paise=int(payment.principal_paise),
                    interest_paise=int(payment.interest_paise),
                    fees_paise=int(payment.fees_paise),
                    mode=payment.mode,
                    note=payment.note,
                    is_prepayment=bool(payment.is_prepayment),
                    recast_snapshot=payment.recast_snapshot,
                    split_explicit=bool(payment.split_explicit),
                )
                for payment in payments.get(loan.id, [])
            ],
            documents=documents_by_loan.get(loan.id, []),
        )
        for loan in loans
    ]

    policies = list(
        (
            await session.execute(
                select(InsurancePolicy)
                .where(InsurancePolicy.household_id == household_id)
                .order_by(InsurancePolicy.id)
            )
        )
        .scalars()
        .all()
    )
    policy_ids = [policy.id for policy in policies]
    premiums = await _rows_by_key(
        session,
        PremiumPayment,
        PremiumPayment.policy_id,
        policy_ids,
        [PremiumPayment.on, PremiumPayment.id],
    )
    export_policies = [
        ExportPolicy(
            category=policy.category,
            name=policy.name,
            owner=policy.owner,
            insurer=policy.insurer,
            policy_no=policy.policy_no,
            covered=policy.covered,
            sum_insured_paise=(
                int(policy.sum_insured_paise) if policy.sum_insured_paise is not None else None
            ),
            premium_paise=int(policy.premium_paise),
            frequency=policy.frequency,
            due_rule=dict(policy.due_rule or {}),
            next_due_on=policy.next_due_on,
            status=policy.status,
            premiums=[
                ExportPremiumPayment(
                    on=row.on,
                    amount_paise=int(row.amount_paise),
                    period_covered=row.period_covered,
                    note=row.note,
                )
                for row in premiums.get(policy.id, [])
            ],
            documents=documents_by_policy.get(policy.id, []),
        )
        for policy in policies
    ]

    income_rows = list(
        (
            await session.execute(
                select(IncomeRecord)
                .where(IncomeRecord.household_id == household_id)
                .order_by(IncomeRecord.month, IncomeRecord.id)
            )
        )
        .scalars()
        .all()
    )
    snapshot_rows = list(
        (
            await session.execute(
                select(MonthlySnapshot)
                .where(MonthlySnapshot.household_id == household_id)
                .order_by(MonthlySnapshot.month, MonthlySnapshot.id)
            )
        )
        .scalars()
        .all()
    )
    goal_rows = list(
        (
            await session.execute(
                select(Goal)
                .where(Goal.household_id == household_id)
                .order_by(Goal.sort_order, Goal.id)
            )
        )
        .scalars()
        .all()
    )
    expense_category_rows = list(
        (
            await session.execute(
                select(ExpenseCategory)
                .where(ExpenseCategory.household_id == household_id)
                .order_by(ExpenseCategory.sort_order, ExpenseCategory.id)
            )
        )
        .scalars()
        .all()
    )
    goal_link_rows = list(
        (
            await session.execute(
                select(GoalLink)
                .where(GoalLink.household_id == household_id)
                .order_by(GoalLink.id)
            )
        )
        .scalars()
        .all()
    )
    expense_rows = list(
        (
            await session.execute(
                select(Expense)
                .where(Expense.household_id == household_id)
                .order_by(Expense.on, Expense.id)
            )
        )
        .scalars()
        .all()
    )
    asset_positions = {asset.id: index for index, asset in enumerate(assets)}
    links_by_goal: dict[int, list[GoalLink]] = {}
    for link in goal_link_rows:
        links_by_goal.setdefault(link.goal_id, []).append(link)
    credit_cards = list(
        (
            await session.execute(
                select(CreditCard)
                .where(CreditCard.household_id == household_id)
                .order_by(CreditCard.id)
            )
        )
        .scalars()
        .all()
    )
    credit_card_ids = [card.id for card in credit_cards]
    credit_card_bills = (
        list(
            (
                await session.execute(
                    select(CreditCardBill)
                    .where(
                        CreditCardBill.household_id == household_id,
                        CreditCardBill.credit_card_id.in_(credit_card_ids),
                    )
                    .order_by(
                        CreditCardBill.credit_card_id,
                        CreditCardBill.billing_month,
                        CreditCardBill.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        if credit_card_ids
        else []
    )
    bill_splits = await _rows_by_key(
        session,
        CreditCardBillSplit,
        CreditCardBillSplit.bill_id,
        [bill.id for bill in credit_card_bills],
        [CreditCardBillSplit.id],
    )
    category_names = {row.id: row.name for row in expense_category_rows}
    credit_card_positions = {card.id: index for index, card in enumerate(credit_cards)}
    credit_cards_by_id = {card.id: card for card in credit_cards}
    credit_card_names = {card.id: card.name for card in credit_cards}
    activity_rows = list(
        (
            await session.execute(
                select(ActivityEvent)
                .where(ActivityEvent.household_id == household_id)
                .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    # Redact only actual household login-email actors from portable backups; token/agent
    # names (even ones containing "@") and other households' actors are preserved.
    login_email_actors = {
        str(email).strip().lower()
        for email in (
            await session.execute(
                select(User.email).where(User.household_id == household_id)
            )
        ).scalars()
        if email
    }
    return ExportPayload(
        format=EXPORT_FORMAT,
        version=EXPORT_VERSION,
        exported_at=datetime.now(UTC),
        household=ExportHousehold(
            name=household.name,
            timezone=household.timezone,
            financial_year_start_month=int(household.financial_year_start_month),
        ),
        owners=[ExportOwner(name=owner.name, active=bool(owner.active)) for owner in owners],
        custom_views=[
            ExportCustomView(name=view.name, members=[str(m) for m in (view.members or [])])
            for view in views
        ],
        assets=export_assets,
        loans=export_loans,
        insurance_policies=export_policies,
        credit_cards=[
            ExportCreditCard(
                name=card.name,
                issuer=card.issuer,
                last4=card.last4,
                owner=card.owner,
                credit_limit_paise=(
                    int(card.credit_limit_paise)
                    if card.credit_limit_paise is not None
                    else None
                ),
                statement_day=(
                    int(card.statement_day) if card.statement_day is not None else None
                ),
                due_day=int(card.due_day),
                annual_fee_paise=int(card.annual_fee_paise or 0),
                fee_waiver_spend_paise=(
                    int(card.fee_waiver_spend_paise)
                    if card.fee_waiver_spend_paise is not None
                    else None
                ),
                fee_renewal_month=(
                    int(card.fee_renewal_month)
                    if card.fee_renewal_month is not None
                    else None
                ),
                notes=card.notes,
                status=card.status,
                closed_on=card.closed_on,
            )
            for card in credit_cards
        ],
        credit_card_bills=[
            ExportCreditCardBill(
                credit_card_index=credit_card_positions[bill.credit_card_id],
                billing_month=bill.billing_month,
                statement_date=bill.statement_date,
                due_date=bill.due_date,
                statement_amount_paise=int(bill.statement_amount_paise),
                paid_amount_paise=int(bill.paid_amount_paise or 0),
                paid_on=bill.paid_on,
                paid_via_app=bill.paid_via_app,
                paid_from_asset_index=(
                    asset_positions.get(bill.paid_from_asset_id)
                    if bill.paid_from_asset_id is not None
                    else None
                ),
                status=bill.status,
                note=bill.note,
                splits=[
                    ExportCreditCardBillSplit(
                        member_label=split.member_label,
                        amount_paise=int(split.amount_paise),
                        reimbursed=bool(split.reimbursed),
                        note=split.note,
                    )
                    for split in bill_splits.get(bill.id, [])
                ],
            )
            for bill in credit_card_bills
        ],
        income=[
            ExportIncome(month=row.month, owner=row.owner, take_home_paise=int(row.take_home_paise))
            for row in income_rows
        ],
        snapshots=[
            ExportSnapshot(
                month=row.month,
                source=row.source,
                assets_paise=int(row.assets_paise),
                liabilities_paise=int(row.liabilities_paise),
                net_worth_paise=int(row.net_worth_paise),
                invested_paise=int(row.invested_paise),
                note=row.note,
                locked=bool(row.locked),
            )
            for row in snapshot_rows
        ],
        goals=[
            ExportGoal(
                name=row.name,
                target_amount_paise=int(row.target_amount_paise),
                target_date=row.target_date,
                owner=row.owner,
                status=row.status,
                notes=row.notes,
                sort_order=int(row.sort_order),
                links=[
                    ExportGoalLink(
                        link_type=link.link_type,
                        asset_index=(
                            asset_positions[link.asset_id]
                            if link.asset_id is not None and link.asset_id in asset_positions
                            else None
                        ),
                        category=link.category,
                        allocation_pct=int(link.allocation_pct),
                    )
                    for link in links_by_goal.get(row.id, [])
                    if link.asset_id is None or link.asset_id in asset_positions
                ],
            )
            for row in goal_rows
        ],
        expense_categories=[
            ExportExpenseCategory(
                name=row.name,
                bucket=row.bucket,
                color=row.color,
                monthly_budget_paise=(
                    int(row.monthly_budget_paise)
                    if row.monthly_budget_paise is not None
                    else None
                ),
                sort_order=int(row.sort_order),
            )
            for row in expense_category_rows
        ],
        expenses=[
            ExportExpense(
                on=row.on,
                label=row.label,
                amount_paise=int(row.amount_paise),
                category=(
                    category_names.get(row.category_id)
                    if row.category_id is not None
                    else None
                ),
                owner=row.owner,
                payment_method=row.payment_method,
                asset_index=(
                    asset_positions.get(row.asset_id) if row.asset_id is not None else None
                ),
                credit_card_index=(
                    credit_card_positions.get(row.credit_card_id)
                    if row.credit_card_id is not None
                    else None
                ),
                credit_card_name=(
                    credit_card_names.get(row.credit_card_id)
                    if row.credit_card_id is not None
                    else None
                ),
                credit_card_issuer=(
                    credit_cards_by_id[row.credit_card_id].issuer
                    if row.credit_card_id in credit_cards_by_id
                    else None
                ),
                credit_card_last4=(
                    credit_cards_by_id[row.credit_card_id].last4
                    if row.credit_card_id in credit_cards_by_id
                    else None
                ),
                note=row.note,
                source=row.source,
                external_ref=row.external_ref,
            )
            for row in expense_rows
        ],
        activity=[
            ExportActivity(
                occurred_at=_ensure_utc(row.occurred_at),
                # Only exact household login-email actors are omitted (existing privacy
                # contract); token/agent names, including names containing "@", stay.
                actor=(
                    None
                    if row.actor is not None
                    and row.actor.strip().lower() in login_email_actors
                    else row.actor
                ),
                source=row.source,
                action=row.action,
                summary=row.summary,
            )
            for row in activity_rows
        ],
    )


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, Decimal)):
        # Keep numeric cells numeric, including legitimate negative amounts.
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = str(value)
    # Guard user-controlled text against spreadsheet formula injection, including text that
    # begins with spaces/newlines before a formula prefix.
    if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _to_csv(headers: list[str], rows: list[list[Any]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_cell(value) for value in row])
    return buffer.getvalue()


async def _household_names(
    session: AsyncSession, model: Any, household_id: int
) -> dict[int, str]:
    rows = (
        await session.execute(select(model.id, model.name).where(model.household_id == household_id))
    ).all()
    return {int(row_id): str(name) for row_id, name in rows}


async def export_module_csv(
    session: AsyncSession, household_id: int, module: str
) -> str:
    """Return CSV text for one household module. Raises NotFoundError for unknown module."""
    if module not in CSV_EXPORT_MODULES:
        raise NotFoundError("unknown export module")

    headers = _CSV_HEADERS[module]
    rows: list[list[Any]] = []

    if module == "owners":
        owners = (
            await session.execute(
                select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
            )
        ).scalars().all()
        rows = [[o.id, o.name, o.active] for o in owners]
    elif module == "custom_views":
        views = (
            await session.execute(
                select(CustomView)
                .where(CustomView.household_id == household_id)
                .order_by(CustomView.id)
            )
        ).scalars().all()
        rows = [[v.id, v.name, list(v.members or [])] for v in views]
    elif module == "assets":
        assets = (
            await session.execute(
                select(Asset).where(Asset.household_id == household_id).order_by(Asset.id)
            )
        ).scalars().all()
        rows = []
        for a in assets:
            effective_current, effective_invested = assets_service.effective_asset_values(a)
            rows.append(
                [
                    a.id,
                    a.category,
                    a.name,
                    a.status,
                    a.acquired_on,
                    a.valuation_on,
                    effective_invested,
                    effective_current,
                    int(a.monthly_investment_paise),
                    format_decimal_plain(a.units),
                    format_decimal_plain(a.nav_paise),
                    dict(a.owner_allocations or {}),
                    a.notes,
                    dict(a.details or {}),
                ]
            )
    elif module == "valuations":
        asset_names = await _household_names(session, Asset, household_id)
        if asset_names:
            vals = (
                await session.execute(
                    select(AssetValuation)
                    .where(AssetValuation.asset_id.in_(list(asset_names)))
                    .order_by(AssetValuation.asset_id, AssetValuation.on, AssetValuation.id)
                )
            ).scalars().all()
            rows = [
                [
                    v.id,
                    v.asset_id,
                    asset_names.get(v.asset_id, ""),
                    v.on,
                    int(v.value_paise),
                    v.source,
                    v.note,
                ]
                for v in vals
            ]
    elif module == "loans":
        loans = (
            await session.execute(
                select(Loan).where(Loan.household_id == household_id).order_by(Loan.id)
            )
        ).scalars().all()
        rows = [
            [
                loan.id,
                loan.type,
                loan.name,
                loan.lender,
                loan.owner,
                int(loan.principal_paise),
                loan.annual_rate_pct,
                int(loan.tenure_months),
                int(loan.emi_paise),
                loan.first_due_on,
                loan.start_on,
                loan.maturity_on,
                int(loan.opening_paid_instalments),
                int(loan.outstanding_principal_paise),
                int(loan.remaining_total_paise),
                loan.status,
                loan.closed_on,
                loan.closure_type,
                dict(loan.collateral or {}),
            ]
            for loan in loans
        ]
    elif module == "loan_payments":
        loan_names = await _household_names(session, Loan, household_id)
        if loan_names:
            pays = (
                await session.execute(
                    select(LoanPayment)
                    .where(LoanPayment.loan_id.in_(list(loan_names)))
                    .order_by(LoanPayment.loan_id, LoanPayment.on, LoanPayment.id)
                )
            ).scalars().all()
            rows = [
                [
                    p.id,
                    p.loan_id,
                    loan_names.get(p.loan_id, ""),
                    p.on,
                    int(p.amount_paise),
                    int(p.principal_paise),
                    int(p.interest_paise),
                    int(p.fees_paise),
                    p.mode,
                    p.note,
                    p.is_prepayment,
                ]
                for p in pays
            ]
    elif module == "insurance":
        policies = (
            await session.execute(
                select(InsurancePolicy)
                .where(InsurancePolicy.household_id == household_id)
                .order_by(InsurancePolicy.id)
            )
        ).scalars().all()
        rows = [
            [
                p.id,
                p.category,
                p.name,
                p.owner,
                p.insurer,
                p.policy_no,
                p.covered,
                int(p.sum_insured_paise) if p.sum_insured_paise is not None else None,
                int(p.premium_paise),
                p.frequency,
                p.next_due_on,
                p.status,
                dict(p.due_rule or {}),
            ]
            for p in policies
        ]
    elif module == "premiums":
        policy_names = await _household_names(session, InsurancePolicy, household_id)
        if policy_names:
            payments = (
                await session.execute(
                    select(PremiumPayment)
                    .where(PremiumPayment.policy_id.in_(list(policy_names)))
                    .order_by(PremiumPayment.policy_id, PremiumPayment.on, PremiumPayment.id)
                )
            ).scalars().all()
            rows = [
                [
                    p.id,
                    p.policy_id,
                    policy_names.get(p.policy_id, ""),
                    p.on,
                    int(p.amount_paise),
                    p.period_covered,
                    p.note,
                ]
                for p in payments
            ]
    elif module == "income":
        incomes = (
            await session.execute(
                select(IncomeRecord)
                .where(IncomeRecord.household_id == household_id)
                .order_by(IncomeRecord.month, IncomeRecord.id)
            )
        ).scalars().all()
        rows = [
            [i.id, i.month, i.owner, int(i.take_home_paise)] for i in incomes
        ]
    elif module == "expenses":
        category_names = await _household_names(session, ExpenseCategory, household_id)
        asset_names = await _household_names(session, Asset, household_id)
        card_names = await _household_names(session, CreditCard, household_id)
        expense_rows = (
            await session.execute(
                select(Expense)
                .where(Expense.household_id == household_id)
                .order_by(Expense.on, Expense.id)
            )
        ).scalars().all()
        rows = [
            [
                e.id,
                e.on,
                e.label,
                int(e.amount_paise),
                e.category_id,
                (
                    category_names.get(e.category_id, "")
                    if e.category_id is not None
                    else ""
                ),
                e.owner,
                e.payment_method,
                e.asset_id,
                asset_names.get(e.asset_id, "") if e.asset_id is not None else "",
                e.credit_card_id,
                card_names.get(e.credit_card_id, "") if e.credit_card_id is not None else "",
                e.note,
                e.source,
                e.external_ref,
            ]
            for e in expense_rows
        ]
    elif module == "credit_cards":
        cards = (
            await session.execute(
                select(CreditCard)
                .where(CreditCard.household_id == household_id)
                .order_by(CreditCard.id)
            )
        ).scalars().all()
        rows = [
            [
                c.id,
                c.name,
                c.issuer,
                c.last4,
                c.owner,
                c.credit_limit_paise,
                c.statement_day,
                c.due_day,
                int(c.annual_fee_paise or 0),
                c.fee_waiver_spend_paise,
                c.fee_renewal_month,
                c.notes,
                c.status,
                c.closed_on,
            ]
            for c in cards
        ]
    elif module == "credit_card_bills":
        card_names = await _household_names(session, CreditCard, household_id)
        asset_names = await _household_names(session, Asset, household_id)
        bills = (
            await session.execute(
                select(CreditCardBill)
                .where(CreditCardBill.household_id == household_id)
                .order_by(
                    CreditCardBill.credit_card_id,
                    CreditCardBill.billing_month,
                    CreditCardBill.id,
                )
            )
        ).scalars().all()
        splits_by_bill = await _rows_by_key(
            session,
            CreditCardBillSplit,
            CreditCardBillSplit.bill_id,
            [bill.id for bill in bills],
            [CreditCardBillSplit.id],
        )
        rows = []
        for bill in bills:
            splits = splits_by_bill.get(bill.id, [])
            split_payload = [
                {
                    "member_label": split.member_label,
                    "amount_paise": int(split.amount_paise),
                    "reimbursed": bool(split.reimbursed),
                    "note": split.note,
                }
                for split in splits
            ]
            rows.append(
                [
                    bill.id,
                    bill.credit_card_id,
                    card_names.get(bill.credit_card_id, ""),
                    bill.billing_month,
                    bill.statement_date,
                    bill.due_date,
                    int(bill.statement_amount_paise),
                    int(bill.paid_amount_paise or 0),
                    bill.paid_on,
                    bill.paid_via_app,
                    bill.paid_from_asset_id,
                    (
                        asset_names.get(bill.paid_from_asset_id, "")
                        if bill.paid_from_asset_id is not None
                        else ""
                    ),
                    bill.status,
                    bill.note,
                    int(bill.statement_amount_paise) - sum(int(split.amount_paise) for split in splits),
                    split_payload,
                ]
            )
    elif module == "business_transactions":
        asset_names = await _household_names(session, Asset, household_id)
        if asset_names:
            txns = (
                await session.execute(
                    select(BusinessTransaction)
                    .where(BusinessTransaction.asset_id.in_(list(asset_names)))
                    .order_by(BusinessTransaction.asset_id, BusinessTransaction.on, BusinessTransaction.id)
                )
            ).scalars().all()
            rows = [
                [
                    t.id,
                    t.asset_id,
                    asset_names.get(t.asset_id, ""),
                    t.kind,
                    t.owner,
                    t.on,
                    int(t.amount_paise),
                    int(t.reinvested_paise),
                    t.note,
                ]
                for t in txns
            ]
    elif module == "investment_transactions":
        asset_names = await _household_names(session, Asset, household_id)
        if asset_names:
            investment_txns = (
                await session.execute(
                    select(InvestmentTransaction)
                    .where(InvestmentTransaction.asset_id.in_(list(asset_names)))
                    .order_by(
                        InvestmentTransaction.asset_id,
                        InvestmentTransaction.on,
                        InvestmentTransaction.id,
                    )
                )
            ).scalars().all()
            rows = [
                [
                    t.id,
                    t.asset_id,
                    asset_names.get(t.asset_id, ""),
                    t.kind,
                    t.on,
                    int(t.amount_paise),
                    format_decimal_plain(t.units),
                    format_decimal_plain(t.nav_paise),
                    t.note,
                ]
                for t in investment_txns
            ]
    elif module == "snapshots":
        snapshots = (
            await session.execute(
                select(MonthlySnapshot)
                .where(MonthlySnapshot.household_id == household_id)
                .order_by(MonthlySnapshot.month, MonthlySnapshot.id)
            )
        ).scalars().all()
        rows = [
            [
                s.id,
                s.month,
                s.source,
                int(s.assets_paise),
                int(s.liabilities_paise),
                int(s.net_worth_paise),
                int(s.invested_paise),
                s.note,
                s.locked,
            ]
            for s in snapshots
        ]
    elif module == "goals":
        asset_names = await _household_names(session, Asset, household_id)
        goals = (
            await session.execute(
                select(Goal)
                .where(Goal.household_id == household_id)
                .order_by(Goal.sort_order, func.lower(Goal.name), Goal.id)
            )
        ).scalars().all()
        goal_ids = [goal.id for goal in goals]
        links_by_goal: dict[int, list[GoalLink]] = {}
        if goal_ids:
            link_rows = (
                await session.execute(
                    select(GoalLink)
                    .where(
                        GoalLink.household_id == household_id,
                        GoalLink.goal_id.in_(goal_ids),
                    )
                    .order_by(GoalLink.goal_id, GoalLink.id)
                )
            ).scalars().all()
            for link in link_rows:
                links_by_goal.setdefault(link.goal_id, []).append(link)
        for goal in goals:
            links = [
                {
                    "link_type": link.link_type,
                    "asset_id": link.asset_id,
                    "asset_name": (
                        asset_names.get(link.asset_id, "")
                        if link.asset_id is not None
                        else None
                    ),
                    "category": link.category,
                    "allocation_pct": int(link.allocation_pct),
                }
                for link in links_by_goal.get(goal.id, [])
            ]
            rows.append(
                [
                    goal.id,
                    goal.name,
                    int(goal.target_amount_paise),
                    goal.target_date,
                    goal.owner,
                    goal.status,
                    goal.notes,
                    int(goal.sort_order),
                    links,
                ]
            )

    return _to_csv(headers, rows)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _text(
    value: str | None, path: str, max_len: int, *, required: bool = True
) -> str | None:
    if value is None:
        if required:
            raise DomainError(f"{path} is required")
        return None
    if required and not value.strip():
        raise DomainError(f"{path} is required")
    if len(value) > max_len:
        raise DomainError(f"{path} is too long (max {max_len} characters)")
    return value


def _non_negative(value: int, path: str) -> None:
    if value < 0:
        raise DomainError(f"{path} cannot be negative")


def _positive(value: int, path: str) -> None:
    if value <= 0:
        raise DomainError(f"{path} must be positive")


def _snapshot_int(
    snapshot: dict[str, Any], key: str, path: str, *, positive: bool = False
) -> int:
    value = snapshot.get(key)
    if type(value) is not int:
        raise DomainError(f"{path}.{key} must be an integer")
    if positive and value <= 0:
        raise DomainError(f"{path}.{key} must be positive")
    if value < 0:
        raise DomainError(f"{path}.{key} cannot be negative")
    return value


def _validate_recast_snapshot(snapshot: dict[str, Any], path: str) -> None:
    if type(snapshot.get("version")) is not int or snapshot.get("version") != 1:
        raise DomainError(f"{path}.version must be 1")
    for key in (
        "emi_paise",
        "tenure_months",
        "outstanding_principal_paise",
        "remaining_total_paise",
    ):
        _snapshot_int(snapshot, key, path)
    schedule = snapshot.get("schedule")
    if not isinstance(schedule, list):
        raise DomainError(f"{path}.schedule must be a list")
    if len(schedule) > _PER_LOAN_LIMITS["schedule"]:
        raise DomainError(f"{path}.schedule: too many entries")
    for index, line in enumerate(schedule):
        line_path = f"{path}.schedule[{index}]"
        if not isinstance(line, dict):
            raise DomainError(f"{line_path} must be an object")
        number = line.get("number")
        if type(number) is not int or number < 1:
            raise DomainError(f"{line_path}.number must be at least 1")
        due_on = line.get("due_on")
        if due_on is not None:
            if not isinstance(due_on, str):
                raise DomainError(f"{line_path}.due_on must be an ISO date or null")
            try:
                date.fromisoformat(due_on)
            except ValueError as exc:
                raise DomainError(f"{line_path}.due_on must be an ISO date") from exc
        for key in ("emi_paise", "principal_paise", "interest_paise", "balance_paise"):
            _snapshot_int(line, key, line_path)


def _month_value(value: str, path: str) -> None:
    if not _MONTH_RE.fullmatch(value):
        raise DomainError(f"{path} must be in YYYY-MM format")


def _validate_import_limits(payload: ExportPayload) -> None:
    for key, limit in _LIST_LIMITS.items():
        if len(getattr(payload, key)) > limit:
            raise DomainError(f"{key}: too many entries (max {limit})")
    referenced_owners: set[str] = {
        owner.name.strip().lower() for owner in payload.owners if owner.name.strip()
    }
    for view in payload.custom_views:
        referenced_owners.update(
            member.strip().lower() for member in view.members if member.strip()
        )
    for asset in payload.assets:
        referenced_owners.update(
            str(key).strip().lower() for key in asset.owner_allocations if str(key).strip()
        )
        for txn in asset.business_transactions:
            if txn.owner and txn.owner.strip():
                referenced_owners.add(txn.owner.strip().lower())
    for loan in payload.loans:
        if loan.owner and loan.owner.strip():
            referenced_owners.add(loan.owner.strip().lower())
    for policy in payload.insurance_policies:
        if policy.owner and policy.owner.strip():
            referenced_owners.add(policy.owner.strip().lower())
    for income in payload.income:
        if income.owner and income.owner.strip():
            referenced_owners.add(income.owner.strip().lower())
    for goal in payload.goals:
        if goal.owner and goal.owner.strip():
            referenced_owners.add(goal.owner.strip().lower())
    for card in payload.credit_cards:
        if card.owner and card.owner.strip():
            referenced_owners.add(card.owner.strip().lower())
    if len(referenced_owners) > _LIST_LIMITS["owners"]:
        raise DomainError(
            f"owners: too many referenced family members (max {_LIST_LIMITS['owners']})"
        )
    total = (
        len(referenced_owners)
        + len(payload.custom_views)
        + len(payload.assets)
        + len(payload.loans)
        + len(payload.insurance_policies)
        + len(payload.income)
        + len(payload.snapshots)
        + len(payload.goals)
        + len(payload.expense_categories)
        + len(payload.expenses)
        + len(payload.credit_cards)
        + len(payload.credit_card_bills)
        + len(payload.activity)
    )
    for asset in payload.assets:
        for key, limit in _PER_ASSET_LIMITS.items():
            count = len(getattr(asset, key))
            if count > limit:
                raise DomainError(f"asset {asset.name!r}: too many {key} (max {limit})")
            total += count
    for loan in payload.loans:
        for key, limit in _PER_LOAN_LIMITS.items():
            count = len(getattr(loan, key))
            if count > limit:
                raise DomainError(f"loan {loan.name!r}: too many {key} (max {limit})")
            total += count
    for policy in payload.insurance_policies:
        for key, limit in _PER_POLICY_LIMITS.items():
            count = len(getattr(policy, key))
            if count > limit:
                raise DomainError(f"policy {policy.name!r}: too many {key} (max {limit})")
            total += count
    for goal in payload.goals:
        if len(goal.links) > _PER_GOAL_LIMITS["links"]:
            raise DomainError(
                f"goal {goal.name!r}: too many links (max {_PER_GOAL_LIMITS['links']})"
            )
        total += len(goal.links)
    for bill in payload.credit_card_bills:
        for key, limit in _PER_CREDIT_CARD_BILL_LIMITS.items():
            count = len(getattr(bill, key))
            if count > limit:
                raise DomainError(
                    f"credit card bill {bill.billing_month!r}: too many {key} (max {limit})"
                )
            total += count
    if total > MAX_IMPORT_ROWS:
        raise DomainError(f"import has too many rows (max {MAX_IMPORT_ROWS})")


def _validate_export_documents(
    documents: list[ExportDocument], path: str
) -> None:
    for index, document in enumerate(documents):
        d_path = f"{path}.documents[{index}]"
        _text(document.original_name, f"{d_path}.original_name", 255)
        _text(document.content_type, f"{d_path}.content_type", 100)
        if document.content_type not in entity_documents_service.ALLOWED_DOCUMENT_CONTENT_TYPES:
            raise DomainError(
                f"{d_path}.content_type: unsupported document content type"
            )
        _non_negative(document.size_bytes, f"{d_path}.size_bytes")
        if document.uploaded_by is not None:
            _text(document.uploaded_by, f"{d_path}.uploaded_by", 120, required=False)


def _validate_import_payload(payload: ExportPayload) -> None:
    """Validate import business rules before any database writes."""
    _validate_import_limits(payload)
    household = payload.household
    _text(household.name, "household.name", 120)
    _text(household.timezone, "household.timezone", 64)
    try:
        ZoneInfo(household.timezone.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError("household.timezone is not a valid IANA timezone") from exc
    if not 1 <= household.financial_year_start_month <= 12:
        raise DomainError("household.financial_year_start_month must be between 1 and 12")

    for index, owner in enumerate(payload.owners):
        _text(owner.name, f"owners[{index}].name", MAX_OWNER_NAME_LENGTH)
    for index, view in enumerate(payload.custom_views):
        _text(view.name, f"custom_views[{index}].name", 80)
        if not view.members:
            raise DomainError(f"custom_views[{index}]: choose at least one family member")
        if len(view.members) > 100:
            raise DomainError(f"custom_views[{index}]: too many members (max 100)")
        for member_index, member in enumerate(view.members):
            _text(member, f"custom_views[{index}].members[{member_index}]", MAX_OWNER_NAME_LENGTH)

    for a_index, asset in enumerate(payload.assets):
        path = f"assets[{a_index}]"
        category = _text(asset.category, f"{path}.category", 40)
        assert category is not None
        _text(asset.name, f"{path}.name", 160)
        if category not in _ASSET_CATEGORIES:
            raise DomainError(f"{path}.category: unknown asset category {category!r}")
        if asset.status not in _ASSET_STATUSES:
            raise DomainError(f"{path}.status: must be active, sold or archived")
        if asset.notes is not None:
            _text(asset.notes, f"{path}.notes", 1000, required=False)
        if category == "jewellery":
            assets_service.validate_jewellery_fields(
                name=asset.name,
                notes=asset.notes,
                invested_paise=int(asset.invested_paise),
                acquired_on=asset.acquired_on,
                current_value_paise=0,
                valuation_on=None,
            )
            normalised = assets_service.normalise_jewellery_details(asset.details)
            asset.details = normalised
        for image_index, image in enumerate(asset.images):
            i_path = f"{path}.images[{image_index}]"
            _text(image.original_name, f"{i_path}.original_name", 255)
            _text(image.content_type, f"{i_path}.content_type", 50)
            if image.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise DomainError(
                    f"{i_path}.content_type: must be image/jpeg, image/png or image/webp"
                )
            _non_negative(image.size_bytes, f"{i_path}.size_bytes")
            _non_negative(image.sort_order, f"{i_path}.sort_order")
        _validate_export_documents(asset.documents, path)
        for field in ("invested_paise", "current_value_paise", "monthly_investment_paise"):
            _non_negative(getattr(asset, field), f"{path}.{field}")
        asset_units_nav: tuple[Decimal, Decimal] | None = None
        try:
            asset_units_nav = parse_units_nav_pair(asset.units, asset.nav_paise)
        except UnitsNavError as exc:
            raise DomainError(f"{path}: {exc}") from exc
        if asset_units_nav is not None:
            if category not in ("stocks", "mutual_funds"):
                raise DomainError(
                    f"{path}.units/nav_paise are only allowed for stocks and mutual funds"
                )
            units_value, nav_value = asset_units_nav
            asset.units = units_value
            asset.nav_paise = nav_value
        if category == "real_estate" and _has_real_estate_rate_details(asset.details):
            try:
                normalized_details = normalize_real_estate_details(
                    asset.details or {}, today=business_today()
                )
            except RealEstateValidationError as exc:
                raise DomainError(f"{path}.details: {exc}") from exc
            computed_value = real_estate_value_paise(normalized_details)
            if computed_value is not None:
                if asset.status == "sold":
                    if int(asset.current_value_paise) != 0:
                        raise DomainError(
                            f"{path}.current_value_paise must be 0 for a sold asset"
                        )
                elif int(asset.current_value_paise) != computed_value:
                    raise DomainError(
                        f"{path}.current_value_paise must equal area_sqft × "
                        f"rate_paise_per_sqft ({computed_value} paise)"
                    )
        if category in DEPOSIT_CATEGORIES:
            try:
                normalized_deposit = normalize_deposit_details(
                    asset.details or {}, category=category, today=business_today()
                )
                deposit_summary = compute_deposit_summary(
                    normalized_deposit, category, as_of=business_today()
                )
            except DepositValidationError as exc:
                raise DomainError(f"{path}.details: {exc}") from exc
            asset.details = normalized_deposit
            if (
                deposit_summary is not None
                and asset.status == "sold"
                and int(asset.current_value_paise) != 0
            ):
                raise DomainError(
                    f"{path}.current_value_paise must be 0 for a sold asset"
                )
        if asset.monthly_investment_paise and category not in _INVESTMENT_CATEGORIES:
            raise DomainError(
                f"{path}.monthly_investment_paise is only allowed for NPS/EPF/stocks/mutual funds"
            )
        for owner_name, share in asset.owner_allocations.items():
            _text(owner_name, f"{path}.owner_allocations", MAX_OWNER_NAME_LENGTH)
            if isinstance(share, bool) or not isinstance(share, (int, float)):
                raise DomainError(f"{path}.owner_allocations: shares must be numbers")
            try:
                share_decimal = Decimal(str(share))
            except InvalidOperation as exc:
                raise DomainError(f"{path}.owner_allocations: invalid share") from exc
            if not share_decimal.is_finite():
                raise DomainError(f"{path}.owner_allocations: shares must be finite numbers")
            if share_decimal < 0 or share_decimal > 100:
                raise DomainError(f"{path}.owner_allocations: shares must be between 0 and 100")
        if asset.business_transactions and category != "business":
            raise DomainError(
                f"{path}.business_transactions are only allowed for business assets"
            )
        if asset.investment_transactions and category not in _INVESTMENT_CATEGORIES:
            raise DomainError(
                f"{path}.investment_transactions are only allowed for "
                "NPS/EPF/stocks/mutual funds"
            )
        if asset.valuations and (
            category == "business" or category in _INVESTMENT_CATEGORIES
        ):
            raise DomainError(
                f"{path}.valuations are not allowed for business or investment-ledger assets"
            )
        if asset.disposals and (
            category == "business" or category in _INVESTMENT_CATEGORIES
        ):
            raise DomainError(
                f"{path}.disposals are not allowed for business or investment-ledger assets"
            )
        for v_index, valuation in enumerate(asset.valuations):
            v_path = f"{path}.valuations[{v_index}]"
            _non_negative(valuation.value_paise, f"{v_path}.value_paise")
            _text(valuation.source, f"{v_path}.source", 20)
            if valuation.note is not None:
                _text(valuation.note, f"{v_path}.note", 500, required=False)
        for d_index, disposal in enumerate(asset.disposals):
            d_path = f"{path}.disposals[{d_index}]"
            _non_negative(disposal.proceeds_paise, f"{d_path}.proceeds_paise")
            _non_negative(disposal.expenses_paise, f"{d_path}.expenses_paise")
            _non_negative(disposal.cost_basis_paise, f"{d_path}.cost_basis_paise")
            if disposal.quantity_sold is not None and disposal.quantity_sold < 0:
                raise DomainError(f"{d_path}.quantity_sold cannot be negative")
            if disposal.note is not None:
                _text(disposal.note, f"{d_path}.note", 500, required=False)
        for b_index, txn in enumerate(asset.business_transactions):
            b_path = f"{path}.business_transactions[{b_index}]"
            if txn.kind not in _BUSINESS_KINDS:
                raise DomainError(f"{b_path}.kind: unknown business transaction kind")
            _positive(txn.amount_paise, f"{b_path}.amount_paise")
            _non_negative(txn.reinvested_paise, f"{b_path}.reinvested_paise")
            if txn.kind == "profit":
                if txn.reinvested_paise > txn.amount_paise:
                    raise DomainError(f"{b_path}.reinvested_paise cannot exceed amount_paise")
            elif txn.reinvested_paise:
                raise DomainError(f"{b_path}.reinvested_paise is only allowed for profit entries")
            if txn.owner is not None:
                _text(txn.owner, f"{b_path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
            if txn.note is not None:
                _text(txn.note, f"{b_path}.note", 500, required=False)
        latest_value_update: ExportInvestmentTransaction | None = None
        latest_value_update_key: tuple[date, int] | None = None
        ledger_entries: list[InvestmentEntry] = []
        for i_index, inv_txn in enumerate(asset.investment_transactions):
            i_path = f"{path}.investment_transactions[{i_index}]"
            if inv_txn.kind not in _INVESTMENT_KINDS:
                raise DomainError(f"{i_path}.kind: unknown investment transaction kind")
            _non_negative(inv_txn.amount_paise, f"{i_path}.amount_paise")
            if inv_txn.kind in ("investment", "redemption"):
                _positive(inv_txn.amount_paise, f"{i_path}.amount_paise")
            if inv_txn.note is not None:
                _text(inv_txn.note, f"{i_path}.note", 500, required=False)
            try:
                txn_units_nav = parse_units_nav_pair(inv_txn.units, inv_txn.nav_paise)
            except UnitsNavError as exc:
                raise DomainError(f"{i_path}: {exc}") from exc
            if txn_units_nav is not None:
                if category not in ("stocks", "mutual_funds"):
                    raise DomainError(
                        f"{i_path}.units/nav_paise are only allowed for stocks and mutual funds"
                    )
                if inv_txn.kind != "value_update":
                    raise DomainError(
                        f"{i_path}.units/nav_paise are only allowed for value_update entries"
                    )
                txn_units, txn_nav = txn_units_nav
                computed_txn_value = compute_units_nav_value_paise(txn_units, txn_nav)
                if int(inv_txn.amount_paise) != computed_txn_value:
                    raise DomainError(
                        f"{i_path}.amount_paise must equal units × nav_paise "
                        f"({computed_txn_value} paise)"
                    )
                inv_txn.units = txn_units
                inv_txn.nav_paise = txn_nav
            ledger_entries.append(
                InvestmentEntry(
                    kind=inv_txn.kind,
                    on=inv_txn.on,
                    amount_paise=int(inv_txn.amount_paise),
                    note=inv_txn.note,
                    id=i_index,
                    units=inv_txn.units,
                    nav_paise=inv_txn.nav_paise,
                )
            )
            if inv_txn.kind == "value_update":
                key = (inv_txn.on, i_index)
                if latest_value_update_key is None or key >= latest_value_update_key:
                    latest_value_update = inv_txn
                    latest_value_update_key = key
        latest_snapshot: tuple[Decimal, Decimal] | None = None
        if (
            latest_value_update is not None
            and latest_value_update.units is not None
            and latest_value_update.nav_paise is not None
        ):
            latest_snapshot = (
                Decimal(latest_value_update.units),
                Decimal(latest_value_update.nav_paise),
            )
        if asset_units_nav is not None:
            if latest_snapshot is None:
                raise DomainError(
                    f"{path}.units/nav_paise require the latest value_update entry to "
                    "carry the same units/nav_paise snapshot"
                )
            if latest_snapshot != asset_units_nav:
                raise DomainError(
                    f"{path}.units/nav_paise must match the latest value_update snapshot"
                )
        elif latest_snapshot is not None:
            raise DomainError(
                f"{path}.units/nav_paise must match the latest value_update snapshot"
            )
        if category in _INVESTMENT_CATEGORIES:
            sorted_entries = sorted(
                ledger_entries, key=lambda entry: (entry.on, entry.id or 0)
            )
            try:
                ledger_rows = replay(sorted_entries)
            except ValueError as exc:
                raise DomainError(f"{path}.investment_transactions: {exc}") from exc
            expected_invested = (
                ledger_rows[-1].invested_after_paise if ledger_rows else 0
            )
            expected_current = ledger_rows[-1].value_after_paise if ledger_rows else 0
            if int(asset.invested_paise) != expected_invested:
                raise DomainError(
                    f"{path}.invested_paise must equal the investment ledger cost basis "
                    f"({expected_invested} paise)"
                )
            if int(asset.current_value_paise) != expected_current:
                raise DomainError(
                    f"{path}.current_value_paise must equal the investment ledger replay "
                    f"value ({expected_current} paise)"
                )

    for l_index, loan in enumerate(payload.loans):
        path = f"loans[{l_index}]"
        loan_type = _text(loan.type, f"{path}.type", 20)
        assert loan_type is not None
        if loan_type not in _LOAN_TYPES:
            raise DomainError(f"{path}.type: unknown loan type {loan_type!r}")
        _text(loan.name, f"{path}.name", 160)
        _text(loan.lender, f"{path}.lender", 160, required=False)
        _text(loan.owner, f"{path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
        _text(loan.closure_type, f"{path}.closure_type", 20, required=False)
        for field in (
            "principal_paise",
            "tenure_months",
            "emi_paise",
            "opening_paid_instalments",
            "outstanding_principal_paise",
            "remaining_total_paise",
        ):
            _non_negative(getattr(loan, field), f"{path}.{field}")
        for field in ("base_tenure_months", "base_emi_paise"):
            value = getattr(loan, field)
            if value is not None:
                _non_negative(value, f"{path}.{field}")
        if loan.tenure_months > MAX_LOAN_TENURE_MONTHS:
            raise DomainError(
                f"{path}.tenure_months must be at most {MAX_LOAN_TENURE_MONTHS}"
            )
        if (
            loan.base_tenure_months is not None
            and loan.base_tenure_months > MAX_LOAN_TENURE_MONTHS
        ):
            raise DomainError(
                f"{path}.base_tenure_months must be at most {MAX_LOAN_TENURE_MONTHS}"
            )
        if (
            loan_type != "gold"
            and loan.tenure_months > 0
            and loan.base_tenure_months is not None
            and loan.base_tenure_months <= 0
        ):
            raise DomainError(
                f"{path}.base_tenure_months must be positive for a scheduled non-gold loan"
            )
        effective_base_tenure = (
            loan.base_tenure_months
            if loan.base_tenure_months is not None
            else loan.tenure_months
        )
        if (
            effective_base_tenure > 0
            and loan.base_emi_paise is not None
            and loan.base_emi_paise <= 0
        ):
            raise DomainError(
                f"{path}.base_emi_paise must be positive when base_tenure_months is positive"
            )
        if loan.annual_rate_pct < 0 or loan.annual_rate_pct > 1000:
            raise DomainError(f"{path}.annual_rate_pct must be between 0 and 1000")
        if loan.status not in _LOAN_STATUSES:
            raise DomainError(f"{path}.status: must be active or closed")
        if loan.status == "closed" and loan.closed_on is None:
            raise DomainError(f"{path}: closed loan must have closed_on")
        seen_numbers: set[int] = set()
        for s_index, item in enumerate(loan.schedule):
            s_path = f"{path}.schedule[{s_index}]"
            if item.number < 1:
                raise DomainError(f"{s_path}.number must be at least 1")
            if item.number in seen_numbers:
                raise DomainError(f"{path}.schedule: item numbers must be unique per loan")
            seen_numbers.add(item.number)
            for field in ("emi_paise", "principal_paise", "interest_paise", "balance_paise"):
                _non_negative(getattr(item, field), f"{s_path}.{field}")
        for p_index, payment in enumerate(loan.payments):
            p_path = f"{path}.payments[{p_index}]"
            for field in ("amount_paise", "principal_paise", "interest_paise", "fees_paise"):
                _non_negative(getattr(payment, field), f"{p_path}.{field}")
            _text(payment.mode, f"{p_path}.mode", 40, required=False)
            if payment.note is not None:
                _text(payment.note, f"{p_path}.note", 500, required=False)
            if payment.split_explicit:
                if loan_type == "gold":
                    raise DomainError(
                        f"{p_path}.split_explicit is not valid for gold-loan payments"
                    )
                if payment.is_prepayment:
                    raise DomainError(
                        f"{p_path}.split_explicit is not valid for prepayments"
                    )
                if payment.principal_paise + payment.interest_paise != payment.amount_paise:
                    raise DomainError(
                        f"{p_path}: explicit principal_paise + interest_paise must "
                        "equal amount_paise"
                    )
            if payment.recast_snapshot is not None:
                if not payment.is_prepayment or loan_type == "gold":
                    raise DomainError(
                        f"{p_path}.recast_snapshot is only valid for non-gold prepayments"
                    )
                _validate_recast_snapshot(
                    payment.recast_snapshot, f"{p_path}.recast_snapshot"
                )
        _validate_export_documents(loan.documents, path)

    for p_index, policy in enumerate(payload.insurance_policies):
        path = f"insurance_policies[{p_index}]"
        category = _text(policy.category, f"{path}.category", 20)
        assert category is not None
        if category not in _POLICY_CATEGORIES:
            raise DomainError(f"{path}.category: unknown policy category {category!r}")
        _text(policy.name, f"{path}.name", 160)
        _text(policy.owner, f"{path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
        _text(policy.insurer, f"{path}.insurer", 160, required=False)
        _text(policy.policy_no, f"{path}.policy_no", 120, required=False)
        _text(policy.covered, f"{path}.covered", 200, required=False)
        frequency = _text(policy.frequency, f"{path}.frequency", 20)
        assert frequency is not None
        if frequency not in _POLICY_FREQUENCIES:
            raise DomainError(f"{path}.frequency: unknown premium frequency {frequency!r}")
        if policy.status not in _POLICY_STATUSES:
            raise DomainError(f"{path}.status: unknown policy status {policy.status!r}")
        if policy.sum_insured_paise is not None:
            _non_negative(policy.sum_insured_paise, f"{path}.sum_insured_paise")
        _non_negative(policy.premium_paise, f"{path}.premium_paise")
        for pr_index, premium in enumerate(policy.premiums):
            pr_path = f"{path}.premiums[{pr_index}]"
            _non_negative(premium.amount_paise, f"{pr_path}.amount_paise")
            _text(premium.period_covered, f"{pr_path}.period_covered", 120, required=False)
            if premium.note is not None:
                _text(premium.note, f"{pr_path}.note", 500, required=False)
        _validate_export_documents(policy.documents, path)

    for i_index, income in enumerate(payload.income):
        path = f"income[{i_index}]"
        _month_value(income.month, f"{path}.month")
        _text(income.owner, f"{path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
        _non_negative(income.take_home_paise, f"{path}.take_home_paise")

    for s_index, snapshot in enumerate(payload.snapshots):
        path = f"snapshots[{s_index}]"
        _month_value(snapshot.month, f"{path}.month")
        _text(snapshot.source, f"{path}.source", 20)
        for field in ("assets_paise", "liabilities_paise", "invested_paise"):
            _non_negative(getattr(snapshot, field), f"{path}.{field}")
        if snapshot.note is not None:
            _text(snapshot.note, f"{path}.note", 500, required=False)

    category_keys: set[str] = set()
    for c_index, expense_category in enumerate(payload.expense_categories):
        path = f"expense_categories[{c_index}]"
        name = _text(expense_category.name, f"{path}.name", 80)
        assert name is not None
        category_key = _owner_key(name)
        if category_key in category_keys:
            raise DomainError(f"{path}: duplicate expense category name {name.strip()}")
        category_keys.add(category_key)
        if expense_category.bucket not in VALID_BUCKETS:
            allowed = ", ".join(sorted(VALID_BUCKETS))
            raise DomainError(f"{path}.bucket must be one of: {allowed}")
        _text(expense_category.color, f"{path}.color", 16, required=False)
        if expense_category.monthly_budget_paise is not None:
            _non_negative(
                expense_category.monthly_budget_paise, f"{path}.monthly_budget_paise"
            )
            if expense_category.monthly_budget_paise > MAX_MONEY_PAISE:
                raise DomainError(f"{path}.monthly_budget_paise is too large")

    seen_expense_refs: set[tuple[str, str]] = set()
    for e_index, expense in enumerate(payload.expenses):
        path = f"expenses[{e_index}]"
        _text(expense.label, f"{path}.label", 200)
        if not 0 < expense.amount_paise <= INT64_MAX:
            raise DomainError(f"{path}.amount_paise must be a positive integer paise amount")
        if expense.payment_method not in VALID_PAYMENT_METHODS:
            allowed = ", ".join(sorted(VALID_PAYMENT_METHODS))
            raise DomainError(f"{path}.payment_method must be one of: {allowed}")
        if expense.source not in VALID_SOURCES:
            allowed = ", ".join(sorted(VALID_SOURCES))
            raise DomainError(f"{path}.source must be one of: {allowed}")
        _text(expense.owner, f"{path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
        _text(expense.note, f"{path}.note", 500, required=False)
        if expense.category is not None:
            _text(expense.category, f"{path}.category", 80)
            if _owner_key(expense.category) not in category_keys:
                raise DomainError(f"{path}.category must match an expense_categories entry")
        if expense.asset_index is not None and not (
            0 <= expense.asset_index < len(payload.assets)
        ):
            raise DomainError(f"{path}.asset_index must reference an entry in assets")
        if expense.credit_card_index is not None and not (
            0 <= expense.credit_card_index < len(payload.credit_cards)
        ):
            raise DomainError(
                f"{path}.credit_card_index must reference an entry in credit_cards"
            )
        if expense.external_ref is not None:
            _text(expense.external_ref, f"{path}.external_ref", 120)
            ref_key = (expense.source, expense.external_ref.strip())
            if ref_key in seen_expense_refs:
                raise DomainError(f"{path}: duplicate external_ref for source {expense.source}")
            seen_expense_refs.add(ref_key)
        if expense.credit_card_name is not None:
            _text(expense.credit_card_name, f"{path}.credit_card_name", 120)
            _text(expense.credit_card_issuer, f"{path}.credit_card_issuer", 120, required=False)
            if expense.credit_card_last4 is not None and not re.fullmatch(
                r"[0-9]{4}", expense.credit_card_last4, re.ASCII
            ):
                raise DomainError(f"{path}.credit_card_last4 must contain four ASCII digits")

    for cc_index, card in enumerate(payload.credit_cards):
        path = f"credit_cards[{cc_index}]"
        _text(card.name, f"{path}.name", 120)
        _text(card.issuer, f"{path}.issuer", 80, required=False)
        if card.last4 is not None and not re.fullmatch(
            r"[0-9]{4}", card.last4, re.ASCII
        ):
            raise DomainError(f"{path}.last4 must contain four ASCII digits")
        _text(card.owner, f"{path}.owner", MAX_OWNER_NAME_LENGTH, required=False)
        if card.credit_limit_paise is not None:
            _non_negative(card.credit_limit_paise, f"{path}.credit_limit_paise")
            if card.credit_limit_paise > INT64_MAX:
                raise DomainError(f"{path}.credit_limit_paise is too large")
        if card.statement_day is not None and not 1 <= card.statement_day <= 31:
            raise DomainError(f"{path}.statement_day must be between 1 and 31")
        if not 1 <= card.due_day <= 31:
            raise DomainError(f"{path}.due_day must be between 1 and 31")
        _non_negative(card.annual_fee_paise, f"{path}.annual_fee_paise")
        if card.annual_fee_paise > INT64_MAX:
            raise DomainError(f"{path}.annual_fee_paise is too large")
        if card.fee_waiver_spend_paise is not None:
            _non_negative(card.fee_waiver_spend_paise, f"{path}.fee_waiver_spend_paise")
            if card.fee_waiver_spend_paise > INT64_MAX:
                raise DomainError(f"{path}.fee_waiver_spend_paise is too large")
        if card.fee_renewal_month is not None and not 1 <= card.fee_renewal_month <= 12:
            raise DomainError(f"{path}.fee_renewal_month must be between 1 and 12")
        _text(card.notes, f"{path}.notes", 500, required=False)
        if card.status not in _CREDIT_CARD_STATUSES:
            raise DomainError(f"{path}.status: must be active or closed")
        if card.closed_on is not None and card.status != "closed":
            raise DomainError(f"{path}.closed_on: only closed cards can set closed_on")

    seen_bill_keys: set[tuple[int, str]] = set()
    for b_index, bill in enumerate(payload.credit_card_bills):
        path = f"credit_card_bills[{b_index}]"
        if not 0 <= bill.credit_card_index < len(payload.credit_cards):
            raise DomainError(
                f"{path}.credit_card_index must reference an entry in credit_cards"
            )
        _month_value(bill.billing_month, f"{path}.billing_month")
        bill_key = (bill.credit_card_index, bill.billing_month)
        if bill_key in seen_bill_keys:
            raise DomainError(
                f"{path}: duplicate credit card bill for card "
                f"{bill.credit_card_index} / {bill.billing_month}"
            )
        seen_bill_keys.add(bill_key)
        for field in ("statement_amount_paise", "paid_amount_paise"):
            value = getattr(bill, field)
            _non_negative(value, f"{path}.{field}")
            if value > INT64_MAX:
                raise DomainError(f"{path}.{field} is too large")
        if bill.paid_from_asset_index is not None:
            if not 0 <= bill.paid_from_asset_index < len(payload.assets):
                raise DomainError(
                    f"{path}.paid_from_asset_index must reference an entry in assets"
                )
            if (
                payload.assets[bill.paid_from_asset_index].category
                not in _BILL_PAID_FROM_CATEGORIES
            ):
                raise DomainError(
                    f"{path}.paid_from_asset_index must reference a bank or cash asset"
                )
        if bill.status not in _BILL_STATUSES:
            raise DomainError(f"{path}.status: must be unpaid, partial or paid")
        _text(bill.paid_via_app, f"{path}.paid_via_app", 80, required=False)
        _text(bill.note, f"{path}.note", 500, required=False)
        split_amounts: list[int] = []
        for s_index, split in enumerate(bill.splits):
            s_path = f"{path}.splits[{s_index}]"
            _text(split.member_label, f"{s_path}.member_label", 80)
            _positive(split.amount_paise, f"{s_path}.amount_paise")
            if split.amount_paise > INT64_MAX:
                raise DomainError(f"{s_path}.amount_paise is too large")
            _text(split.note, f"{s_path}.note", 200, required=False)
            split_amounts.append(split.amount_paise)
        try:
            compute_own_pocket_paise(bill.statement_amount_paise, split_amounts)
        except ValueError as exc:
            raise DomainError(f"{path}: {exc}") from exc

    for a_index, activity in enumerate(payload.activity):
        path = f"activity[{a_index}]"
        _text(activity.actor, f"{path}.actor", 120, required=False)
        _text(activity.source, f"{path}.source", 20)
        _text(activity.action, f"{path}.action", 80)
        _text(activity.summary, f"{path}.summary", 500)


def _clean_owner(raw: str | None, path: str, required: bool = False) -> str | None:
    if raw is None:
        if required:
            raise DomainError(f"{path}: owner name is required")
        return None
    name = raw.strip()
    if not name:
        if required:
            raise DomainError(f"{path}: owner name is required")
        return None
    if len(name) > MAX_OWNER_NAME_LENGTH:
        raise DomainError(f"{path}: owner name is too long (max {MAX_OWNER_NAME_LENGTH})")
    return name


def _owner_key(name: str | None) -> str:
    return (name or "").strip().lower()


def _credit_card_reference_key(
    name: str, issuer: str | None, last4: str | None
) -> tuple[str, str, str]:
    return _owner_key(name), _owner_key(issuer), (last4 or "").strip()


def _plain_allocation(allocations: dict[str, int | float]) -> dict[str, int | float]:
    return dict(allocations)


def _row_count(imported: dict[str, int], key: str, amount: int = 1) -> None:
    imported[key] = imported.get(key, 0) + amount


_MESSAGE_COUNT_FIELDS = (
    ("assets", "assets"),
    ("loans", "loans"),
    ("insurance_policies", "policies"),
    ("credit_cards", "credit cards"),
    ("credit_card_bills", "credit card bills"),
    ("credit_card_bill_splits", "bill splits"),
    ("income_records", "income records"),
    ("snapshots", "snapshots"),
    ("goals", "goals"),
    ("goal_links", "goal links"),
    ("expense_categories", "expense categories"),
    ("expenses", "expenses"),
    ("owners", "owners"),
    ("custom_views", "custom views"),
    ("loan_schedule_items", "loan schedule items"),
    ("loan_payments", "loan payments"),
    ("premium_payments", "premiums"),
)
_OPTIONAL_MESSAGE_COUNT_FIELDS = (
    ("valuations", "valuations"),
    ("disposals", "disposals"),
    ("business_transactions", "business transactions"),
    ("investment_transactions", "investment transactions"),
    ("activity_events", "activity events"),
)


def format_import_message(
    prefix: str, imported: dict[str, int], *, include_media: bool = False
) -> str:
    """Build the concise user-facing completion message for JSON import/restore."""
    parts = [f"{imported.get(key, 0)} {label}" for key, label in _MESSAGE_COUNT_FIELDS]
    parts.extend(
        f"{imported[key]} {label}"
        for key, label in _OPTIONAL_MESSAGE_COUNT_FIELDS
        if imported.get(key, 0)
    )
    if include_media:
        parts.append(f"{imported.get('asset_images', 0)} images")
        parts.append(f"{imported.get('entity_documents', 0)} documents")
    return f"{prefix}: {', '.join(parts)}."


def _resolved_payment_split_flags(loan: ExportLoan) -> list[bool]:
    """Resolve split_explicit flags, inferring them for older backups missing the field."""
    payments = loan.payments
    flags = [bool(payment.split_explicit) for payment in payments]
    missing = [
        index
        for index, payment in enumerate(payments)
        if "split_explicit" not in payment.model_fields_set
    ]
    if not missing:
        return flags
    if loan.type == "gold":
        for index in missing:
            flags[index] = False
        return flags
    if any(payment.is_prepayment for payment in payments):
        # Prepayment history cannot be auto-baselined safely here; preserve stored splits
        # by marking missing regular payments explicit rather than rewriting them later.
        for index in missing:
            flags[index] = not payments[index].is_prepayment
        return flags
    schedule = [
        ScheduleLine(
            number=int(item.number),
            emi=paise(int(item.emi_paise)),
            principal=paise(int(item.principal_paise)),
            interest=paise(int(item.interest_paise)),
            balance=paise(int(item.balance_paise)),
            due_date=item.due_on,
        )
        for item in loan.schedule
    ]
    order = sorted(
        range(len(payments)), key=lambda index: (payments[index].on, index)
    )
    stored = [
        StoredPaymentSplit(
            amount_paise=int(payments[index].amount_paise),
            principal_paise=int(payments[index].principal_paise),
            interest_paise=int(payments[index].interest_paise),
        )
        for index in order
    ]
    inferred = infer_legacy_explicit_splits(
        opening_paid_instalments=int(loan.opening_paid_instalments),
        principal_paise=int(loan.principal_paise),
        schedule=schedule,
        payments=stored,
    )
    inferred_by_index = dict(zip(order, inferred, strict=True))
    for index in missing:
        flags[index] = inferred_by_index[index]
    return flags


async def _lock_household_entities(session: AsyncSession, household_id: int) -> None:
    """Lock entity rows before replace-import deletes them, serializing concurrent uploads."""
    for statement in (
        select(Asset.id).where(Asset.household_id == household_id).with_for_update(),
        select(Loan.id).where(Loan.household_id == household_id).with_for_update(),
        select(InsurancePolicy.id)
        .where(InsurancePolicy.household_id == household_id)
        .with_for_update(),
        select(CreditCard.id).where(CreditCard.household_id == household_id).with_for_update(),
        select(CreditCardBill.id)
        .where(CreditCardBill.household_id == household_id)
        .with_for_update(),
    ):
        (await session.execute(statement)).scalars().all()


async def _delete_household_ledger(
    session: AsyncSession,
    household_id: int,
    *,
    preserve_credit_card_ids: set[int] | None = None,
) -> None:
    """Delete all household ledger rows in FK-safe order (auth data is untouched)."""
    asset_ids = select(Asset.id).where(Asset.household_id == household_id)
    loan_ids = select(Loan.id).where(Loan.household_id == household_id)
    policy_ids = select(InsurancePolicy.id).where(
        InsurancePolicy.household_id == household_id
    )
    await session.execute(delete(Expense).where(Expense.household_id == household_id))
    await session.execute(
        delete(ExpenseCategory).where(ExpenseCategory.household_id == household_id)
    )
    # Bills/splits are never preserved on replace; preserved legacy cards keep no old bills.
    bill_ids = select(CreditCardBill.id).where(CreditCardBill.household_id == household_id)
    await session.execute(
        delete(CreditCardBillSplit).where(CreditCardBillSplit.bill_id.in_(bill_ids))
    )
    await session.execute(
        delete(CreditCardBill).where(CreditCardBill.household_id == household_id)
    )
    preserved_ids = sorted(preserve_credit_card_ids or set())
    card_delete = delete(CreditCard).where(CreditCard.household_id == household_id)
    if preserved_ids:
        card_delete = card_delete.where(CreditCard.id.not_in(preserved_ids))
    await session.execute(card_delete)
    await session.execute(
        delete(EntityDocument).where(EntityDocument.household_id == household_id)
    )
    await session.execute(delete(Disposal).where(Disposal.asset_id.in_(asset_ids)))
    await session.execute(delete(GoalLink).where(GoalLink.household_id == household_id))
    await session.execute(delete(Goal).where(Goal.household_id == household_id))
    await session.execute(
        delete(AssetValuation).where(AssetValuation.asset_id.in_(asset_ids))
    )
    await session.execute(
        delete(BusinessTransaction).where(BusinessTransaction.asset_id.in_(asset_ids))
    )
    await session.execute(
        delete(InvestmentTransaction).where(InvestmentTransaction.asset_id.in_(asset_ids))
    )
    await session.execute(delete(AssetImage).where(AssetImage.asset_id.in_(asset_ids)))
    await session.execute(delete(Asset).where(Asset.household_id == household_id))
    await session.execute(delete(PremiumPayment).where(PremiumPayment.policy_id.in_(policy_ids)))
    await session.execute(
        delete(InsurancePolicy).where(InsurancePolicy.household_id == household_id)
    )
    await session.execute(delete(LoanPayment).where(LoanPayment.loan_id.in_(loan_ids)))
    await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id.in_(loan_ids)))
    await session.execute(delete(Loan).where(Loan.household_id == household_id))
    await session.execute(delete(CustomView).where(CustomView.household_id == household_id))
    await session.execute(delete(IncomeRecord).where(IncomeRecord.household_id == household_id))
    await session.execute(
        delete(MonthlySnapshot).where(MonthlySnapshot.household_id == household_id)
    )
    await session.execute(delete(Owner).where(Owner.household_id == household_id))
    await session.execute(delete(ActivityEvent).where(ActivityEvent.household_id == household_id))


def _add_restored_media(
    session: AsyncSession,
    media_plan: MediaRestorePlan,
    entity_type: Literal["asset", "loan", "insurance_policy"],
    entity_index: int,
    entity_id: int,
    household_id: int,
    imported: dict[str, int],
) -> None:
    """Insert restored image/document rows for one newly created entity (full restore)."""
    for item in media_plan.files_for(entity_type, entity_index):
        created_at = item.created_at or datetime.now(UTC)
        if item.kind == "asset_image":
            session.add(
                AssetImage(
                    asset_id=entity_id,
                    household_id=household_id,
                    filename=item.filename,
                    original_name=item.original_name,
                    content_type=item.content_type,
                    size_bytes=item.size_bytes,
                    sort_order=item.sort_order,
                    created_at=created_at,
                )
            )
            _row_count(imported, "asset_images")
        else:
            session.add(
                EntityDocument(
                    household_id=household_id,
                    asset_id=entity_id if entity_type == "asset" else None,
                    loan_id=entity_id if entity_type == "loan" else None,
                    insurance_policy_id=(
                        entity_id if entity_type == "insurance_policy" else None
                    ),
                    filename=item.filename,
                    original_name=item.original_name,
                    content_type=item.content_type,
                    size_bytes=item.size_bytes,
                    uploaded_by=item.uploaded_by,
                    created_at=created_at,
                )
            )
            _row_count(imported, "entity_documents")


async def import_payload(
    session: AsyncSession,
    household_id: int,
    payload: ExportPayload,
    *,
    mode: ImportMode = "merge",
    actor: str | None = None,
    uploads_dir: str | Path | None = None,
    media_plan: MediaRestorePlan | None = None,
    full_restore_audit: bool = False,
    _skip_payload_validation: bool = False,
) -> ImportResult:
    """Validate and import an export into the current household.

    All validation happens before any writes; the import then runs in one transaction and
    rolls back completely on error. ``media_plan`` is used by the full backup/restore flow:
    its validated staged image/document files must already have been installed (outside the
    DB transaction) by ``restore_full_backup`` before this function opens the replace/audit
    transaction; normal JSON imports keep skipping metadata-only attachments.
    """
    if mode not in ("merge", "replace"):
        raise DomainError("mode must be 'merge' or 'replace'")
    if media_plan is not None and mode != "replace":
        raise DomainError("media restore requires replace mode")
    if media_plan is not None and not media_plan.is_installed:
        raise DomainError("media restore files must be installed before the import transaction")
    if payload.format != EXPORT_FORMAT:
        raise DomainError(f"unsupported export format: expected {EXPORT_FORMAT}")
    if payload.version != EXPORT_VERSION:
        raise DomainError(f"unsupported export version: {payload.version}")
    if not _skip_payload_validation:
        _validate_import_payload(payload)

    # Serialize concurrent imports for the same household on PostgreSQL (SQLite ignores it).
    household = await session.scalar(
        select(Household).where(Household.id == household_id).with_for_update()
    )
    if household is None:
        raise NotFoundError("household not found")

    # New exports include credit_cards/credit_card_bills and reference cards portably by
    # index. Older backups omit credit_cards: in replace mode all bills/splits are still
    # deleted, and only existing cards actually referenced by the legacy backup's expenses
    # are kept so those restored expenses still resolve.
    legacy_replace = mode == "replace" and "credit_cards" not in payload.model_fields_set
    payload_card_references: dict[tuple[str, str, str], list[int]] = {}
    for card_index, payload_card in enumerate(payload.credit_cards):
        reference = _credit_card_reference_key(
            payload_card.name, payload_card.issuer, payload_card.last4
        )
        payload_card_references.setdefault(reference, []).append(card_index)

    needs_legacy_card_refs = any(
        expense.credit_card_index is None and expense.credit_card_name is not None
        for expense in payload.expenses
    )
    existing_card_references: dict[tuple[str, str, str], list[CreditCard]] = {}
    if needs_legacy_card_refs and (mode == "merge" or legacy_replace):
        existing_cards = (
            await session.execute(
                select(CreditCard).where(CreditCard.household_id == household_id)
            )
        ).scalars().all()
        for existing_card in existing_cards:
            reference = _credit_card_reference_key(
                existing_card.name, existing_card.issuer, existing_card.last4
            )
            existing_card_references.setdefault(reference, []).append(existing_card)

    expense_credit_card_targets: list[tuple[str, int] | None] = [
        None for _ in payload.expenses
    ]
    missing_cards: set[str] = set()
    ambiguous_cards: set[str] = set()
    for e_index, expense in enumerate(payload.expenses):
        if expense.credit_card_index is not None:
            if not 0 <= expense.credit_card_index < len(payload.credit_cards):
                raise DomainError(
                    f"expenses[{e_index}].credit_card_index must reference "
                    "an entry in credit_cards"
                )
            expense_credit_card_targets[e_index] = ("payload", expense.credit_card_index)
            continue
        if expense.credit_card_name is None:
            continue
        reference = _credit_card_reference_key(
            expense.credit_card_name,
            expense.credit_card_issuer,
            expense.credit_card_last4,
        )
        payload_matches = [
            ("payload", card_index)
            for card_index in payload_card_references.get(reference, [])
        ]
        existing_matches = [
            ("existing", card.id)
            for card in existing_card_references.get(reference, [])
        ]
        if mode == "replace":
            matches = existing_matches if legacy_replace else payload_matches
        else:
            # Preserve legacy merge behavior: resolve against existing household cards
            # first; fall back to cards carried by the backup when none exist yet.
            matches = existing_matches or payload_matches
        display = expense.credit_card_name
        if expense.credit_card_last4:
            display += f" ••••{expense.credit_card_last4}"
        if not matches:
            missing_cards.add(display)
        elif len(matches) > 1:
            ambiguous_cards.add(display)
        else:
            expense_credit_card_targets[e_index] = matches[0]
    if missing_cards:
        raise DomainError(
            "expenses reference credit card(s) not found in this household: "
            + ", ".join(sorted(missing_cards)[:8])
        )
    if ambiguous_cards:
        raise DomainError(
            "expenses reference ambiguous credit card(s); add a unique issuer or last4: "
            + ", ".join(sorted(ambiguous_cards)[:8])
        )
    preserved_legacy_card_ids: set[int] = set()
    if legacy_replace:
        for target in expense_credit_card_targets:
            if target is not None and target[0] == "existing":
                preserved_legacy_card_ids.add(target[1])

    existing_owners = (
        (
            await session.execute(
                select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
            )
        )
        .scalars()
        .all()
        if mode == "merge"
        else []
    )
    existing_views = (
        (
            await session.execute(
                select(CustomView).where(CustomView.household_id == household_id)
            )
        )
        .scalars()
        .all()
        if mode == "merge"
        else []
    )
    existing_owners_by_key = {_owner_key(owner.name): owner for owner in existing_owners}
    existing_view_keys = {_owner_key(view.name) for view in existing_views}
    existing_income: dict[tuple[str, str], IncomeRecord] = {}
    existing_snapshots: dict[str, MonthlySnapshot] = {}
    existing_goals: dict[str, Goal] = {}
    if mode == "merge":
        for income_row in (
            (
                await session.execute(
                    select(IncomeRecord).where(IncomeRecord.household_id == household_id)
                )
            )
            .scalars()
            .all()
        ):
            existing_income[(income_row.month, _owner_key(income_row.owner))] = income_row
        for snapshot_row in (
            (
                await session.execute(
                    select(MonthlySnapshot).where(MonthlySnapshot.household_id == household_id)
                )
            )
            .scalars()
            .all()
        ):
            existing_snapshots[snapshot_row.month] = snapshot_row
        for stored_goal in (
            (
                await session.execute(
                    select(Goal).where(Goal.household_id == household_id)
                )
            )
            .scalars()
            .all()
        ):
            existing_goals[_owner_key(stored_goal.name)] = stored_goal
    existing_expense_categories: dict[str, ExpenseCategory] = {}
    existing_expense_refs: set[tuple[str, str]] = set()
    if mode == "merge":
        for category_row in (
            (
                await session.execute(
                    select(ExpenseCategory).where(ExpenseCategory.household_id == household_id)
                )
            )
            .scalars()
            .all()
        ):
            existing_expense_categories[_owner_key(category_row.name)] = category_row
        existing_expense_refs = {
            (source, ref)
            for source, ref in (
                await session.execute(
                    select(Expense.source, Expense.external_ref).where(
                        Expense.household_id == household_id,
                        Expense.external_ref.is_not(None),
                    )
                )
            ).all()
            if ref is not None
        }

    # --- Validate and resolve owner names ------------------------------------------------
    owner_lookup: dict[str, str] = {}
    new_owner_specs: list[tuple[str, bool]] = []

    def register_owner(raw: str, active: bool, path: str) -> str:
        cleaned = _clean_owner(raw, path, required=True)
        assert cleaned is not None
        key = _owner_key(cleaned)
        if key in owner_lookup:
            return owner_lookup[key]
        if key in existing_owners_by_key:
            canonical = existing_owners_by_key[key].name
        else:
            canonical = cleaned
            new_owner_specs.append((cleaned, active))
        owner_lookup[key] = canonical
        return canonical

    skipped_owners = 0
    seen_payload_owners: set[str] = set()
    for index, owner in enumerate(payload.owners):
        cleaned = _clean_owner(owner.name, f"owners[{index}].name", required=True)
        assert cleaned is not None
        key = _owner_key(cleaned)
        if key in seen_payload_owners:
            raise DomainError(f"duplicate owner name in import: {cleaned}")
        seen_payload_owners.add(key)
        if mode == "merge" and key in existing_owners_by_key:
            skipped_owners += 1
        register_owner(cleaned, owner.active, f"owners[{index}].name")

    def canonical_owner(raw: str | None, path: str) -> str | None:
        cleaned = _clean_owner(raw, path)
        if cleaned is None:
            return None
        return register_owner(cleaned, True, path)

    # Validate custom views.
    prepared_views: list[tuple[str, list[str]]] = []
    seen_view_names: set[str] = set()
    for index, view in enumerate(payload.custom_views):
        name = view.name.strip()
        if not name:
            raise DomainError(f"custom_views[{index}].name: view name is required")
        if len(name) > 80:
            raise DomainError(f"custom_views[{index}].name: view name is too long (max 80)")
        key = _owner_key(name)
        if key in seen_view_names:
            raise DomainError(f"duplicate custom view name in import: {name}")
        seen_view_names.add(key)
        members: list[str] = []
        for member_index, member in enumerate(view.members):
            canonical = canonical_owner(member, f"custom_views[{index}].members[{member_index}]")
            if canonical is not None and canonical not in members:
                members.append(canonical)
        if not members:
            raise DomainError(f"custom_views[{index}]: choose at least one family member")
        prepared_views.append((name, members))

    # Validate assets and nested ledgers.
    prepared_assets: list[tuple[ExportAsset, dict[str, int | float]]] = []
    for a_index, asset in enumerate(payload.assets):
        if not asset.name.strip():
            raise DomainError(f"assets[{a_index}].name: asset name is required")
        allocations: dict[str, int | float] = {}
        for owner_name, share in asset.owner_allocations.items():
            canonical = canonical_owner(owner_name, f"assets[{a_index}].owner_allocations")
            assert canonical is not None
            if canonical in allocations:
                raise DomainError(
                    f"assets[{a_index}]: duplicate owner allocation for {canonical}"
                )
            allocations[canonical] = share
        for b_index, txn in enumerate(asset.business_transactions):
            txn.owner = canonical_owner(
                txn.owner, f"assets[{a_index}].business_transactions[{b_index}].owner"
            )
        prepared_assets.append((asset, allocations))

    # Validate loans.
    prepared_loans: list[ExportLoan] = []
    for l_index, loan in enumerate(payload.loans):
        if not loan.name.strip():
            raise DomainError(f"loans[{l_index}].name: loan name is required")
        loan.owner = canonical_owner(loan.owner, f"loans[{l_index}].owner")
        if loan.status == "closed" and loan.closed_on is None:
            raise DomainError(f"loans[{l_index}]: closed loan must have closed_on")
        prepared_loans.append(loan)

    # Validate insurance policies.
    prepared_policies: list[ExportPolicy] = []
    for p_index, policy in enumerate(payload.insurance_policies):
        if not policy.name.strip():
            raise DomainError(f"insurance_policies[{p_index}].name: policy name is required")
        policy.owner = canonical_owner(policy.owner, f"insurance_policies[{p_index}].owner")
        prepared_policies.append(policy)

    # Credit cards: owner names are canonicalized; statement passwords are never imported.
    prepared_cards: list[ExportCreditCard] = []
    for cc_index, prepared_card in enumerate(payload.credit_cards):
        if not prepared_card.name.strip():
            raise DomainError(f"credit_cards[{cc_index}].name: name is required")
        prepared_card.owner = canonical_owner(
            prepared_card.owner, f"credit_cards[{cc_index}].owner"
        )
        prepared_cards.append(prepared_card)

    # Validate income & snapshots uniqueness.
    seen_income: set[tuple[str, str]] = set()
    for i_index, income_item in enumerate(payload.income):
        income_owner = canonical_owner(income_item.owner, f"income[{i_index}].owner")
        income_key = (income_item.month, _owner_key(income_owner))
        if income_key in seen_income:
            raise DomainError(
                f"income[{i_index}]: duplicate income for {income_item.month} / "
                f"{income_owner or 'Unassigned'}"
            )
        seen_income.add(income_key)
        income_item.owner = income_owner

    seen_snapshots: set[str] = set()
    for s_index, snapshot in enumerate(payload.snapshots):
        if snapshot.month in seen_snapshots:
            raise DomainError(f"snapshots[{s_index}]: duplicate snapshot month {snapshot.month}")
        seen_snapshots.add(snapshot.month)

    seen_goal_names: set[str] = set()
    for g_index, goal in enumerate(payload.goals):
        cleaned_goal_name = _text(goal.name, f"goals[{g_index}].name", 120)
        assert cleaned_goal_name is not None
        goal_key = _owner_key(cleaned_goal_name)
        if goal_key in seen_goal_names:
            raise DomainError(
                f"goals[{g_index}]: duplicate goal name {cleaned_goal_name.strip()}"
            )
        seen_goal_names.add(goal_key)
        if goal.target_amount_paise <= 0:
            raise DomainError(f"goals[{g_index}].target_amount_paise must be positive")
        goal.owner = canonical_owner(goal.owner, f"goals[{g_index}].owner")
        _text(goal.notes, f"goals[{g_index}].notes", 500, required=False)
        seen_links: set[tuple[str, int | str]] = set()
        for l_index, link in enumerate(goal.links):
            path = f"goals[{g_index}].links[{l_index}]"
            if link.link_type == "asset":
                if link.asset_index is None or link.category is not None:
                    raise DomainError(f"{path}: asset links require asset_index only")
                if not 0 <= link.asset_index < len(payload.assets):
                    raise DomainError(f"{path}.asset_index must reference an entry in assets")
                target_key: tuple[str, int | str] = ("asset", link.asset_index)
            else:
                if link.category is None or link.asset_index is not None:
                    raise DomainError(f"{path}: category links require category only")
                target_key = ("category", link.category)
            if target_key in seen_links:
                raise DomainError(f"{path}: duplicate goal link target")
            seen_links.add(target_key)
    for e_index, expense_item in enumerate(payload.expenses):
        expense_item.owner = canonical_owner(expense_item.owner, f"expenses[{e_index}].owner")

    # --- Apply import in a single transaction --------------------------------------------
    imported: dict[str, int] = {}
    skipped: dict[str, int] = {}
    household_updated = False
    removed_image_files: list[Path] = []
    removed_document_files: list[Path] = []
    resolved_uploads_dir = uploads_dir or Settings().uploads_dir
    if media_plan is not None and Path(media_plan.uploads_dir) != Path(resolved_uploads_dir):
        raise DomainError("media restore plan uploads directory mismatch")
    try:
        if mode == "replace":
            await _lock_household_entities(session, household_id)
            old_asset_ids = list(
                (
                    await session.execute(
                        select(Asset.id).where(Asset.household_id == household_id)
                    )
                )
                .scalars()
                .all()
            )
            removed_image_files = await asset_images_service.collect_asset_image_files(
                session, old_asset_ids, uploads_dir=resolved_uploads_dir
            )
            removed_document_files = (
                await entity_documents_service.collect_household_document_files(
                    session, household_id, uploads_dir=resolved_uploads_dir
                )
            )
            await _delete_household_ledger(
                session,
                household_id,
                preserve_credit_card_ids=preserved_legacy_card_ids,
            )
            household.name = payload.household.name.strip()
            household.timezone = payload.household.timezone.strip() or "Asia/Kolkata"
            household.financial_year_start_month = payload.household.financial_year_start_month
            household_updated = True

        # Owners
        for name, active in new_owner_specs:
            session.add(Owner(household_id=household_id, name=name, active=active))
            _row_count(imported, "owners")
        if mode == "merge" and skipped_owners:
            skipped["owners"] = skipped_owners
        await session.flush()

        # Custom views
        for name, members in prepared_views:
            if mode == "merge" and _owner_key(name) in existing_view_keys:
                _row_count(skipped, "custom_views")
                continue
            session.add(CustomView(household_id=household_id, name=name, members=members))
            _row_count(imported, "custom_views")

        # Assets and nested history
        asset_ids_by_index: dict[int, int] = {}
        latest_rate = await session.scalar(
            select(MetalRate).order_by(MetalRate.id.desc()).limit(1)
        )
        for a_index, (asset, allocations) in enumerate(prepared_assets):
            details = asset.details
            current_value_paise = asset.current_value_paise
            invested_paise = int(asset.invested_paise)
            acquired_on = asset.acquired_on
            valuation_on = asset.valuation_on
            if asset.category == "jewellery":
                details = assets_service.normalise_jewellery_details(asset.details)
            if asset.category == "real_estate" and _has_real_estate_rate_details(
                asset.details
            ):
                try:
                    details = normalize_real_estate_details(
                        asset.details or {}, today=business_today()
                    )
                except RealEstateValidationError as exc:
                    raise DomainError(f"assets.details: {exc}") from exc
                computed_value = real_estate_value_paise(details)
                if computed_value is not None and asset.status != "sold":
                    current_value_paise = computed_value
            if asset.category in DEPOSIT_CATEGORIES:
                try:
                    details = normalize_deposit_details(
                        asset.details or {},
                        category=asset.category,
                        today=business_today(),
                    )
                    summary = compute_deposit_summary(
                        details, asset.category, as_of=business_today()
                    )
                except DepositValidationError as exc:
                    raise DomainError(f"assets.details: {exc}") from exc
                if summary is not None:
                    if asset.status == "sold":
                        current_value_paise = 0
                        valuation_on = None
                    else:
                        current_value_paise = int(summary["current_value_paise"])
                        invested_paise = int(summary["invested_paise"])
                        acquired_on = date.fromisoformat(summary["start_on"])
                        valuation_on = None
            orm_asset = Asset(
                household_id=household_id,
                category=asset.category,
                name=asset.name.strip(),
                owner_allocations=_plain_allocation(allocations),
                acquired_on=acquired_on,
                invested_paise=invested_paise,
                current_value_paise=current_value_paise,
                monthly_investment_paise=asset.monthly_investment_paise,
                units=asset.units,
                nav_paise=asset.nav_paise,
                valuation_on=valuation_on,
                status=asset.status,
                notes=asset.notes,
                details=details,
            )
            if asset.category == "jewellery":
                if asset.status == "sold":
                    # Sold jewellery keeps its explicit 0 value and no live valuation date.
                    orm_asset.current_value_paise = 0
                    orm_asset.valuation_on = None
                else:
                    assets_service.apply_jewellery_valuation(orm_asset, latest_rate)
            session.add(orm_asset)
            await session.flush()
            asset_ids_by_index[a_index] = orm_asset.id
            _row_count(imported, "assets")
            if media_plan is not None:
                _add_restored_media(
                    session, media_plan, "asset", a_index, orm_asset.id, household_id, imported
                )
            else:
                if asset.images:
                    skipped["asset_images"] = skipped.get("asset_images", 0) + len(asset.images)
                if asset.documents:
                    skipped["entity_documents"] = (
                        skipped.get("entity_documents", 0) + len(asset.documents)
                    )
            for val in asset.valuations:
                session.add(
                    AssetValuation(
                        asset_id=orm_asset.id,
                        on=val.on,
                        value_paise=val.value_paise,
                        source=val.source,
                        note=val.note,
                    )
                )
                _row_count(imported, "valuations")
            for disposal in asset.disposals:
                session.add(
                    Disposal(
                        asset_id=orm_asset.id,
                        on=disposal.on,
                        quantity_sold=disposal.quantity_sold,
                        proceeds_paise=disposal.proceeds_paise,
                        expenses_paise=disposal.expenses_paise,
                        cost_basis_paise=disposal.cost_basis_paise,
                        note=disposal.note,
                    )
                )
                _row_count(imported, "disposals")
            for txn in asset.business_transactions:
                session.add(
                    BusinessTransaction(
                        asset_id=orm_asset.id,
                        kind=txn.kind,
                        owner=txn.owner,
                        on=txn.on,
                        amount_paise=txn.amount_paise,
                        reinvested_paise=txn.reinvested_paise,
                        note=txn.note,
                    )
                )
                _row_count(imported, "business_transactions")
            for inv_txn in asset.investment_transactions:
                session.add(
                    InvestmentTransaction(
                        asset_id=orm_asset.id,
                        kind=inv_txn.kind,
                        on=inv_txn.on,
                        amount_paise=inv_txn.amount_paise,
                        units=inv_txn.units,
                        nav_paise=inv_txn.nav_paise,
                        note=inv_txn.note,
                    )
                )
                _row_count(imported, "investment_transactions")

        # Credit cards and monthly bills (after assets so paid_from_asset_index resolves).
        credit_card_ids_by_index: dict[int, int] = {}
        for cc_index, card in enumerate(prepared_cards):
            orm_card = CreditCard(
                household_id=household_id,
                name=card.name.strip(),
                issuer=card.issuer.strip() if card.issuer and card.issuer.strip() else None,
                last4=card.last4,
                owner=card.owner,
                credit_limit_paise=card.credit_limit_paise,
                statement_day=card.statement_day,
                due_day=card.due_day,
                annual_fee_paise=card.annual_fee_paise,
                fee_waiver_spend_paise=card.fee_waiver_spend_paise,
                fee_renewal_month=card.fee_renewal_month,
                statement_password_enc=None,
                notes=card.notes.strip() if card.notes and card.notes.strip() else None,
                status=card.status,
                closed_on=card.closed_on if card.status == "closed" else None,
            )
            session.add(orm_card)
            await session.flush()
            credit_card_ids_by_index[cc_index] = orm_card.id
            _row_count(imported, "credit_cards")
        for bill in payload.credit_card_bills:
            orm_bill = CreditCardBill(
                household_id=household_id,
                credit_card_id=credit_card_ids_by_index[bill.credit_card_index],
                billing_month=bill.billing_month,
                statement_date=bill.statement_date,
                due_date=bill.due_date,
                statement_amount_paise=bill.statement_amount_paise,
                paid_amount_paise=bill.paid_amount_paise,
                paid_on=bill.paid_on,
                paid_via_app=(
                    bill.paid_via_app.strip()
                    if bill.paid_via_app and bill.paid_via_app.strip()
                    else None
                ),
                paid_from_asset_id=(
                    asset_ids_by_index[bill.paid_from_asset_index]
                    if bill.paid_from_asset_index is not None
                    else None
                ),
                status=bill.status,
                note=bill.note.strip() if bill.note and bill.note.strip() else None,
            )
            session.add(orm_bill)
            await session.flush()
            _row_count(imported, "credit_card_bills")
            for split in bill.splits:
                session.add(
                    CreditCardBillSplit(
                        bill_id=orm_bill.id,
                        member_label=split.member_label.strip(),
                        amount_paise=split.amount_paise,
                        reimbursed=split.reimbursed,
                        note=split.note.strip() if split.note and split.note.strip() else None,
                    )
                )
                _row_count(imported, "credit_card_bill_splits")

        # Loans, schedules and payments
        for l_index, loan in enumerate(prepared_loans):
            split_flags = _resolved_payment_split_flags(loan)
            orm_loan = Loan(
                household_id=household_id,
                type=loan.type,
                name=loan.name.strip(),
                lender=loan.lender,
                owner=loan.owner,
                principal_paise=loan.principal_paise,
                annual_rate_pct=loan.annual_rate_pct,
                tenure_months=loan.tenure_months,
                emi_paise=loan.emi_paise,
                base_tenure_months=(
                    loan.base_tenure_months
                    if loan.base_tenure_months is not None
                    else loan.tenure_months
                ),
                base_emi_paise=(
                    loan.base_emi_paise
                    if loan.base_emi_paise is not None
                    else loan.emi_paise
                ),
                first_due_on=loan.first_due_on,
                start_on=loan.start_on,
                maturity_on=loan.maturity_on,
                opening_paid_instalments=loan.opening_paid_instalments,
                outstanding_principal_paise=loan.outstanding_principal_paise,
                remaining_total_paise=loan.remaining_total_paise,
                status=loan.status,
                closed_on=loan.closed_on,
                closure_type=loan.closure_type,
                collateral=loan.collateral,
            )
            session.add(orm_loan)
            await session.flush()
            _row_count(imported, "loans")
            if media_plan is not None:
                _add_restored_media(
                    session, media_plan, "loan", l_index, orm_loan.id, household_id, imported
                )
            elif loan.documents:
                skipped["entity_documents"] = (
                    skipped.get("entity_documents", 0) + len(loan.documents)
                )
            for item in loan.schedule:
                session.add(
                    LoanScheduleItem(
                        loan_id=orm_loan.id,
                        number=item.number,
                        due_on=item.due_on,
                        emi_paise=item.emi_paise,
                        principal_paise=item.principal_paise,
                        interest_paise=item.interest_paise,
                        balance_paise=item.balance_paise,
                    )
                )
                _row_count(imported, "loan_schedule_items")
            for p_index, payment in enumerate(loan.payments):
                session.add(
                    LoanPayment(
                        loan_id=orm_loan.id,
                        on=payment.on,
                        amount_paise=payment.amount_paise,
                        principal_paise=payment.principal_paise,
                        interest_paise=payment.interest_paise,
                        fees_paise=payment.fees_paise,
                        mode=payment.mode,
                        note=payment.note,
                        is_prepayment=payment.is_prepayment,
                        recast_snapshot=payment.recast_snapshot,
                        split_explicit=split_flags[p_index],
                    )
                )
                _row_count(imported, "loan_payments")

        # Insurance policies and premiums
        for p_index, policy in enumerate(prepared_policies):
            orm_policy = InsurancePolicy(
                household_id=household_id,
                category=policy.category,
                name=policy.name.strip(),
                owner=policy.owner,
                insurer=policy.insurer,
                policy_no=policy.policy_no,
                covered=policy.covered,
                sum_insured_paise=policy.sum_insured_paise,
                premium_paise=policy.premium_paise,
                frequency=policy.frequency,
                due_rule=policy.due_rule,
                next_due_on=policy.next_due_on,
                status=policy.status,
            )
            session.add(orm_policy)
            await session.flush()
            _row_count(imported, "insurance_policies")
            if media_plan is not None:
                _add_restored_media(
                    session,
                    media_plan,
                    "insurance_policy",
                    p_index,
                    orm_policy.id,
                    household_id,
                    imported,
                )
            elif policy.documents:
                skipped["entity_documents"] = (
                    skipped.get("entity_documents", 0) + len(policy.documents)
                )
            for premium in policy.premiums:
                session.add(
                    PremiumPayment(
                        policy_id=orm_policy.id,
                        on=premium.on,
                        amount_paise=premium.amount_paise,
                        period_covered=premium.period_covered,
                        note=premium.note,
                    )
                )
                _row_count(imported, "premium_payments")

        # Goals follow assets so direct links can resolve their portable asset indexes.
        for goal in payload.goals:
            goal_row = existing_goals.get(_owner_key(goal.name)) if mode == "merge" else None
            if goal_row is None:
                goal_row = Goal(
                    household_id=household_id,
                    name=goal.name.strip(),
                    target_amount_paise=goal.target_amount_paise,
                    target_date=goal.target_date,
                    owner=goal.owner,
                    status=goal.status,
                    notes=goal.notes,
                    sort_order=goal.sort_order,
                )
                session.add(goal_row)
            else:
                goal_row.name = goal.name.strip()
                goal_row.target_amount_paise = goal.target_amount_paise
                goal_row.target_date = goal.target_date
                goal_row.owner = goal.owner
                goal_row.status = goal.status
                goal_row.notes = goal.notes
                goal_row.sort_order = goal.sort_order
                await session.execute(
                    delete(GoalLink).where(
                        GoalLink.household_id == household_id,
                        GoalLink.goal_id == goal_row.id,
                    )
                )
            await session.flush()
            _row_count(imported, "goals")
            for link in goal.links:
                session.add(
                    GoalLink(
                        household_id=household_id,
                        goal_id=goal_row.id,
                        link_type=link.link_type,
                        asset_id=(
                            asset_ids_by_index[link.asset_index]
                            if link.asset_index is not None
                            else None
                        ),
                        category=link.category,
                        allocation_pct=link.allocation_pct,
                    )
                )
                _row_count(imported, "goal_links")
        # Expense categories and expenses: merge reuses categories by name and skips
        # external_ref duplicates; replace restores both.
        expense_category_ids: dict[str, int] = {}
        pending_expense_categories: list[tuple[str, ExpenseCategory]] = []
        for category_item in payload.expense_categories:
            category_key = _owner_key(category_item.name)
            existing_category = existing_expense_categories.get(category_key)
            if existing_category is not None:
                expense_category_ids[category_key] = existing_category.id
                _row_count(skipped, "expense_categories")
                continue
            category_row = ExpenseCategory(
                household_id=household_id,
                name=category_item.name.strip(),
                bucket=category_item.bucket,
                color=category_item.color,
                monthly_budget_paise=category_item.monthly_budget_paise,
                sort_order=category_item.sort_order,
            )
            session.add(category_row)
            pending_expense_categories.append((category_key, category_row))
            _row_count(imported, "expense_categories")
        await session.flush()
        for category_key, category_row in pending_expense_categories:
            expense_category_ids[category_key] = category_row.id
        for e_index, expense_item in enumerate(payload.expenses):
            external_ref = (
                expense_item.external_ref.strip()
                if expense_item.external_ref is not None
                else None
            )
            if external_ref is not None and (
                expense_item.source,
                external_ref,
            ) in existing_expense_refs:
                _row_count(skipped, "expenses")
                continue
            card_target = expense_credit_card_targets[e_index]
            if card_target is None:
                credit_card_id = None
            elif card_target[0] == "payload":
                credit_card_id = credit_card_ids_by_index[card_target[1]]
            else:
                credit_card_id = card_target[1]
            session.add(
                Expense(
                    household_id=household_id,
                    on=expense_item.on,
                    label=expense_item.label.strip(),
                    amount_paise=expense_item.amount_paise,
                    category_id=(
                        expense_category_ids[_owner_key(expense_item.category)]
                        if expense_item.category is not None
                        else None
                    ),
                    owner=expense_item.owner,
                    payment_method=expense_item.payment_method,
                    asset_id=(
                        asset_ids_by_index[expense_item.asset_index]
                        if expense_item.asset_index is not None
                        else None
                    ),
                    credit_card_id=credit_card_id,
                    note=expense_item.note,
                    source=expense_item.source,
                    external_ref=external_ref,
                )
            )
            _row_count(imported, "expenses")

        # Income
        for income_item in payload.income:
            income_key = (income_item.month, _owner_key(income_item.owner))
            if mode == "merge" and income_key in existing_income:
                existing_income_row = existing_income[income_key]
                existing_income_row.take_home_paise = income_item.take_home_paise
                existing_income_row.owner = income_item.owner
            else:
                session.add(
                    IncomeRecord(
                        household_id=household_id,
                        month=income_item.month,
                        owner=income_item.owner,
                        take_home_paise=income_item.take_home_paise,
                    )
                )
            _row_count(imported, "income_records")

        # Snapshots
        for snapshot in payload.snapshots:
            existing_snapshot = existing_snapshots.get(snapshot.month)
            if mode == "merge" and existing_snapshot is not None:
                if existing_snapshot.locked:
                    _row_count(skipped, "snapshots_locked")
                    continue
                existing_snapshot.source = snapshot.source
                existing_snapshot.assets_paise = snapshot.assets_paise
                existing_snapshot.liabilities_paise = snapshot.liabilities_paise
                existing_snapshot.net_worth_paise = snapshot.net_worth_paise
                existing_snapshot.invested_paise = snapshot.invested_paise
                existing_snapshot.note = snapshot.note
            else:
                session.add(
                    MonthlySnapshot(
                        household_id=household_id,
                        month=snapshot.month,
                        source=snapshot.source,
                        assets_paise=snapshot.assets_paise,
                        liabilities_paise=snapshot.liabilities_paise,
                        net_worth_paise=snapshot.net_worth_paise,
                        invested_paise=snapshot.invested_paise,
                        note=snapshot.note,
                        locked=snapshot.locked,
                    )
                )
            _row_count(imported, "snapshots")

        # Activity history: replace restores exported events; merge keeps existing history.
        if mode == "replace" and payload.activity:
            for event in payload.activity:
                session.add(
                    ActivityEvent(
                        household_id=household_id,
                        occurred_at=_ensure_utc(event.occurred_at),
                        actor=event.actor,
                        source=event.source,
                        action=event.action,
                        summary=event.summary,
                    )
                )
                _row_count(imported, "activity_events")

        summary_bits = ", ".join(f"{key}: {value}" for key, value in sorted(imported.items()))
        await record_activity(
            session,
            household_id=household_id,
            action="import.completed",
            summary=f"Imported backup ({mode})" + (f": {summary_bits}" if summary_bits else ""),
            actor=actor,
            source="web",
            after={"mode": mode, "imported": imported, "skipped": skipped},
        )
        completion_event: ActivityEvent | None = None
        if full_restore_audit:
            completion_event = await record_activity(
                session,
                household_id=household_id,
                action="household.full_restore_completed",
                summary=(
                    "Full household backup restored"
                    f": {imported.get('asset_images', 0)} images,"
                    f" {imported.get('entity_documents', 0)} documents,"
                    f" {imported.get('credit_cards', 0)} credit cards,"
                    f" {imported.get('credit_card_bills', 0)} credit card bills,"
                    f" {imported.get('credit_card_bill_splits', 0)} bill splits"
                ),
                actor=actor,
                source="web",
                after={
                    "imported": {
                        key: imported[key]
                        for key in (
                            "assets",
                            "loans",
                            "insurance_policies",
                            "credit_cards",
                            "credit_card_bills",
                            "credit_card_bill_splits",
                            "asset_images",
                            "entity_documents",
                        )
                        if key in imported
                    }
                },
            )
        await session.flush()
        # Capture primitive values before commit/rollback so no ORM attribute is lazily loaded
        # after an ambiguous rollback (which would raise MissingGreenlet under asyncio).
        completion_event_id = completion_event.id if completion_event is not None else None
        committed = False
        pending_commit_exception: BaseException | None = None
        try:
            await session.commit()
            committed = True
        except BaseException as commit_exc:
            # Any commit() exception, including real DBAPI commit failures after the server
            # processed COMMIT (where SQLAlchemy may still report an active transaction), is
            # ambiguous unless a fresh-session probe positively confirms the restored rows.
            # Never use session.in_transaction() as proof of rollback and never delete
            # installed files merely because probes saw no rows.
            await _rollback_session_best_effort(session)
            is_full_restore = media_plan is not None or full_restore_audit
            if not is_full_restore:
                raise DomainError(
                    "Import completion could not be confirmed; verify data before retrying"
                ) from commit_exc
            outcome = await _confirm_restore_commit(
                household_id,
                completion_event_id,
                media_plan,
            )
            if outcome == "committed":
                committed = True
                if not isinstance(commit_exc, Exception):
                    pending_commit_exception = commit_exc
                    if media_plan is not None:
                        media_plan.preserve_installed()
            else:
                if media_plan is not None:
                    media_plan.preserve_installed()
                raise RestoreOutcomeUnconfirmedError(
                    "Full backup restore completion could not be confirmed; outcome unconfirmed "
                    "and manual verification is needed before retrying (newly copied files "
                    "were preserved for reconciliation)"
                ) from commit_exc
        if not committed:  # pragma: no cover - defensive; commit path raises otherwise
            raise DomainError("import failed; no changes were saved")
    except DomainError:
        await _rollback_and_cleanup_media(session, media_plan)
        raise
    except Exception as exc:  # noqa: BLE001
        await _rollback_and_cleanup_media(session, media_plan)
        raise DomainError("import failed; no changes were saved") from exc
    except BaseException:
        await _rollback_and_cleanup_media(session, media_plan)
        raise
    if removed_image_files:
        await anyio.to_thread.run_sync(
            asset_images_service.remove_files,
            removed_image_files,
            abandon_on_cancel=False,
        )
    if removed_document_files:
        await anyio.to_thread.run_sync(
            entity_documents_service.remove_files,
            removed_document_files,
            abandon_on_cancel=False,
        )
    if pending_commit_exception is not None:
        raise pending_commit_exception

    mode_text = "Merge" if mode == "merge" else "Replace"
    message = format_import_message(f"{mode_text} import complete", imported)
    return ImportResult(
        mode=mode,
        household_updated=household_updated,
        imported=imported,
        skipped=skipped,
        message=message,
    )

