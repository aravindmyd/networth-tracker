"""REST agent-token management (cookie + CSRF, household-scoped).

Bearer agent tokens authenticate normal `/api/v1` domain endpoints; these management routes
themselves deliberately stay session-cookie only so a token cannot mint or revoke tokens.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_owner, get_session
from wealthtracker.config import Settings
from wealthtracker.models import User
from wealthtracker.schemas import (
    AgentTokenCreate,
    AgentTokenCreatedOut,
    AgentTokenOut,
)
from wealthtracker.services import agent_tokens as agent_tokens_service

router = APIRouter(prefix="/api/v1/agent-tokens", tags=["agent-tokens"])
settings = Settings()


@router.get("", response_model=list[AgentTokenOut])
async def list_agent_tokens(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> list[AgentTokenOut]:
    rows = await agent_tokens_service.list_agent_tokens(session, user.household_id)
    return [
        AgentTokenOut.model_validate(agent_tokens_service.present_agent_token(row))
        for row in rows
    ]


@router.post("", response_model=AgentTokenCreatedOut)
async def create_agent_token(
    payload: AgentTokenCreate,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> AgentTokenCreatedOut:
    token, plaintext = await agent_tokens_service.create_agent_token(
        session,
        user.household_id,
        payload,
        settings=settings,
        actor=user.email,
        created_by_user_id=user.id,
    )
    present = agent_tokens_service.present_agent_token(token)
    return AgentTokenCreatedOut(
        **present,
        token=plaintext,
        token_type="Bearer",
    )


@router.delete("/{token_id}")
async def revoke_agent_token(
    token_id: int,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await agent_tokens_service.revoke_agent_token(
        session,
        user.household_id,
        token_id,
        actor=user.email,
    )
    return {"status": "ok"}
