"""API token management."""

import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import Team, TeamToken
from src.middleware.auth import get_current_team, hash_token

router = APIRouter()


class TokenCreate(BaseModel):
    name: str
    scopes: list[str] = [
        "config:read", "config:write",
        "agent:invoke",
        "knowledge:read", "knowledge:write",
    ]


@router.get("/")
async def list_tokens(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """List active tokens for the team (hashes redacted)."""
    result = await db.execute(
        select(TeamToken).where(
            TeamToken.team_id == team.id,
            TeamToken.revoked_at.is_(None),
        )
    )
    tokens = result.scalars().all()
    return {
        "success": True,
        "result": [
            {
                "id": str(t.id),
                "name": t.name,
                "scopes": t.scopes,
                "created_at": t.created_at.isoformat(),
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
            }
            for t in tokens
        ],
    }


@router.post("/")
async def create_token(
    body: TokenCreate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Create a new API token. Returns the raw token only once."""
    raw_token = f"sla_{secrets.token_urlsafe(32)}"

    token = TeamToken(
        team_id=team.id,
        token_hash=hash_token(raw_token),
        name=body.name,
        scopes=body.scopes,
    )
    db.add(token)
    await db.flush()
    return {
        "success": True,
        "result": {"id": str(token.id), "token": raw_token, "name": token.name},
    }


@router.delete("/{token_id}")
async def revoke_token(
    token_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Revoke a token."""
    from datetime import datetime, timezone

    result = await db.execute(
        select(TeamToken).where(TeamToken.id == token_id, TeamToken.team_id == team.id)
    )
    token = result.scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=404, detail="Token not found")

    token.revoked_at = datetime.now(timezone.utc)
    await db.flush()
    return {"success": True, "result": {"revoked": True}}
