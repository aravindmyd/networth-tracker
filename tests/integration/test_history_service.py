from sqlalchemy import select

from wealthtracker.models import Household, MonthlySnapshot
from wealthtracker.services import history as history_service


async def test_auto_snapshots_upsert_every_household_and_skip_locked(session):
    session.add_all([Household(id=1, name="Household one"), Household(id=2, name="Household two")])
    await session.commit()

    written = await history_service.generate_auto_snapshots(session, month="2026-11")
    assert written == 2

    rows = list(
        (
            await session.execute(
                select(MonthlySnapshot).order_by(MonthlySnapshot.household_id)
            )
        )
        .scalars()
        .all()
    )
    assert [(row.household_id, row.month, row.source) for row in rows] == [
        (1, "2026-11", "auto"),
        (2, "2026-11", "auto"),
    ]

    # A locked month is never overwritten; other households still get the month-end snapshot.
    rows[0].locked = True
    await session.commit()
    written_again = await history_service.generate_auto_snapshots(session, month="2026-11")
    assert written_again == 1

    rows_after = list(
        (
            await session.execute(
                select(MonthlySnapshot).order_by(MonthlySnapshot.household_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows_after) == 2
    assert rows_after[0].locked is True
