"""Insurance service: policies and premium payments."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.formatting import format_inr
from wealthtracker.domain.money import paise
from wealthtracker.domain.upcoming import next_premium_due_on
from wealthtracker.models import InsurancePolicy, PremiumPayment
from wealthtracker.schemas import PolicyCreate, PolicyUpdate, PremiumCreate
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import NotFoundError


async def create_policy(
    session: AsyncSession, payload: PolicyCreate, *, commit: bool = True, audit: bool = True
) -> InsurancePolicy:
    owner = await resolve_owner_name(session, payload.household_id, payload.owner)
    policy = InsurancePolicy(
        household_id=payload.household_id,
        category=payload.category,
        name=payload.name,
        owner=owner,
        insurer=payload.insurer,
        policy_no=payload.policy_no,
        covered=payload.covered,
        sum_insured_paise=payload.sum_insured_paise,
        premium_paise=payload.premium_paise,
        frequency=payload.frequency,
        due_rule=payload.due_rule,
        next_due_on=payload.next_due_on,
        status="active",
    )
    session.add(policy)
    await session.flush()
    if audit:
        await record_activity(
            session,
            household_id=payload.household_id,
            action="policy.created",
            summary=f"{policy.name} added",
            entity_type="insurance_policy",
            entity_id=policy.id,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return policy


async def list_policies(
    session: AsyncSession,
    household_id: int,
    status: str = "active",
    owner: str | None = None,
    owners: Sequence[str] | None = None,
) -> list[InsurancePolicy]:
    query = select(InsurancePolicy).where(InsurancePolicy.household_id == household_id)
    if status != "all":
        query = query.where(InsurancePolicy.status == status)
    if owners is not None:
        lowered = [name.strip().lower() for name in owners if name and name.strip()]
        if not lowered:
            return []
        query = query.where(func.lower(InsurancePolicy.owner).in_(lowered))
    elif owner and owner.strip():
        query = query.where(func.lower(InsurancePolicy.owner) == owner.strip().lower())
    query = query.order_by(InsurancePolicy.next_due_on)
    return list((await session.execute(query)).scalars().all())


async def get_policy(session: AsyncSession, policy_id: int, household_id: int) -> InsurancePolicy:
    policy = await session.get(InsurancePolicy, policy_id)
    if policy is None or policy.household_id != household_id:
        raise NotFoundError("policy not found")
    return policy


async def record_premium(
    session: AsyncSession, policy_id: int, household_id: int, payload: PremiumCreate
) -> PremiumPayment:
    policy = await get_policy(session, policy_id, household_id)
    payment = PremiumPayment(
        policy_id=policy.id,
        on=payload.on or date.today(),
        amount_paise=payload.amount_paise,
        period_covered=payload.period_covered,
        note=payload.note,
    )
    if policy.next_due_on is not None:
        policy.next_due_on = next_premium_due_on(policy.next_due_on, policy.frequency)
    session.add(payment)
    await record_activity(
        session,
        household_id=household_id,
        action="premium.paid",
        summary=f"Premium of {format_inr(paise(payload.amount_paise))} paid for {policy.name}",
        entity_type="insurance_policy",
        entity_id=policy.id,
    )
    await session.commit()
    return payment


async def update_policy(
    session: AsyncSession, policy_id: int, household_id: int, payload: PolicyUpdate
) -> InsurancePolicy:
    policy = await get_policy(session, policy_id, household_id)
    data = payload.model_dump(exclude_unset=True)
    if "owner" in data:
        policy.owner = await resolve_owner_name(session, household_id, data.pop("owner"))
    for key, value in data.items():
        if value is not None:
            setattr(policy, key, value)
    await record_activity(
        session,
        household_id=household_id,
        action="policy.updated",
        summary=f"{policy.name} updated",
        entity_type="insurance_policy",
        entity_id=policy.id,
    )
    await session.commit()
    return policy


async def list_premiums(
    session: AsyncSession, policy_id: int, household_id: int
) -> list[PremiumPayment]:
    await get_policy(session, policy_id, household_id)
    query = (
        select(PremiumPayment)
        .where(PremiumPayment.policy_id == policy_id)
        .order_by(PremiumPayment.on.desc(), PremiumPayment.id.desc())
    )
    return list((await session.execute(query)).scalars().all())


async def remove_policy(session: AsyncSession, policy_id: int, household_id: int) -> None:
    """Permanently remove a policy and its premium payment history."""
    policy = await get_policy(session, policy_id, household_id)
    await session.execute(delete(PremiumPayment).where(PremiumPayment.policy_id == policy.id))
    await record_activity(
        session,
        household_id=household_id,
        action="policy.removed",
        summary=f"{policy.name} removed",
        entity_type="insurance_policy",
        entity_id=policy.id,
    )
    await session.delete(policy)
    await session.commit()
