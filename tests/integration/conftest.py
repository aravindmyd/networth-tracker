import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.pool import StaticPool

from wealthtracker.api.routes import oauth as oauth_routes
from wealthtracker.auth.rate_limit import (
    api_rate_limiter,
    api_token_rate_limiter,
    full_restore_rate_limiter,
    invite_accept_limiter,
    invite_create_limiter,
    login_rate_limiter,
    password_reset_confirm_limiter,
    password_reset_request_limiter,
)
from wealthtracker.db import Base, get_engine, init_db, session_factory
from wealthtracker.main import app


def _clear_auth_limiters() -> None:
    oauth_routes.oauth_register_limiter.clear_all()
    oauth_routes.oauth_token_limiter.clear_all()
    oauth_routes.oauth_consent_limiter.clear_all()
    login_rate_limiter.clear_all()
    password_reset_request_limiter.clear_all()
    password_reset_confirm_limiter.clear_all()
    invite_create_limiter.clear_all()
    invite_accept_limiter.clear_all()
    full_restore_rate_limiter.clear_all()
    api_rate_limiter.clear_all()
    api_token_rate_limiter.clear_all()


@pytest.fixture(autouse=True)
def _reset_auth_limiters():
    _clear_auth_limiters()
    yield
    _clear_auth_limiters()


@pytest.fixture()
async def db():
    init_db(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture()
async def session(db):
    async with session_factory()() as s:
        yield s


@pytest.fixture()
async def client(db):
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
