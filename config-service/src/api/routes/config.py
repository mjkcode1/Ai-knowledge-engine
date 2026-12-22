"""Team configuration CRUD with hierarchical deep merge."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.hierarchical_config import compute_effective_config
from src.db.database import get_db
from src.db.models import Team
from src.middleware.auth import get_current_team

router = APIRouter()


@router.get("/effective")
async def get_effective_config(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Get the effective (merged) configuration for the current team."""
    # Load org config
    from sqlalchemy import select
    from src.db.models import Organization
    result = await db.execute(select(Organization).where(Organization.id == team.org_id))
    org = result.scalar_one_or_none()
    org_config = org.config if org else {}

    effective = compute_effective_config(org_config, team.config)
    return {"success": True, "result": effective}


@router.get("/")
async def get_team_config(team: Team = Depends(get_current_team)):
    """Get raw team config (without inheritance merge)."""
    return {"success": True, "result": team.config}


@router.put("/")
async def update_team_config(
    config: dict,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Update team configuration."""
    team.config = config
    await db.flush()
    return {"success": True, "result": team.config}
