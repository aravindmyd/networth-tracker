"""Audit trail helper."""

from __future__ import annotations

from contextvars import ContextVar, Token

from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import ActivityEvent

# Per-request audit attribution for non-web callers (for example REST bearer agent tokens).
# Explicit source/actor arguments always win; this only fills defaults left as web/None.
_activity_context: ContextVar[tuple[str, str | None] | None] = ContextVar(
    "activity_context", default=None
)


def set_activity_context(*, source: str, actor: str | None) -> Token[tuple[str, str | None] | None]:
    return _activity_context.set((source, actor))


def reset_activity_context(token: Token[tuple[str, str | None] | None]) -> None:
    _activity_context.reset(token)


def current_activity_actor() -> str | None:
    """Return the request-scoped audit actor (for example a REST agent token name), if any."""
    context = _activity_context.get()
    return context[1] if context is not None else None


async def record_activity(
    session: AsyncSession,
    *,
    household_id: int,
    action: str,
    summary: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    source: str = "web",
    before: dict | None = None,
    after: dict | None = None,
) -> ActivityEvent:
    context = _activity_context.get()
    if context is not None:
        context_source, context_actor = context
        if source == "web":
            source = context_source
        if actor is None:
            actor = context_actor
    event = ActivityEvent(
        household_id=household_id,
        action=action,
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        source=source,
        before_json=before,
        after_json=after,
    )
    session.add(event)
    return event
