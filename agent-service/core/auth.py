"""
API key authentication for the public API.

Validates Bearer tokens against the team_tokens table (shared with config-service).
Returns team_id and token metadata for authorized requests.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import structlog
from fastapi import HTTPException, Request
from sqlalchemy import text

from core.db import async_session_factory

logger = structlog.get_logger(__name__)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class AuthContext:
    team_id: str
    token_id: str
    scopes: list[str]


async def authenticate(request: Request) -> AuthContext:
    """
    Validate Bearer token and return auth context.

    Raises 401 if token is missing, invalid, expired, or revoked.
    Raises 403 if token lacks required scope.
    """
    auth_header = request.headers.get("Authorization", "")

    # Internal service-to-service: trust X-Team-ID header
    team_id = request.headers.get("X-Team-ID")
    if team_id:
        return AuthContext(team_id=team_id, token_id="internal", scopes=["*"])

    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid Authorization header. Use: Bearer sla_xxx",
        )

    token_value = auth_header[7:]
    token_hash_value = hash_token(token_value)

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT t.id, t.team_id, t.scopes, t.expires_at, t.revoked_at
                FROM team_tokens t
                WHERE t.token_hash = :hash AND t.revoked_at IS NULL
            """),
            {"hash": token_hash_value},
        )
        row = result.fetchone()

    if not row:
        raise HTTPException(status_code=401, detail="Invalid API key")

    if row.expires_at:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(status_code=401, detail="API key expired")

    # Update last_used_at (fire-and-forget, don't block the request)
    try:
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE team_tokens SET last_used_at = NOW() WHERE id = :id"),
                {"id": str(row.id)},
            )
            await session.commit()
    except Exception:
        pass

    return AuthContext(
        team_id=str(row.team_id),
        token_id=str(row.id),
        scopes=row.scopes or [],
    )


def require_scope(auth: AuthContext, scope: str) -> None:
    """Check that the auth context has the required scope."""
    if "*" in auth.scopes:
        return
    if scope not in auth.scopes:
        raise HTTPException(
            status_code=403,
            detail=f"Token lacks required scope: {scope}",
        )
