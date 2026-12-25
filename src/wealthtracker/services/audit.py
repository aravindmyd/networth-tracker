"""Audit trail helper."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import ActivityEvent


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
