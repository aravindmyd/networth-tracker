"""MCP tools for deep ledger parity across assets, loans, insurance, ledgers, and metal rates."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.mcp.auth import require_tool_scope, resolve_household_id
from wealthtracker.models import InsurancePolicy, Loan, LoanScheduleItem
from wealthtracker.schemas import (
    AssetUpdate,
    BusinessSummaryOut,
    BusinessTransactionCreate,
    BusinessTransactionOut,
    CashLedgerSummaryOut,
    CashTransactionCreate,
    CashTransactionOut,
    InvestmentSummaryOut,
    InvestmentTransactionCreate,
    InvestmentTransactionOut,
    LoanUpdate,
    MetalRateOut,
    MetalRateOverride,
    PaymentOut,
    PolicyUpdate,
    ScheduleItemOut,
    ValuationOut,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import cash_ledger as cash_ledger_service
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import metal_rates as metal_rates_service
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError

SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _policy_dict(policy: InsurancePolicy) -> dict[str, Any]:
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


def register_ledger_tools(mcp: MCPServer, session_provider: SessionProvider) -> None:
    """Register deep ledger tools (8 read, 11 write) on ``mcp``."""

    # --- Assets depth ---

    @mcp.tool()
    async def list_asset_valuations(
        ctx: Context,
        asset_id: int,
        household_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """List valuation history entries for an asset (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "list_asset_valuations")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                rows = await assets_service.list_valuations(
                    session, asset_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return [
                ValuationOut.model_validate(row).model_dump(mode="json") for row in rows
            ]

    @mcp.tool()
    async def update_asset(
        ctx: Context,
        asset_id: int,
        household_id: int | None = None,
        category: str | None = None,
        name: str | None = None,
        owner_allocations: dict[str, int] | None = None,
        acquired_on: date | None = None,
        invested_paise: int | None = None,
        current_value_paise: int | None = None,
        monthly_investment_paise: int | None = None,
        units: str | None = None,
        nav_paise: str | None = None,
        quantity_total: str | None = None,
        quantity_unit: str | None = None,
        valuation_on: date | None = None,
        notes: str | None = None,
        details: dict[str, Any] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing asset (only provided non-null fields change).

        Monetary amounts are integer paise (100 paise = 1 INR). Use status='archived'
        to archive an asset without recording a sale disposal.
        """
        auth = require_tool_scope(ctx, "update_asset")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        for key, value in (
            ("category", category),
            ("name", name),
            ("owner_allocations", owner_allocations),
            ("acquired_on", acquired_on),
            ("invested_paise", invested_paise),
            ("current_value_paise", current_value_paise),
            ("monthly_investment_paise", monthly_investment_paise),
            ("units", units),
            ("nav_paise", nav_paise),
            ("quantity_total", quantity_total),
            ("quantity_unit", quantity_unit),
            ("valuation_on", valuation_on),
            ("notes", notes),
            ("details", details),
            ("status", status),
        ):
            if value is not None:
                updates[key] = value
        try:
            payload = AssetUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                asset = await assets_service.update_asset(
                    session,
                    asset_id,
                    resolved_household,
                    payload,
                    actor=auth.actor,
                    source="agent",
                )
            except (ConflictError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return assets_service.present_asset(asset).model_dump(mode="json")

    # --- Loans depth ---

    @mcp.tool()
    async def update_loan(
        ctx: Context,
        loan_id: int,
        household_id: int | None = None,
        name: str | None = None,
        lender: str | None = None,
        owner: str | None = None,
        type: str | None = None,
        collateral: dict[str, Any] | None = None,
        principal_paise: int | None = None,
        annual_rate_pct: str | None = None,
        tenure_months: int | None = None,
        emi_paise: int | None = None,
        first_due_on: date | None = None,
        start_on: date | None = None,
        maturity_on: date | None = None,
        opening_paid_instalments: int | None = None,
    ) -> dict[str, Any]:
        """Update an existing loan (only provided non-null fields change).

        Monetary amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "update_loan")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        for key, value in (
            ("name", name),
            ("lender", lender),
            ("owner", owner),
            ("type", type),
            ("collateral", collateral),
            ("principal_paise", principal_paise),
            ("annual_rate_pct", annual_rate_pct),
            ("tenure_months", tenure_months),
            ("emi_paise", emi_paise),
            ("first_due_on", first_due_on),
            ("start_on", start_on),
            ("maturity_on", maturity_on),
            ("opening_paid_instalments", opening_paid_instalments),
        ):
            if value is not None:
                updates[key] = value
        try:
            payload = LoanUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                loan = await loans_service.update_loan(
                    session, loan_id, resolved_household, payload
                )
                as_of = await loans_service.household_today(session, resolved_household)
                presented = await loans_service.present_loan(session, loan, as_of)
            except (ConflictError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return presented.model_dump(mode="json")

    @mcp.tool()
    async def get_loan_schedule(
        ctx: Context,
        loan_id: int,
        household_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return the amortization schedule for a loan (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "get_loan_schedule")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            loan = await session.get(Loan, loan_id)
            if loan is None or loan.household_id != resolved_household:
                raise ToolError("loan not found")
            rows = list(
                (
                    await session.execute(
                        select(LoanScheduleItem)
                        .where(LoanScheduleItem.loan_id == loan_id)
                        .order_by(LoanScheduleItem.number)
                    )
                )
                .scalars()
                .all()
            )
            return [
                ScheduleItemOut.model_validate(row, from_attributes=True).model_dump(
                    mode="json"
                )
                for row in rows
            ]

    @mcp.tool()
    async def list_loan_payments(
        ctx: Context,
        loan_id: int,
        household_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """List recorded payments and prepayments for a loan (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "list_loan_payments")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                rows = await loans_service.list_payments(
                    session, loan_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return [
                PaymentOut.model_validate(row).model_dump(mode="json") for row in rows
            ]

    # --- Insurance depth ---

    @mcp.tool()
    async def get_insurance_policy(
        ctx: Context,
        policy_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Return one insurance policy by id (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "get_insurance_policy")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                policy = await insurance_service.get_policy(
                    session, policy_id, resolved_household
                )
            except NotFoundError:
                return {"error": "policy not found"}
            return _policy_dict(policy)

    @mcp.tool()
    async def update_insurance_policy(
        ctx: Context,
        policy_id: int,
        household_id: int | None = None,
        category: str | None = None,
        name: str | None = None,
        owner: str | None = None,
        insurer: str | None = None,
        policy_no: str | None = None,
        covered: str | None = None,
        sum_insured_paise: int | None = None,
        premium_paise: int | None = None,
        frequency: str | None = None,
        next_due_on: date | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Update an insurance policy (only provided non-null fields change).

        Monetary amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "update_insurance_policy")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        for key, value in (
            ("category", category),
            ("name", name),
            ("owner", owner),
            ("insurer", insurer),
            ("policy_no", policy_no),
            ("covered", covered),
            ("sum_insured_paise", sum_insured_paise),
            ("premium_paise", premium_paise),
            ("frequency", frequency),
            ("next_due_on", next_due_on),
            ("status", status),
        ):
            if value is not None:
                updates[key] = value
        try:
            payload = PolicyUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                policy = await insurance_service.update_policy(
                    session, policy_id, resolved_household, payload
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return _policy_dict(policy)

    @mcp.tool()
    async def delete_insurance_policy(
        ctx: Context,
        policy_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Permanently delete an insurance policy and its premium history."""
        auth = require_tool_scope(ctx, "delete_insurance_policy")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await insurance_service.remove_policy(
                    session, policy_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": policy_id}

    # --- Cash Ledger (bank/cash accounts) ---

    @mcp.tool()
    async def list_cash_transactions(
        ctx: Context,
        asset_id: int,
        household_id: int | None = None,
        kind: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> dict[str, Any]:
        """List cash ledger entries and reconciled balance for a bank or cash asset.

        Optional filters: kind (opening/deposit/withdrawal/interest/adjustment),
        date_from, and date_to. All amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "list_cash_transactions")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                balance, entries = await cash_ledger_service.list_entries(
                    session,
                    asset_id,
                    resolved_household,
                    kind=kind,
                    date_from=date_from,
                    date_to=date_to,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return CashLedgerSummaryOut(
                balance_paise=balance,
                entries=[CashTransactionOut.model_validate(row) for row in entries],
            ).model_dump(mode="json")

    @mcp.tool()
    async def create_cash_transaction(
        ctx: Context,
        asset_id: int,
        kind: str,
        amount_paise: int,
        household_id: int | None = None,
        on: date | None = None,
        counterparty: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Add a cash ledger entry to a bank or cash asset and sync its balance.

        kind: opening, deposit, withdrawal, interest, or adjustment.
        amount_paise is integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "create_cash_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = CashTransactionCreate(
                kind=kind,  # type: ignore[arg-type]
                amount_paise=amount_paise,
                on=on,
                counterparty=counterparty,
                note=note,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                entry = await cash_ledger_service.add_entry(
                    session,
                    asset_id,
                    resolved_household,
                    payload,
                    actor=auth.actor,
                    source="agent",
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return CashTransactionOut.model_validate(entry).model_dump(mode="json")

    @mcp.tool()
    async def delete_cash_transaction(
        ctx: Context,
        asset_id: int,
        entry_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a cash ledger entry and return the updated reconciled balance in paise."""
        auth = require_tool_scope(ctx, "delete_cash_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                balance = await cash_ledger_service.delete_entry(
                    session,
                    asset_id,
                    entry_id,
                    resolved_household,
                    actor=auth.actor,
                    source="agent",
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": entry_id, "balance_paise": balance}

    # --- Business & Investment Transactions ---

    @mcp.tool()
    async def list_business_transactions(
        ctx: Context,
        asset_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Return business ledger summary and transactions for a business asset.

        All monetary amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "list_business_transactions")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                summary = await assets_service.get_business_summary(
                    session, asset_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return BusinessSummaryOut.model_validate(summary).model_dump(mode="json")

    @mcp.tool()
    async def create_business_transaction(
        ctx: Context,
        asset_id: int,
        kind: str,
        amount_paise: int,
        household_id: int | None = None,
        reinvested_paise: int = 0,
        on: date | None = None,
        note: str | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Add a transaction to a business asset ledger.

        kind: investment, profit, or capital_withdrawal.
        Monetary amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "create_business_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = BusinessTransactionCreate(
                kind=kind,  # type: ignore[arg-type]
                amount_paise=amount_paise,
                reinvested_paise=reinvested_paise,
                on=on,
                note=note,
                owner=owner,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                tx = await assets_service.add_business_transaction(
                    session, asset_id, resolved_household, payload
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return BusinessTransactionOut.model_validate(tx).model_dump(mode="json")

    @mcp.tool()
    async def delete_business_transaction(
        ctx: Context,
        asset_id: int,
        transaction_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a transaction from a business asset ledger."""
        auth = require_tool_scope(ctx, "delete_business_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await assets_service.remove_business_transaction(
                    session, asset_id, transaction_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": transaction_id}

    @mcp.tool()
    async def list_investment_transactions(
        ctx: Context,
        asset_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Return investment ledger summary and transactions for an investment asset.

        All monetary amounts are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "list_investment_transactions")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                summary = await investments_service.get_investment_summary(
                    session, asset_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return InvestmentSummaryOut.model_validate(summary).model_dump(mode="json")

    @mcp.tool()
    async def create_investment_transaction(
        ctx: Context,
        asset_id: int,
        kind: str,
        amount_paise: int,
        household_id: int | None = None,
        on: date | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Add a transaction to an investment asset ledger.

        kind: investment, redemption, or value_update.
        amount_paise is integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "create_investment_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = InvestmentTransactionCreate(
                kind=kind,  # type: ignore[arg-type]
                amount_paise=amount_paise,
                on=on,
                note=note,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                tx = await investments_service.add_investment_transaction(
                    session, asset_id, resolved_household, payload
                )
                summary = await investments_service.get_investment_summary(
                    session, asset_id, resolved_household
                )
                row = next(r for r in summary["transactions"] if r["id"] == tx.id)
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return InvestmentTransactionOut.model_validate(row).model_dump(mode="json")

    @mcp.tool()
    async def delete_investment_transaction(
        ctx: Context,
        asset_id: int,
        transaction_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a transaction from an investment asset ledger."""
        auth = require_tool_scope(ctx, "delete_investment_transaction")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await investments_service.remove_investment_transaction(
                    session, asset_id, transaction_id, resolved_household
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": transaction_id}

    # --- Metal Rates ---

    @mcp.tool()
    async def get_latest_metal_rates(
        ctx: Context,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Return the latest recorded gold/silver/platinum rates per gram (INR).

        Returns {"error": "no metal rates recorded yet"} when no rates have been saved.
        """
        auth = require_tool_scope(ctx, "get_latest_metal_rates")
        resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rate = await metal_rates_service.latest_rate(session)
            if rate is None:
                return {"error": "no metal rates recorded yet"}
            return MetalRateOut.model_validate(rate).model_dump(mode="json")

    @mcp.tool()
    async def record_metal_rates(
        ctx: Context,
        household_id: int | None = None,
        gold24k_per_gram: str | None = None,
        gold22k_per_gram: str | None = None,
        gold18k_per_gram: str | None = None,
        silver999_per_gram: str | None = None,
        platinum999_per_gram: str | None = None,
    ) -> dict[str, Any]:
        """Record a manual metal-rate override (INR per gram) and revalue metal assets."""
        auth = require_tool_scope(ctx, "record_metal_rates")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = MetalRateOverride(
                gold24k_per_gram=gold24k_per_gram,
                gold22k_per_gram=gold22k_per_gram,
                gold18k_per_gram=gold18k_per_gram,
                silver999_per_gram=silver999_per_gram,
                platinum999_per_gram=platinum999_per_gram,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                rate = await metal_rates_service.set_override(
                    session,
                    payload,
                    household_id=resolved_household,
                    actor=auth.actor,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return MetalRateOut.model_validate(rate).model_dump(mode="json")
