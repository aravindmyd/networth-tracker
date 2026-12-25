import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.pool import StaticPool

from wealthtracker.db import Base, get_engine, init_db, session_factory
from wealthtracker.main import app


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
