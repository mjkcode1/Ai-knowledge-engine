"""
Authentication middleware.

Resolves team from Bearer token or internal headers.
"""

import hashlib
from typing import Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import Team, TeamToken


def hash_token(token: str) -> str:
    """Hash a token for comparison with stored hash."""
    return hashlib.sha256(token.encode()).hexdigest()


async def get_current_team(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Team:
    """
    Resolve the current team from the request.

    Supports:
    - Bearer token auth (external API clients)
    - X-Team-ID header (internal service-to-service)
    """
    # Try internal header first (service-to-service)
    team_id = request.headers.get("X-Team-ID")
    if team_id:
        result = await db.execute(select(Team).where(Team.id == team_id))
        team = result.scalar_one_or_none()
        if team:
            return team

    # Try Bearer token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token_value = auth_header[7:]
        token_hash = hash_token(token_value)

        result = await db.execute(
            select(TeamToken).where(
                TeamToken.token_hash == token_hash,
                TeamToken.revoked_at.is_(None),
            )
        )
        token = result.scalar_one_or_none()

        if token and not token.is_expired():
            # Load the team
            team_result = await db.execute(select(Team).where(Team.id == token.team_id))
            team = team_result.scalar_one_or_none()
            if team:
                return team

    raise HTTPException(status_code=401, detail="Invalid or missing authentication")


class OptionalTeam:
    """Dependency that returns team or None (for public endpoints)."""

    async def __call__(
        self,
        request: Request,
        db: AsyncSession = Depends(get_db),
    ) -> Optional[Team]:
        try:
            return await get_current_team(request, db)
        except HTTPException:
            return None
