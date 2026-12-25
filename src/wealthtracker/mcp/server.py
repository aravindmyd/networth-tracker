"""MCP server for agents (mcp SDK v2, MCPServer).

Mounted at ``/mcp`` as Streamable HTTP. OAuth 2.1 wiring (``auth_server_provider`` /
``token_verifier``) is added in the auth milestone; until then the server is reachable
without tokens and every tool is audited.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select

from wealthtracker.db import session_factory
from wealthtracker.models import ActivityEvent, Asset, Loan
from wealthtracker.schemas import (
    AssetCreate,
    CloseLoanRequest,
    LoanCreate,
    PaymentCreate,
    PrepaymentCreate,
    ValuationCreate,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import networth as networth_service

server = MCPServer(
    name="wealth-tracker",
    title="Wealth Tracker",
    description="Household net-worth ledger. Query and update assets, loans, and net worth.",
    version="0.1.0",
)


@asynccontextmanager
async def _session():
    async with session_factory()() as session:
        yield session


def _iso(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


# --- Read tools ---


@server.tool()
async def get_net_worth(household_id: int = 1) -> dict:
    """Return the net-worth summary: assets, liabilities, net worth, invested, EMI ratio, and allocation."""
    async with _session() as session:
        return await networth_service.compute_net_worth(session, household_id)


@server.tool()
async def list_assets(household_id: int = 1, status: str = "active") -> list[dict]:
    """List assets for a household, filtered by status (active/sold/archived/all)."""
    async with _session() as session:
        query = select(Asset).where(Asset.household_id == household_id)
        if status != "all":
            query = query.where(Asset.status == status)
        rows = (await session.execute(query.order_by(Asset.current_value_paise.desc()))).scalars().all()
        return [_asset_dict(a) for a in rows]


@server.tool()
async def get_asset(asset_id: int) -> dict:
    """Return one asset by id."""
    async with _session() as session:
        asset = await session.get(Asset, asset_id)
        return _asset_dict(asset) if asset else {"error": "asset not found"}


@server.tool()
async def list_loans(household_id: int = 1, status: str = "active") -> list[dict]:
    """List loans for a household, filtered by status (active/closed/all)."""
    async with _session() as session:
        query = select(Loan).where(Loan.household_id == household_id)
        if status != "all":
            query = query.where(Loan.status == status)
        rows = (await session.execute(query.order_by(Loan.remaining_total_paise.desc()))).scalars().all()
        return [_loan_dict(loan) for loan in rows]


@server.tool()
async def get_loan(loan_id: int) -> dict:
    """Return one loan by id, including collateral reference."""
    async with _session() as session:
        loan = await session.get(Loan, loan_id)
        return _loan_dict(loan) if loan else {"error": "loan not found"}


@server.tool()
async def list_transactions(household_id: int = 1, limit: int = 20) -> list[dict]:
    """Return recent activity events (older transactions), newest first."""
    async with _session() as session:
        rows = (
            (
                await session.execute(
                    select(ActivityEvent)
                    .where(ActivityEvent.household_id == household_id)
                    .order_by(ActivityEvent.occurred_at.desc())
                    .limit(max(limit, 1))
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
    household_id: int,
    name: str,
    category: str,
    invested_paise: int = 0,
    current_value_paise: int = 0,
    notes: str | None = None,
) -> dict:
    """Add an asset.

    category: business, real_estate, nps, epf, gold, silver, stocks, mutual_funds, bank, cash, other.
    """
    payload = AssetCreate(
        household_id=household_id,
        name=name,
        category=category,
        invested_paise=invested_paise,
        current_value_paise=current_value_paise,
        notes=notes,
    )
    async with _session() as session:
        asset = await assets_service.create_asset(session, payload)
        return {"id": asset.id, "name": asset.name}


@server.tool()
async def record_valuation(asset_id: int, value_paise: int, note: str | None = None) -> dict:
    """Record a manual valuation for an asset."""
    payload = ValuationCreate(value_paise=value_paise, note=note)
    async with _session() as session:
        valuation = await assets_service.record_valuation(session, asset_id, payload)
        return {"id": valuation.id, "value_paise": valuation.value_paise}


@server.tool()
async def dispose_asset(asset_id: int, proceeds_paise: int, expenses_paise: int = 0) -> dict:
    """Sell an asset (full disposal) and record realised gain/loss."""
    from wealthtracker.schemas import DisposalCreate

    payload = DisposalCreate(proceeds_paise=proceeds_paise, expenses_paise=expenses_paise)
    async with _session() as session:
        disposal = await assets_service.dispose_asset(session, asset_id, payload)
        return {"id": disposal.id, "cost_basis_paise": disposal.cost_basis_paise}


@server.tool()
async def create_loan(
    household_id: int,
    name: str,
    principal_paise: int,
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
    payload = LoanCreate(
        household_id=household_id,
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
        loan = await loans_service.create_loan(session, payload)
        return {"id": loan.id, "emi_paise": loan.emi_paise, "remaining_total_paise": loan.remaining_total_paise}


@server.tool()
async def record_loan_payment(
    loan_id: int, amount_paise: int, principal_paise: int | None = None, interest_paise: int | None = None
) -> dict:
    """Record an instalment payment on a loan (split auto-filled if omitted)."""
    payload = PaymentCreate(
        amount_paise=amount_paise, principal_paise=principal_paise, interest_paise=interest_paise
    )
    async with _session() as session:
        payment = await loans_service.record_payment(session, loan_id, payload)
        return {"id": payment.id, "amount_paise": payment.amount_paise}


@server.tool()
async def record_prepayment(loan_id: int, amount_paise: int, mode: str = "reduce_tenure") -> dict:
    """Record an extra principal payment; recast the schedule."""
    payload = PrepaymentCreate(amount_paise=amount_paise, mode=mode)
    async with _session() as session:
        payment = await loans_service.record_prepayment(session, loan_id, payload)
        return {"id": payment.id, "amount_paise": payment.amount_paise}


@server.tool()
async def close_loan(loan_id: int, final_payment_paise: int = 0, closure_type: str = "normal") -> dict:
    """Close a loan and archive it."""
    payload = CloseLoanRequest(final_payment_paise=final_payment_paise, closure_type=closure_type)
    async with _session() as session:
        loan = await loans_service.close_loan(session, loan_id, payload)
        return {"id": loan.id, "status": loan.status}


# --- Resources ---


@server.resource("wealth://household/summary")
async def household_summary() -> str:
    """Current net-worth snapshot as JSON."""
    async with _session() as session:
        data = await networth_service.compute_net_worth(session, 1)
        return json.dumps(data, default=str)


@server.resource("wealth://assets/{asset_id}")
async def asset_resource(asset_id: int) -> str:
    """Asset detail as JSON."""
    async with _session() as session:
        asset = await session.get(Asset, int(asset_id))
        return json.dumps(_asset_dict(asset) if asset else {"error": "not found"}, default=str)


@server.resource("wealth://loans/{loan_id}")
async def loan_resource(loan_id: int) -> str:
    """Loan detail as JSON."""
    async with _session() as session:
        loan = await session.get(Loan, int(loan_id))
        return json.dumps(_loan_dict(loan) if loan else {"error": "not found"}, default=str)


# --- Serializers ---


def _asset_dict(asset: Asset) -> dict:
    return {
        "id": asset.id,
        "category": asset.category,
        "name": asset.name,
        "owner_allocations": asset.owner_allocations,
        "invested_paise": asset.invested_paise,
        "current_value_paise": asset.current_value_paise,
        "status": asset.status,
        "valuation_on": asset.valuation_on.isoformat() if asset.valuation_on else None,
        "notes": asset.notes,
    }


def _loan_dict(loan: Loan) -> dict:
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
        "opening_paid_instalments": loan.opening_paid_instalments,
        "outstanding_principal_paise": loan.outstanding_principal_paise,
        "remaining_total_paise": loan.remaining_total_paise,
        "status": loan.status,
        "closed_on": loan.closed_on,
        "closure_type": loan.closure_type,
        "collateral": loan.collateral,
    }
