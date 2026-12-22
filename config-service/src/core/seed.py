"""
Seed default org and team for MVP.

Creates a single default org + team on startup if they don't exist.
All Slack installations attach to this team. We'll add real multi-tenant
when we have >1 customer.
"""

import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

DEFAULT_ORG_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DEFAULT_TEAM_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")


async def seed_defaults(session: AsyncSession) -> None:
    """Create default org and team if they don't exist."""

    existing = await session.execute(
        text("SELECT id FROM organizations WHERE id = :id"),
        {"id": DEFAULT_ORG_ID},
    )
    if existing.fetchone():
        logger.info("seed_skip", reason="default org already exists")
        return

    now = datetime.now(timezone.utc)

    await session.execute(
        text("""
            INSERT INTO organizations (id, name, slug, plan, config, created_at, updated_at)
            VALUES (:id, :name, :slug, :plan, :config, :now, :now)
            ON CONFLICT (id) DO NOTHING
        """),
        {
            "id": DEFAULT_ORG_ID,
            "name": "Default Organization",
            "slug": "default",
            "plan": "free",
            "config": "{}",
            "now": now,
        },
    )

    await session.execute(
        text("""
            INSERT INTO teams (id, org_id, name, slug, config, created_at, updated_at)
            VALUES (:id, :org_id, :name, :slug, :config, :now, :now)
            ON CONFLICT (id) DO NOTHING
        """),
        {
            "id": DEFAULT_TEAM_ID,
            "org_id": DEFAULT_ORG_ID,
            "name": "Default Team",
            "slug": "default",
            "config": "{}",
            "now": now,
        },
    )

    await session.commit()
    logger.info("seed_complete", org_id=str(DEFAULT_ORG_ID), team_id=str(DEFAULT_TEAM_ID))


def get_default_team_id() -> str:
    return str(DEFAULT_TEAM_ID)
