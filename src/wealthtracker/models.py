"""SQLAlchemy ORM models.

Money is stored as integer paise in ``BigInteger`` columns. Enums are plain strings
(portable across Postgres/SQLite). JSON fields use the portable ``JSON`` type.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from wealthtracker.db import Base


class ExactDecimal(TypeDecorator):
    """Decimal stored as NUMERIC on PostgreSQL and exact text on SQLite.

    SQLite has no exact fixed-point decimal type: SQLAlchemy's Numeric binds Decimal values
    through REAL (double precision), silently corrupting high-precision units/NAV values
    above 2^53. Storing the canonical plain decimal string in a TEXT-affinity column keeps
    the exact Decimal round-trip; PostgreSQL keeps `Numeric(precision, scale)`.
    """

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int, scale: int) -> None:
        super().__init__()
        self.precision = precision
        self.scale = scale

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(40))
        return dialect.type_descriptor(Numeric(self.precision, self.scale))

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
        if dialect.name == "sqlite":
            return format(decimal_value, "f")
        return decimal_value

    def process_result_value(self, value: Any, dialect: Any) -> Decimal | None:
        del dialect
        if value is None:
            return None
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))


class Household(Base):
    __tablename__ = "households"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="Household")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    financial_year_start_month: Mapped[int] = mapped_column(default=4)
    include_card_bills_in_liabilities: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class Owner(Base):
    __tablename__ = "owners"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class CustomView(Base):
    """Saved group of family members for a combined net-worth/list view."""

    __tablename__ = "custom_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    members: Mapped[list] = mapped_column(JSON, default=list)  # canonical owner names
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint(
            "(units IS NULL AND nav_paise IS NULL) OR "
            "(units IS NOT NULL AND nav_paise IS NOT NULL)",
            name="ck_assets_units_nav_pair",
        ),
        CheckConstraint(
            "units IS NULL OR CAST(units AS NUMERIC) > 0", name="ck_assets_units_positive"
        ),
        CheckConstraint(
            "nav_paise IS NULL OR CAST(nav_paise AS NUMERIC) > 0",
            name="ck_assets_nav_paise_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)  # business, real_estate, gold, ...
    name: Mapped[str] = mapped_column(String(160))
    owner_allocations: Mapped[dict] = mapped_column(JSON, default=dict)  # {owner_name: pct}
    acquired_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    invested_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    current_value_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    valuation_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Optional fixed monthly contribution for investment-ledger accounts (NPS/EPF/stocks/MF).
    monthly_investment_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    # Optional units + NAV tracking for stocks/mutual funds (value = round(units × nav_paise)).
    units: Mapped[Decimal | None] = mapped_column(ExactDecimal(20, 6), nullable=True)
    nav_paise: Mapped[Decimal | None] = mapped_column(ExactDecimal(20, 4), nullable=True)
    # Optional generic quantity tracking for partial disposals on non-investment assets.
    quantity_total: Mapped[Decimal | None] = mapped_column(ExactDecimal(20, 6), nullable=True)
    quantity_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / sold / archived
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)  # category-specific fields (e.g. real-estate costs)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class AssetImage(Base):
    """Metadata for an uploaded asset image; bytes live under WT_UPLOADS_DIR."""

    __tablename__ = "asset_images"
    __table_args__ = (
        UniqueConstraint("asset_id", "sort_order", name="uq_asset_images_asset_sort"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    filename: Mapped[str] = mapped_column(String(120), unique=True)
    original_name: Mapped[str] = mapped_column(String(255), default="image")
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    sort_order: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class EntityDocument(Base):
    """Metadata for a private document attached to an asset, loan or insurance policy.

    Exactly one of ``asset_id``/``loan_id``/``insurance_policy_id`` is set. Another row is
    always scoped by ``household_id``; binaries live under ``WT_UPLOADS_DIR/documents`` with
    random UUID names and are never embedded in JSON exports.
    """

    __tablename__ = "entity_documents"
    __table_args__ = (
        CheckConstraint(
            "(CASE WHEN asset_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN loan_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN insurance_policy_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_entity_documents_one_entity",
        ),
        CheckConstraint(
            "content_type IN ('application/pdf', 'image/jpeg', 'image/png', "
            "'image/webp', 'text/plain')",
            name="ck_entity_documents_content_type",
        ),
        CheckConstraint("size_bytes > 0", name="ck_entity_documents_size_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id"), nullable=True, index=True
    )
    loan_id: Mapped[int | None] = mapped_column(
        ForeignKey("loans.id"), nullable=True, index=True
    )
    insurance_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey("insurance_policies.id"), nullable=True, index=True
    )
    filename: Mapped[str] = mapped_column(String(120), unique=True)
    original_name: Mapped[str] = mapped_column(String(255), default="document")
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    uploaded_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )


class AssetValuation(Base):
    __tablename__ = "asset_valuations"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    on: Mapped[date] = mapped_column(Date, default=date.today)
    value_paise: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual / live / import
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Disposal(Base):
    __tablename__ = "disposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    on: Mapped[date] = mapped_column(Date, default=date.today)
    quantity_sold: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    proceeds_paise: Mapped[int] = mapped_column(BigInteger)
    expenses_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    cost_basis_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class InvestmentTransaction(Base):
    """Investment-account ledger entry for nps, epf, stocks and mutual_funds assets.

    ``kind`` is ``investment`` (contribution), ``redemption`` (withdrawal) or ``value_update``
    (``amount_paise`` = new total current value as of ``on``).
    """

    __tablename__ = "investment_transactions"
    __table_args__ = (
        CheckConstraint(
            "(units IS NULL AND nav_paise IS NULL) OR "
            "(units IS NOT NULL AND nav_paise IS NOT NULL)",
            name="ck_investment_transactions_units_nav_pair",
        ),
        CheckConstraint(
            "units IS NULL OR CAST(units AS NUMERIC) > 0",
            name="ck_investment_transactions_units_positive",
        ),
        CheckConstraint(
            "nav_paise IS NULL OR CAST(nav_paise AS NUMERIC) > 0",
            name="ck_investment_transactions_nav_paise_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # investment / redemption / value_update
    on: Mapped[date] = mapped_column(Date, default=date.today)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    # Units + NAV snapshot for value_update entries recorded from units/NAV tracking.
    units: Mapped[Decimal | None] = mapped_column(ExactDecimal(20, 6), nullable=True)
    nav_paise: Mapped[Decimal | None] = mapped_column(ExactDecimal(20, 4), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class Loan(Base):
    __tablename__ = "loans"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    type: Mapped[str] = mapped_column(String(20), default="personal")  # personal/shop/gold/other
    name: Mapped[str] = mapped_column(String(160))
    lender: Mapped[str | None] = mapped_column(String(160), nullable=True)
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    principal_paise: Mapped[int] = mapped_column(BigInteger)
    annual_rate_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=0)
    tenure_months: Mapped[int] = mapped_column(default=0)
    emi_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    # Original (pre-recast) contractual terms; recasts mutate tenure_months/emi_paise.
    base_tenure_months: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    base_emi_paise: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default=text("0")
    )
    first_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Gold loans: pledge (start) date and closing/maturity date (usually start + 11 months).
    start_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    maturity_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    opening_paid_instalments: Mapped[int] = mapped_column(default=0)
    outstanding_principal_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    remaining_total_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / closed
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    closure_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # normal/foreclosed
    collateral: Mapped[dict] = mapped_column(JSON, default=dict)  # gold reference only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class LoanScheduleItem(Base):
    __tablename__ = "loan_schedule_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"), index=True)
    number: Mapped[int] = mapped_column()
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    emi_paise: Mapped[int] = mapped_column(BigInteger)
    principal_paise: Mapped[int] = mapped_column(BigInteger)
    interest_paise: Mapped[int] = mapped_column(BigInteger)
    balance_paise: Mapped[int] = mapped_column(BigInteger)


class LoanPayment(Base):
    __tablename__ = "loan_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"), index=True)
    on: Mapped[date] = mapped_column(Date, default=date.today)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    principal_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    interest_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    fees_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    mode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_prepayment: Mapped[bool] = mapped_column(Boolean, default=False)
    # Regular-loan prepayments store the pre-recast schedule/terms for safe reversal.
    recast_snapshot: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    # True when principal/interest were entered explicitly and must survive unrelated replay.
    split_explicit: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )


class InsurancePolicy(Base):
    __tablename__ = "insurance_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    category: Mapped[str] = mapped_column(String(20), default="life")  # life/health/vehicle/other
    name: Mapped[str] = mapped_column(String(160))
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)  # family member
    insurer: Mapped[str | None] = mapped_column(String(160), nullable=True)
    policy_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    covered: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sum_insured_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    premium_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    frequency: Mapped[str] = mapped_column(String(20), default="annual")
    due_rule: Mapped[dict] = mapped_column(JSON, default=dict)
    next_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")


class PremiumPayment(Base):
    __tablename__ = "premium_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("insurance_policies.id"), index=True)
    on: Mapped[date] = mapped_column(Date, default=date.today)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    period_covered: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class IncomeRecord(Base):
    __tablename__ = "income_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # "YYYY-MM"
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)  # family member; NULL = unassigned
    take_home_paise: Mapped[int] = mapped_column(BigInteger)


class IncomeEntry(Base):
    __tablename__ = "income_entries"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_income_entries_amount_positive"),
        CheckConstraint(
            "category IN ('salary', 'freelance', 'bonus', 'rental', 'dividend', 'interest', 'gift', 'other')",
            name="ck_income_entries_category",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)  # "YYYY-MM"
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    label: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40), default="salary")
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )


class MonthlySnapshot(Base):
    __tablename__ = "monthly_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    source: Mapped[str] = mapped_column(String(20), default="auto")  # imported/manual/auto
    assets_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    liabilities_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    net_worth_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    invested_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)


class MonthlySnapshotOwner(Base):
    __tablename__ = "monthly_snapshot_owners"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "owner", name="uq_monthly_snapshot_owners_snapshot_owner"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("monthly_snapshots.id", ondelete="CASCADE"), index=True
    )
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    owner: Mapped[str] = mapped_column(String(80))
    assets_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    liabilities_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    net_worth_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    invested_paise: Mapped[int] = mapped_column(BigInteger, default=0)


class MonthlySnapshotBucket(Base):
    __tablename__ = "monthly_snapshot_buckets"
    __table_args__ = (
        Index("ix_monthly_snapshot_buckets_lookup", "household_id", "kind", "bucket", "month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("monthly_snapshots.id", ondelete="CASCADE"), index=True
    )
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))  # "asset_group" | "loan_type"
    bucket: Mapped[str] = mapped_column(String(60))
    assets_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    invested_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    liabilities_paise: Mapped[int] = mapped_column(BigInteger, default=0)


class MetalRate(Base):
    __tablename__ = "metal_rates"

    id: Mapped[int] = mapped_column(primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())
    gold24k_per_gram: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    gold22k_per_gram: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    gold18k_per_gram: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    silver999_per_gram: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    platinum999_per_gram: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    override: Mapped[bool] = mapped_column(Boolean, default=False)


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())
    actor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="web")  # web/import/agent
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(String(500))
    before_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class NotificationDismissal(Base):
    """Per-user dismissal of a notification item key (kind + entity + due date)."""

    __tablename__ = "notification_dismissals"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "item_key",
            name="uq_notification_dismissals_user_item_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    item_key: Mapped[str] = mapped_column(String(200), index=True)
    dismissed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )


class AgentToken(Base):
    __tablename__ = "agent_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    scopes: Mapped[str] = mapped_column(String(200), default="wealth:read")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Creator is tracked so deactivation/demotion can revoke REST tokens created by that user
    # and bearer auth can re-check the creator's active/owner status (legacy rows may be null).
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="owner")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)


class PasswordResetToken(Base):
    """Single-use, short-lived password reset token stored only as a SHA-256 hash."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class HouseholdInvite(Base):
    """Single-use household invite; only the SHA-256 token hash is stored.

    The plaintext token appears in the generated accept link returned to the inviting owner
    (and, when configured, emailed) and is never persisted, logged or written to audit rows.
    """

    __tablename__ = "household_invites"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'member')", name="ck_household_invites_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[str] = mapped_column(String(20), default="member")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    invited_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )
    accepted_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )


class OAuthClient(Base):
    """Dynamically registered public OAuth 2.1 client (PKCE, no client secret)."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_name: Mapped[str] = mapped_column(String(120))
    redirect_uris: Mapped[list] = mapped_column(JSON, default=list)
    grant_types: Mapped[list] = mapped_column(JSON, default=list)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    token_endpoint_auth_method: Mapped[str] = mapped_column(String(30), default="none")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class OAuthAuthCode(Base):
    """Single-use short-lived authorization code bound to user, household and PKCE."""

    __tablename__ = "oauth_auth_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    family_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.client_id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    redirect_uri: Mapped[str] = mapped_column(String(512))
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    audience: Mapped[str] = mapped_column(String(255))
    code_challenge: Mapped[str] = mapped_column(String(128))
    code_challenge_method: Mapped[str] = mapped_column(String(10), default="S256")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class OAuthToken(Base):
    """Hashed opaque OAuth access/refresh token bound to household, user, client, audience."""

    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)
    family_id: Mapped[str] = mapped_column(String(64), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.client_id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    audience: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class BusinessTransaction(Base):
    """Member capital-account ledger entry for a business asset.

    ``kind`` is ``investment``, ``profit`` (``reinvested_paise`` stays in capital,
    the rest is profit taken out) or ``capital_withdrawal``.
    """

    __tablename__ = "business_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # investment / profit / capital_withdrawal
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)  # family member
    on: Mapped[date] = mapped_column(Date, default=date.today)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    reinvested_paise: Mapped[int] = mapped_column(BigInteger, default=0)  # profit entries only
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class IdempotencyKey(Base):
    """Stored response for safe replay of unsafe API requests with Idempotency-Key."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "household_id",
            "key",
            name="uq_idempotency_keys_household_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    key: Mapped[str] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int]
    response_body: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(100), default="application/json")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class CashTransaction(Base):
    """Ledger entry for bank/cash asset transaction tracking and reconciliation.

    ``kind`` is ``opening``, ``deposit``, ``withdrawal``, ``interest`` or ``adjustment``.
    ``amount_paise`` is positive for all kinds except ``adjustment``, which accepts a
    signed non-zero delta.
    """

    __tablename__ = "cash_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    on: Mapped[date] = mapped_column(Date, default=date.today)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    counterparty: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class UserTotp(Base):
    """Per-user TOTP 2FA enrollment state, replay step, and hashed recovery codes."""

    __tablename__ = "user_totp"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    secret: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_used_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recovery_codes_json: Mapped[list] = mapped_column(JSON, default=list)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class CreditCard(Base):
    """Household credit card metadata, billing cycle settings, and encrypted statement password."""

    __tablename__ = "credit_cards"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    issuer: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    credit_limit_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    statement_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_day: Mapped[int] = mapped_column(Integer)
    annual_fee_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    fee_waiver_spend_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fee_renewal_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statement_password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class CreditCardBill(Base):
    """Monthly statement and payment tracking for a credit card."""

    __tablename__ = "credit_card_bills"
    __table_args__ = (
        UniqueConstraint("credit_card_id", "billing_month", name="uq_credit_card_bills_card_month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    credit_card_id: Mapped[int] = mapped_column(ForeignKey("credit_cards.id"), index=True)
    billing_month: Mapped[str] = mapped_column(String(7))
    statement_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    statement_amount_paise: Mapped[int] = mapped_column(BigInteger)
    paid_amount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_via_app: Mapped[str | None] = mapped_column(String(80), nullable=True)
    paid_from_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="unpaid")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())


class CreditCardBillSplit(Base):
    """Per-member reimbursement split against a credit card bill."""

    __tablename__ = "credit_card_bill_splits"

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(
        ForeignKey("credit_card_bills.id", ondelete="CASCADE"), index=True
    )
    member_label: Mapped[str] = mapped_column(String(80))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    reimbursed: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ExpenseCategory(Base):
    """Household-scoped spending category mapped to a Money Flow bucket."""

    __tablename__ = "expense_categories"
    __table_args__ = (
        Index(
            "uq_expense_categories_household_lower_name",
            "household_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    bucket: Mapped[str] = mapped_column(String(20))  # needs/wants/loan/investment/excluded
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    monthly_budget_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )


class Expense(Base):
    """Day-to-day household expense entry for Money Flow tracking."""

    __tablename__ = "expenses"
    __table_args__ = (
        Index(
            "uq_expenses_household_source_external_ref",
            "household_id",
            "source",
            "external_ref",
            unique=True,
            postgresql_where=text("external_ref IS NOT NULL"),
            sqlite_where=text("external_ref IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    on: Mapped[date] = mapped_column(Date, index=True)
    label: Mapped[str] = mapped_column(String(200))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("expense_categories.id"), nullable=True, index=True
    )
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    payment_method: Mapped[str] = mapped_column(
        String(20), default="upi", server_default=text("'upi'")
    )
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    credit_card_id: Mapped[int | None] = mapped_column(
        ForeignKey("credit_cards.id"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source: Mapped[str] = mapped_column(
        String(20), default="web", server_default=text("'web'")
    )
    external_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )


class RecurringExpense(Base):
    """Scheduled recurring household expense or bill template."""

    __tablename__ = "recurring_expenses"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_recurring_expenses_amount_positive"),
        CheckConstraint(
            "cadence IN ('monthly', 'quarterly', 'yearly')",
            name="ck_recurring_expenses_cadence",
        ),
        CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="ck_recurring_expenses_day_of_month",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    label: Mapped[str] = mapped_column(String(200))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("expense_categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    payment_method: Mapped[str] = mapped_column(
        String(20), default="upi", server_default=text("'upi'")
    )
    credit_card_id: Mapped[int | None] = mapped_column(
        ForeignKey("credit_cards.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cadence: Mapped[str] = mapped_column(
        String(20), default="monthly", server_default=text("'monthly'")
    )
    day_of_month: Mapped[int] = mapped_column(Integer)
    next_due_date: Mapped[date] = mapped_column(Date, index=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    last_logged_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )


class Goal(Base):
    """Household financial goal: a target corpus tracked against linked assets."""

    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("target_amount_paise > 0", name="ck_goals_target_positive"),
        CheckConstraint(
            "status IN ('active', 'achieved', 'paused', 'archived')",
            name="ck_goals_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    target_amount_paise: Mapped[int] = mapped_column(BigInteger)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner: Mapped[str | None] = mapped_column(String(80), nullable=True)  # NULL = shared
    status: Mapped[str] = mapped_column(String(20), default="active", server_default=text("'active'"))
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )


class GoalLink(Base):
    """Links a goal to one asset (``link_type='asset'``) or one asset category."""

    __tablename__ = "goal_links"
    __table_args__ = (
        CheckConstraint(
            "(link_type = 'asset' AND asset_id IS NOT NULL AND category IS NULL) OR "
            "(link_type = 'category' AND category IS NOT NULL AND asset_id IS NULL)",
            name="ck_goal_links_target",
        ),
        CheckConstraint(
            "allocation_pct >= 1 AND allocation_pct <= 100",
            name="ck_goal_links_allocation_pct",
        ),
        Index(
            "uq_goal_links_goal_asset",
            "goal_id",
            "asset_id",
            unique=True,
            postgresql_where=text("asset_id IS NOT NULL"),
            sqlite_where=text("asset_id IS NOT NULL"),
        ),
        Index(
            "uq_goal_links_goal_category",
            "goal_id",
            "category",
            unique=True,
            postgresql_where=text("category IS NOT NULL"),
            sqlite_where=text("category IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("goals.id", ondelete="CASCADE"), index=True
    )
    link_type: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    allocation_pct: Mapped[int] = mapped_column(Integer, default=100, server_default=text("100"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )


class PendingTransaction(Base):
    """Parsed bank/UPI transaction awaiting user review (Confirm or Ignore)."""

    __tablename__ = "pending_transactions"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_pending_transactions_amount_positive"),
        CheckConstraint(
            "source IN ('email', 'sms')",
            name="ck_pending_transactions_source",
        ),
        CheckConstraint(
            "direction IN ('debit', 'credit')",
            name="ck_pending_transactions_direction",
        ),
        CheckConstraint(
            "confidence IN ('high', 'medium', 'low')",
            name="ck_pending_transactions_confidence",
        ),
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'ignored')",
            name="ck_pending_transactions_status",
        ),
        UniqueConstraint(
            "household_id",
            "fingerprint",
            name="uq_pending_transactions_household_fingerprint",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))
    bank: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(160), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(240), nullable=True)
    occurred_on: Mapped[date] = mapped_column(Date, index=True)
    direction: Mapped[str] = mapped_column(String(10))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    merchant: Mapped[str] = mapped_column(String(200))
    account_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payment_method: Mapped[str] = mapped_column(
        String(32), default="upi", server_default=text("'upi'")
    )
    suggested_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("expense_categories.id", ondelete="SET NULL"), nullable=True
    )
    confidence: Mapped[str] = mapped_column(
        String(12), default="medium", server_default=text("'medium'")
    )
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default=text("'pending'"), index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    raw_snippet: Mapped[str | None] = mapped_column(String(300), nullable=True)
    linked_expense_id: Mapped[int | None] = mapped_column(
        ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True
    )
    linked_income_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("income_entries.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=text("CURRENT_TIMESTAMP")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ImapConfig(Base):
    """Per-household UI-configurable IMAP settings (password Fernet-encrypted at rest)."""

    __tablename__ = "imap_configs"
    __table_args__ = (
        CheckConstraint("port >= 1 AND port <= 65535", name="ck_imap_configs_port"),
        CheckConstraint(
            "poll_interval_minutes >= 5 AND poll_interval_minutes <= 1440",
            name="ck_imap_configs_poll_interval",
        ),
        CheckConstraint(
            "lookback_days >= 1 AND lookback_days <= 30",
            name="ck_imap_configs_lookback_days",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), unique=True, index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=993, server_default=text("993"))
    username: Mapped[str] = mapped_column(String(255))
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    folder: Mapped[str] = mapped_column(
        String(120), default="INBOX", server_default=text("'INBOX'")
    )
    poll_interval_minutes: Mapped[int] = mapped_column(
        Integer, default=15, server_default=text("15")
    )
    lookback_days: Mapped[int] = mapped_column(Integer, default=7, server_default=text("7"))
    sender_allowlist: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )


class SlmConfig(Base):
    """Per-household optional local SLM parser settings (API key Fernet-encrypted at rest)."""

    __tablename__ = "slm_configs"
    __table_args__ = (
        CheckConstraint(
            "timeout_seconds >= 2 AND timeout_seconds <= 60",
            name="ck_slm_configs_timeout_seconds",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), unique=True, index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    base_url: Mapped[str] = mapped_column(String(500))
    model: Mapped[str] = mapped_column(
        String(120), default="qwen2.5:1.5b", server_default=text("'qwen2.5:1.5b'")
    )
    api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeout_seconds: Mapped[float] = mapped_column(
        Float, default=15.0, server_default=text("15")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )


class BackupConfig(Base):
    """Per-household UI-configurable S3/B2 remote backup settings (secret key encrypted at rest)."""

    __tablename__ = "backup_configs"
    __table_args__ = (
        CheckConstraint(
            "retention_count >= 1 AND retention_count <= 365",
            name="ck_backup_configs_retention_count",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), unique=True, index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    endpoint_url: Mapped[str] = mapped_column(String(500))
    region: Mapped[str] = mapped_column(
        String(64), default="us-east-1", server_default=text("'us-east-1'")
    )
    bucket: Mapped[str] = mapped_column(String(255))
    prefix: Mapped[str] = mapped_column(
        String(255),
        default="wealth-tracker/backups",
        server_default=text("'wealth-tracker/backups'"),
    )
    access_key_id: Mapped[str] = mapped_column(String(255))
    secret_access_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    schedule_time_ist: Mapped[str] = mapped_column(
        String(5), default="02:00", server_default=text("'02:00'")
    )
    retention_count: Mapped[int] = mapped_column(Integer, default=14, server_default=text("14"))
    include_media: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        server_default=text("CURRENT_TIMESTAMP"),
    )
