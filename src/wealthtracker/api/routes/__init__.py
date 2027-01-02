"""REST API routes (v1), composed from per-module routers."""

from fastapi import APIRouter

from wealthtracker.api.routes import (
    account,
    agent_tokens,
    asset_images,
    auth,
    cash_ledger,
    core,
    credit_cards,
    documents,
    expenses,
    export_import,
    goals,
    history,
    income,
    ingest,
    insurance,
    metal_rates,
    notifications,
    oauth,
    recurring_expenses,
    remote_backups,
    totp,
    upcoming,
    views,
)
from wealthtracker.errors import REST_ERROR_RESPONSES

router = APIRouter()
router.include_router(auth.router, responses=REST_ERROR_RESPONSES)
router.include_router(totp.router, responses=REST_ERROR_RESPONSES)
router.include_router(agent_tokens.router, responses=REST_ERROR_RESPONSES)
# OAuth router mixes protocol-specific OAuth flow endpoints with REST token-management
# routes; its REST management routes attach the envelope responses individually.
router.include_router(oauth.router)
router.include_router(account.router, responses=REST_ERROR_RESPONSES)
router.include_router(core.router, responses=REST_ERROR_RESPONSES)
router.include_router(cash_ledger.router, responses=REST_ERROR_RESPONSES)
router.include_router(credit_cards.router, responses=REST_ERROR_RESPONSES)
router.include_router(expenses.router, responses=REST_ERROR_RESPONSES)
router.include_router(recurring_expenses.router, responses=REST_ERROR_RESPONSES)
router.include_router(goals.router, responses=REST_ERROR_RESPONSES)
router.include_router(asset_images.router, responses=REST_ERROR_RESPONSES)
router.include_router(documents.router, responses=REST_ERROR_RESPONSES)
router.include_router(insurance.router, responses=REST_ERROR_RESPONSES)
router.include_router(income.router, responses=REST_ERROR_RESPONSES)
router.include_router(history.router, responses=REST_ERROR_RESPONSES)
router.include_router(metal_rates.router, responses=REST_ERROR_RESPONSES)
router.include_router(upcoming.router, responses=REST_ERROR_RESPONSES)
router.include_router(notifications.router, responses=REST_ERROR_RESPONSES)
router.include_router(views.router, responses=REST_ERROR_RESPONSES)
router.include_router(export_import.router, responses=REST_ERROR_RESPONSES)
router.include_router(remote_backups.router, responses=REST_ERROR_RESPONSES)
router.include_router(ingest.router, responses=REST_ERROR_RESPONSES)
