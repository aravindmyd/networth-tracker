"""REST API routes (v1), composed from per-module routers."""

from fastapi import APIRouter

from wealthtracker.api.routes import (
    account,
    agent_tokens,
    asset_images,
    auth,
    core,
    documents,
    export_import,
    history,
    income,
    insurance,
    metal_rates,
    notifications,
    oauth,
    upcoming,
    views,
)

router = APIRouter()
router.include_router(auth.router)
router.include_router(agent_tokens.router)
router.include_router(oauth.router)
router.include_router(account.router)
router.include_router(core.router)
router.include_router(asset_images.router)
router.include_router(documents.router)
router.include_router(insurance.router)
router.include_router(income.router)
router.include_router(history.router)
router.include_router(metal_rates.router)
router.include_router(upcoming.router)
router.include_router(notifications.router)
router.include_router(views.router)
router.include_router(export_import.router)
