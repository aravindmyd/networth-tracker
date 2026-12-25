"""Database engine, session factory, and declarative base."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from wealthtracker.config import Settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_db(url: str | None = None, **kwargs) -> None:
    """Initialise the global async engine/session factory (idempotent).

    Tests may call this with ``sqlite+aiosqlite://`` before importing models/services.
    """
    global _engine, _session_factory
    target = url or Settings().database_url
    _engine = create_async_engine(target, echo=False, **kwargs)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)


def get_engine() -> AsyncEngine:
    if _engine is None:
        init_db()
    if _engine is None:  # pragma: no cover - defensive after init_db
        raise RuntimeError("Database engine was not initialised")
    return _engine


def session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        init_db()
    if _session_factory is None:  # pragma: no cover - defensive after init_db
        raise RuntimeError("Database session factory was not initialised")
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async session."""
    async with session_factory()() as session:
        yield session
