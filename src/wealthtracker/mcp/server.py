"""MCP server for agents (mcp SDK v2, MCPServer).

Mounted at ``/mcp`` as Streamable HTTP behind ``mcp_auth_app``. OAuth 2.1 access
tokens are bound to a household and scoped to ``wealth:read`` / ``wealth:write``;
the interim static token remains a legacy full-access fallback. Tools list and
per-call authorization honor scopes, and OAuth tool calls cannot override the
token household with a ``household_id`` argument.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker import __version__
from wealthtracker.db import session_factory
from wealthtracker.domain.units_nav import format_decimal_plain
from wealthtracker.mcp.auth import (
    FILTER_TOOLS_MIDDLEWARE,
    MCPAuthContext,
    can_access_household,
    require_read_scope,
    require_tool_scope,
    resolve_household_id,
)
from wealthtracker.mcp.tools_admin_income import register_admin_income_tools
from wealthtracker.mcp.tools_cards_goals import register_cards_goals_tools
from wealthtracker.mcp.tools_cashflow import register_cashflow_tools
from wealthtracker.mcp.tools_ledger import register_ledger_tools
from wealthtracker.models import ActivityEvent, Asset, InsurancePolicy, Loan, MonthlySnapshot
from wealthtracker.schemas import (
    AssetCreate,
    CloseLoanRequest,
    DisposalCreate,
    LoanCreate,
    PaymentCreate,
    PolicyCreate,
    PremiumCreate,
    PrepaymentCreate,
    UnitsNavUpdate,
    ValuationCreate,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import history as history_service
from wealthtracker.services import income as income_service
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import networth as networth_service
from wealthtracker.services import upcoming as upcoming_service
from wealthtracker.services.errors import DomainError, NotFoundError

server = MCPServer(
    name="wealth-tracker",
    title="Wealth Tracker",
    description="Household net-worth ledger. Query and update assets, loans, and net worth.",
    version=__version__,
    middleware=[FILTER_TOOLS_MIDDLEWARE],
)


@asynccontextmanager
async def _session():
    async with session_factory()() as session:
        yield session


register_cashflow_tools(server, _session)


def _iso(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


async def _visible_asset(
    session: AsyncSession, auth: MCPAuthContext, asset_id: int
) -> Asset | None:
    asset = await session.get(Asset, asset_id)
    if asset is None or not can_access_household(auth, asset.household_id):
        return None
    return asset


async def _visible_loan(
    session: AsyncSession, auth: MCPAuthContext, loan_id: int
) -> Loan | None:
    loan = await session.get(Loan, loan_id)
    if loan is None or not can_access_household(auth, loan.household_id):
        return None
    return loan


MAX_TRANSACTIONS_LIMIT = 200

# --- Read tools ---


@server.tool()
async def get_net_worth(ctx: Context, household_id: int | None = None) -> dict:
    """Return the net-worth summary: assets, liabilities, net worth, invested, EMI ratio, and allocation."""
    auth = require_tool_scope(ctx, "get_net_worth")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        return await networth_service.compute_net_worth(session, resolved_household)


@server.tool()
async def get_net_worth_history(ctx: Context, household_id: int | None = None) -> list[dict]:
    """Return monthly net-worth snapshots ordered chronologically."""
    auth = require_tool_scope(ctx, "get_net_worth_history")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        rows = await history_service.list_snapshots(session, resolved_household)
        return [_snapshot_dict(row) for row in rows]


@server.tool()
async def get_upcoming_obligations(
    ctx: Context, household_id: int | None = None, days: int = 30
) -> list[dict]:
    """Return upcoming or overdue EMIs, insurance premiums, and loan maturities."""
    auth = require_tool_scope(ctx, "get_upcoming_obligations")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        try:
            items = await upcoming_service.list_upcoming(
                session, resolved_household, days=days
            )
        except DomainError as exc:
            raise ToolError(str(exc)) from exc
        return [item.model_dump(mode="json") for item in items]


@server.tool()
async def list_insurance_policies(
    ctx: Context, household_id: int | None = None, status: str = "active"
) -> list[dict]:
    """List insurance policies for a household, filtered by status (active/lapsed/closed/all)."""
    auth = require_tool_scope(ctx, "list_insurance_policies")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        rows = await insurance_service.list_policies(
            session, resolved_household, status=status
        )
        return [_policy_dict(policy) for policy in rows]


@server.tool()
async def list_assets(
    ctx: Context, household_id: int | None = None, status: str = "active"
) -> list[dict]:
    """List assets for a household, filtered by status (active/sold/archived/all)."""
    auth = require_tool_scope(ctx, "list_assets")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        query = select(Asset).where(Asset.household_id == resolved_household)
        if status != "all":
            query = query.where(Asset.status == status)
        rows = (
            (await session.execute(query.order_by(Asset.current_value_paise.desc())))
            .scalars()
            .all()
        )
        return _present_assets(rows)


@server.tool()
async def get_asset(ctx: Context, asset_id: int) -> dict:
    """Return one asset by id."""
    auth = require_tool_scope(ctx, "get_asset")
    async with _session() as session:
        asset = await _visible_asset(session, auth, asset_id)
        return _asset_dict(asset) if asset else {"error": "asset not found"}


@server.tool()
async def list_loans(
    ctx: Context, household_id: int | None = None, status: str = "active"
) -> list[dict]:
    """List loans for a household, filtered by status (active/closed/all)."""
    auth = require_tool_scope(ctx, "list_loans")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        query = select(Loan).where(Loan.household_id == resolved_household)
        if status != "all":
            query = query.where(Loan.status == status)
        rows = list(
            (await session.execute(query.order_by(Loan.remaining_total_paise.desc())))
            .scalars()
            .all()
        )
        due_map = await loans_service.next_due_dates(session, rows)
        return [_loan_dict(loan, due_map.get(loan.id)) for loan in rows]


@server.tool()
async def get_loan(ctx: Context, loan_id: int) -> dict:
    """Return one loan by id, including collateral reference."""
    auth = require_tool_scope(ctx, "get_loan")
    async with _session() as session:
        loan = await _visible_loan(session, auth, loan_id)
        if not loan:
            return {"error": "loan not found"}
        due_map = await loans_service.next_due_dates(session, [loan])
        return _loan_dict(loan, due_map.get(loan.id))


@server.tool()
async def list_transactions(
    ctx: Context, household_id: int | None = None, limit: int = 20
) -> list[dict]:
    """Return recent activity events (older transactions), newest first (max 200)."""
    auth = require_tool_scope(ctx, "list_transactions")
    resolved_household = resolve_household_id(auth, household_id)
    bounded_limit = min(max(limit, 1), MAX_TRANSACTIONS_LIMIT)
    async with _session() as session:
        rows = (
            (
                await session.execute(
                    select(ActivityEvent)
                    .where(ActivityEvent.household_id == resolved_household)
                    .order_by(ActivityEvent.occurred_at.desc())
                    .limit(bounded_limit)
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "occurred_at": e.occurred_at.isoformat(),
                "actor": e.actor,
                "source": e.source,
                "action": e.action,
                "summary": e.summary,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
            }
            for e in rows
        ]


# --- Write tools (wealth:write) ---


@server.tool()
async def create_asset(
    ctx: Context,
    name: str,
    category: str,
    household_id: int | None = None,
    invested_paise: int = 0,
    current_value_paise: int = 0,
    units: str | None = None,
    nav_paise: str | None = None,
    acquired_on: date | None = None,
    notes: str | None = None,
    details: dict | None = None,
) -> dict:
    """Add an asset.

    category: business, real_estate, nps, epf, fd, rd, gold, silver, jewellery, stocks, mutual_funds, bank, cash, other.
    Jewellery requires details with metal_type (gold/silver/platinum), quality, weight_gms;
    invested_paise is the optional buy price and acquired_on the optional purchase date.
    Its current value is computed from live metal rates.
    FD/RD accepts deposit terms in details (principal_paise or monthly_installment_paise,
    annual_rate_pct, start_on, tenure_months/maturity_on, optional compounding_frequency and
    payout_frequency); current value, invested_paise and maturity value are server-computed.
    Stocks and mutual funds may pass units and nav_paise (paise per unit, both or neither);
    current value is calculated as round_half_up(units × nav_paise).
    For OAuth tokens household_id is optional and bound to the token household.
    """
    auth = require_tool_scope(ctx, "create_asset")
    resolved_household = resolve_household_id(auth, household_id)
    payload = AssetCreate(
        household_id=resolved_household,
        name=name,
        category=category,
        invested_paise=invested_paise,
        current_value_paise=current_value_paise,
        units=units,
        nav_paise=nav_paise,
        acquired_on=acquired_on,
        notes=notes,
        details=details or {},
    )
    async with _session() as session:
        asset = await assets_service.create_asset(
            session, payload, actor=auth.actor, source="agent"
        )
        return {"id": asset.id, "name": asset.name}


@server.tool()
async def record_valuation(
    ctx: Context, asset_id: int, value_paise: int, note: str | None = None
) -> dict:
    """Record a manual valuation for an asset."""
    auth = require_tool_scope(ctx, "record_valuation")
    payload = ValuationCreate(value_paise=value_paise, note=note)
    async with _session() as session:
        asset = await _visible_asset(session, auth, asset_id)
        if asset is None:
            raise ToolError("asset not found")
        valuation = await assets_service.record_valuation(
            session,
            asset_id,
            payload,
            household_id=asset.household_id,
            actor=auth.actor,
            source="agent",
        )
        return {"id": valuation.id, "value_paise": valuation.value_paise}


@server.tool()
async def record_units_nav(
    ctx: Context,
    asset_id: int,
    units: str,
    nav_paise: str,
    on: date | None = None,
    note: str | None = None,
) -> dict:
    """Record a stocks/mutual-fund valuation from units × NAV (nav_paise is paise per unit)."""
    auth = require_tool_scope(ctx, "record_units_nav")
    payload = UnitsNavUpdate(units=units, nav_paise=nav_paise, on=on, note=note)
    async with _session() as session:
        asset = await _visible_asset(session, auth, asset_id)
        if asset is None:
            raise ToolError("asset not found")
        try:
            updated = await investments_service.record_units_nav_update(
                session,
                asset_id,
                asset.household_id,
                payload,
                actor=auth.actor,
                source="agent",
            )
        except DomainError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "id": updated.id,
            "units": format_decimal_plain(updated.units),
            "nav_paise": format_decimal_plain(updated.nav_paise),
            "current_value_paise": int(updated.current_value_paise),
            "valuation_on": updated.valuation_on.isoformat() if updated.valuation_on else None,
        }


@server.tool()
async def dispose_asset(
    ctx: Context, asset_id: int, proceeds_paise: int, expenses_paise: int = 0
) -> dict:
    """Sell an asset (full disposal) and record realised gain/loss."""
    auth = require_tool_scope(ctx, "dispose_asset")
    payload = DisposalCreate(proceeds_paise=proceeds_paise, expenses_paise=expenses_paise)
    async with _session() as session:
        asset = await _visible_asset(session, auth, asset_id)
        if asset is None:
            raise ToolError("asset not found")
        disposal = await assets_service.dispose_asset(
            session,
            asset_id,
            payload,
            household_id=asset.household_id,
            actor=auth.actor,
            source="agent",
        )
        return {"id": disposal.id, "cost_basis_paise": disposal.cost_basis_paise}


@server.tool()
async def create_loan(
    ctx: Context,
    name: str,
    principal_paise: int,
    household_id: int | None = None,
    annual_rate_pct: str = "0",
    tenure_months: int = 0,
    type: str = "personal",
    lender: str | None = None,
    emi_paise: int | None = None,
    opening_paid_instalments: int | None = None,
    start_on: str | None = None,
    maturity_on: str | None = None,
) -> dict:
    """Add a loan and generate its amortization schedule.

    For loans already running, pass opening_paid_instalments (or first_due_on via the API)
    so paid instalments are skipped. Gold loans are bullet loans (no EMI schedule): pass
    start_on (pledging date) and optionally maturity_on (defaults to start_on + 11 months),
    plus annual_rate_pct.
    """
    auth = require_tool_scope(ctx, "create_loan")
    resolved_household = resolve_household_id(auth, household_id)
    payload = LoanCreate(
        household_id=resolved_household,
        name=name,
        type=type,
        lender=lender,
        principal_paise=principal_paise,
        annual_rate_pct=annual_rate_pct,
        tenure_months=tenure_months,
        emi_paise=emi_paise,
        opening_paid_instalments=opening_paid_instalments,
        start_on=start_on,
        maturity_on=maturity_on,
    )
    async with _session() as session:
        loan = await loans_service.create_loan(
            session, payload, actor=auth.actor, source="agent"
        )
        return {
            "id": loan.id,
            "emi_paise": loan.emi_paise,
            "remaining_total_paise": loan.remaining_total_paise,
        }


@server.tool()
async def record_loan_payment(
    ctx: Context,
    loan_id: int,
    amount_paise: int,
    principal_paise: int | None = None,
    interest_paise: int | None = None,
) -> dict:
    """Record an instalment payment on a loan (split auto-filled if omitted)."""
    auth = require_tool_scope(ctx, "record_loan_payment")
    payload = PaymentCreate(
        amount_paise=amount_paise,
        principal_paise=principal_paise,
        interest_paise=interest_paise,
    )
    async with _session() as session:
        loan = await _visible_loan(session, auth, loan_id)
        if loan is None:
            raise ToolError("loan not found")
        payment = await loans_service.record_payment(
            session,
            loan_id,
            payload,
            household_id=loan.household_id,
            actor=auth.actor,
            source="agent",
        )
        return {"id": payment.id, "amount_paise": payment.amount_paise}


@server.tool()
async def record_prepayment(
    ctx: Context, loan_id: int, amount_paise: int, mode: str = "reduce_tenure"
) -> dict:
    """Record an extra principal payment; recast the schedule."""
    auth = require_tool_scope(ctx, "record_prepayment")
    payload = PrepaymentCreate(amount_paise=amount_paise, mode=mode)
    async with _session() as session:
        loan = await _visible_loan(session, auth, loan_id)
        if loan is None:
            raise ToolError("loan not found")
        payment = await loans_service.record_prepayment(
            session,
            loan_id,
            payload,
            household_id=loan.household_id,
            actor=auth.actor,
            source="agent",
        )
        return {"id": payment.id, "amount_paise": payment.amount_paise}


@server.tool()
async def close_loan(
    ctx: Context,
    loan_id: int,
    final_payment_paise: int = 0,
    closure_type: str = "normal",
) -> dict:
    """Close a loan and archive it."""
    auth = require_tool_scope(ctx, "close_loan")
    payload = CloseLoanRequest(
        final_payment_paise=final_payment_paise, closure_type=closure_type
    )
    async with _session() as session:
        loan = await _visible_loan(session, auth, loan_id)
        if loan is None:
            raise ToolError("loan not found")
        loan = await loans_service.close_loan(
            session,
            loan_id,
            payload,
            household_id=loan.household_id,
            actor=auth.actor,
            source="agent",
        )
        return {"id": loan.id, "status": loan.status}


@server.tool()
async def create_insurance_policy(
    ctx: Context,
    name: str,
    category: str = "life",
    household_id: int | None = None,
    owner: str | None = None,
    insurer: str | None = None,
    policy_no: str | None = None,
    covered: str | None = None,
    sum_insured_paise: int | None = None,
    premium_paise: int = 0,
    frequency: str = "annual",
    next_due_on: date | None = None,
) -> dict:
    """Create an insurance policy for a household."""
    auth = require_tool_scope(ctx, "create_insurance_policy")
    resolved_household = resolve_household_id(auth, household_id)
    payload = PolicyCreate(
        household_id=resolved_household,
        category=category,
        name=name,
        owner=owner,
        insurer=insurer,
        policy_no=policy_no,
        covered=covered,
        sum_insured_paise=sum_insured_paise,
        premium_paise=premium_paise,
        frequency=frequency,
        next_due_on=next_due_on,
    )
    async with _session() as session:
        try:
            policy = await insurance_service.create_policy(session, payload)
        except DomainError as exc:
            raise ToolError(str(exc)) from exc
        return _policy_dict(policy)


@server.tool()
async def record_premium_payment(
    ctx: Context,
    policy_id: int,
    amount_paise: int,
    on: date | None = None,
    period_covered: str | None = None,
    note: str | None = None,
) -> dict:
    """Record a premium payment for an active insurance policy."""
    auth = require_tool_scope(ctx, "record_premium_payment")
    payload = PremiumCreate(
        amount_paise=amount_paise,
        on=on,
        period_covered=period_covered,
        note=note,
    )
    async with _session() as session:
        policy = await session.get(InsurancePolicy, policy_id)
        if policy is None or not can_access_household(auth, policy.household_id):
            raise ToolError("policy not found")
        try:
            payment = await insurance_service.record_premium(
                session, policy_id, policy.household_id, payload
            )
        except (DomainError, NotFoundError) as exc:
            raise ToolError(str(exc)) from exc
        return {
            "id": payment.id,
            "policy_id": payment.policy_id,
            "amount_paise": payment.amount_paise,
            "on": payment.on.isoformat(),
        }


@server.tool()
async def update_monthly_income(
    ctx: Context,
    month: str,
    take_home_paise: int,
    household_id: int | None = None,
    owner: str | None = None,
) -> dict:
    """Upsert take-home income for a month (YYYY-MM) and optional family member."""
    auth = require_tool_scope(ctx, "update_monthly_income")
    resolved_household = resolve_household_id(auth, household_id)
    async with _session() as session:
        try:
            record = await income_service.upsert_income(
                session,
                resolved_household,
                month=month,
                take_home_paise=take_home_paise,
                owner=owner,
            )
        except DomainError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "id": record.id,
            "month": record.month,
            "owner": record.owner,
            "take_home_paise": record.take_home_paise,
        }


# --- Resources ---


@server.resource("wealth://networth/history")
async def networth_history_resource() -> str:
    """Monthly net-worth history snapshots as JSON."""
    auth = require_read_scope()
    resolved_household = resolve_household_id(auth, None)
    async with _session() as session:
        rows = await history_service.list_snapshots(session, resolved_household)
        return json.dumps([_snapshot_dict(row) for row in rows], default=str)


@server.resource("wealth://insurance/{policy_id}")
async def insurance_resource(policy_id: int, ctx: Context) -> str:
    """Insurance policy detail as JSON."""
    auth = require_read_scope(ctx)
    async with _session() as session:
        policy = await session.get(InsurancePolicy, int(policy_id))
        if policy is None or not can_access_household(auth, policy.household_id):
            return json.dumps({"error": "not found"})
        return json.dumps(_policy_dict(policy), default=str)


@server.resource("wealth://activity/recent")
async def activity_recent_resource() -> str:
    """Recent household activity events as JSON."""
    auth = require_read_scope()
    resolved_household = resolve_household_id(auth, None)
    async with _session() as session:
        rows = await history_service.list_activity(session, resolved_household, limit=50)
        return json.dumps(
            [
                {
                    "id": e.id,
                    "occurred_at": e.occurred_at.isoformat(),
                    "actor": e.actor,
                    "source": e.source,
                    "action": e.action,
                    "summary": e.summary,
                    "entity_type": e.entity_type,
                    "entity_id": e.entity_id,
                }
                for e in rows
            ],
            default=str,
        )


# --- Prompts ---


@server.prompt()
def monthly_net_worth_review(month: str | None = None) -> str:
    """Guide an agent through a monthly net-worth and allocation review."""
    period = f" for {month}" if month else ""
    return (
        f"Review the household net-worth position{period}. "
        "Call get_net_worth, get_net_worth_history, and list_assets, then summarize: "
        "(1) net worth change vs the prior snapshot, (2) asset allocation drift, "
        "(3) stale valuations needing updates, and (4) key action items."
    )


@server.prompt()
def loan_payment_plan(extra_monthly_paise: int = 0) -> str:
    """Guide an agent through comparing loan repayment and prepayment priorities."""
    extra = f" with an extra budget of {extra_monthly_paise} paise/month" if extra_monthly_paise > 0 else ""
    return (
        f"Analyze all active loans{extra}. "
        "Call list_loans and get_net_worth, rank loans by interest rate and remaining tenure, "
        "and recommend whether to prepay (reduce tenure vs reduce EMI) while keeping EMI ratio healthy."
    )


@server.prompt()
def insurance_renewal_review(days: int = 60) -> str:
    """Guide an agent through checking upcoming insurance renewals and coverage gaps."""
    return (
        f"Review active insurance policies and obligations due in the next {days} days. "
        "Call list_insurance_policies and get_upcoming_obligations, highlight overdue or soon-due "
        "premiums, and flag missing policy numbers or coverage amounts."
    )


@server.resource("wealth://household/summary")
async def household_summary() -> str:
    """Current net-worth snapshot as JSON."""
    auth = require_read_scope()
    resolved_household = resolve_household_id(auth, None)
    async with _session() as session:
        data = await networth_service.compute_net_worth(session, resolved_household)
        return json.dumps(data, default=str)


@server.resource("wealth://assets/{asset_id}")
async def asset_resource(asset_id: int, ctx: Context) -> str:
    """Asset detail as JSON."""
    auth = require_read_scope(ctx)
    async with _session() as session:
        asset = await _visible_asset(session, auth, int(asset_id))
        return json.dumps(_asset_dict(asset) if asset else {"error": "not found"}, default=str)


@server.resource("wealth://loans/{loan_id}")
async def loan_resource(loan_id: int, ctx: Context) -> str:
    """Loan detail as JSON."""
    auth = require_read_scope(ctx)
    async with _session() as session:
        loan = await _visible_loan(session, auth, int(loan_id))
        if not loan:
            return json.dumps({"error": "not found"}, default=str)
        due_map = await loans_service.next_due_dates(session, [loan])
        return json.dumps(_loan_dict(loan, due_map.get(loan.id)), default=str)


# --- Serializers ---


def _present_assets(rows: list[Asset]) -> list[dict]:
    """Serialize assets and sort by effective current value (FD/RD accrue on read)."""
    payloads = [_asset_dict(asset) for asset in rows]
    payloads.sort(key=lambda row: (-int(row["current_value_paise"]), int(row["id"])))
    return payloads


def _asset_dict(asset: Asset) -> dict:
    presented = assets_service.present_asset(asset)
    return {
        "id": asset.id,
        "category": asset.category,
        "name": asset.name,
        "owner_allocations": asset.owner_allocations,
        "acquired_on": asset.acquired_on.isoformat() if asset.acquired_on else None,
        "invested_paise": presented.invested_paise,
        "current_value_paise": presented.current_value_paise,
        "current_value_available": presented.current_value_available,
        "valuation_message": presented.valuation_message,
        "monthly_investment_paise": asset.monthly_investment_paise,
        "units": format_decimal_plain(asset.units),
        "nav_paise": format_decimal_plain(asset.nav_paise),
        "status": asset.status,
        "valuation_on": asset.valuation_on.isoformat() if asset.valuation_on else None,
        "valuation_age_days": presented.valuation_age_days,
        "valuation_stale": presented.valuation_stale,
        "notes": asset.notes,
        "details": asset.details or {},
        "deposit_summary": (
            presented.deposit_summary.model_dump(mode="json")
            if presented.deposit_summary is not None
            else None
        ),
    }


def _loan_dict(loan: Loan, next_due_on=None) -> dict:
    return {
        "id": loan.id,
        "type": loan.type,
        "name": loan.name,
        "lender": loan.lender,
        "owner": loan.owner,
        "principal_paise": loan.principal_paise,
        "annual_rate_pct": float(loan.annual_rate_pct),
        "tenure_months": loan.tenure_months,
        "emi_paise": loan.emi_paise,
        "first_due_on": loan.first_due_on,
        "start_on": loan.start_on,
        "maturity_on": loan.maturity_on,
        "next_due_on": next_due_on,
        "opening_paid_instalments": loan.opening_paid_instalments,
        "outstanding_principal_paise": loan.outstanding_principal_paise,
        "remaining_total_paise": loan.remaining_total_paise,
        "status": loan.status,
        "closed_on": loan.closed_on,
        "closure_type": loan.closure_type,
        "collateral": loan.collateral,
    }


def _snapshot_dict(snapshot: MonthlySnapshot) -> dict:
    return {
        "id": snapshot.id,
        "month": snapshot.month,
        "source": snapshot.source,
        "assets_paise": snapshot.assets_paise,
        "liabilities_paise": snapshot.liabilities_paise,
        "net_worth_paise": snapshot.net_worth_paise,
        "invested_paise": snapshot.invested_paise,
        "note": snapshot.note,
        "locked": snapshot.locked,
    }


def _policy_dict(policy: InsurancePolicy) -> dict:
    return {
        "id": policy.id,
        "category": policy.category,
        "name": policy.name,
        "owner": policy.owner,
        "insurer": policy.insurer,
        "policy_no": policy.policy_no,
        "covered": policy.covered,
        "sum_insured_paise": policy.sum_insured_paise,
        "premium_paise": policy.premium_paise,
        "frequency": policy.frequency,
        "next_due_on": policy.next_due_on.isoformat() if policy.next_due_on else None,
        "status": policy.status,
    }


register_cards_goals_tools(server, _session)
register_ledger_tools(server, _session)
register_admin_income_tools(server, _session)
