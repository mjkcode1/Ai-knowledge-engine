"""Integration CRUD — connect, list, update, disconnect data sources."""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import Integration, IntegrationStatus, IntegrationType, Team
from src.middleware.auth import get_current_team

router = APIRouter()


class IntegrationCreate(BaseModel):
    type: str
    config: dict = {}
    sync_frequency_seconds: int = 21600


class IntegrationUpdate(BaseModel):
    config: Optional[dict] = None
    sync_frequency_seconds: Optional[int] = None


@router.get("/")
async def list_integrations(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """List all integrations for the team."""
    result = await db.execute(
        select(Integration).where(Integration.team_id == team.id)
    )
    integrations = result.scalars().all()
    return {
        "success": True,
        "result": [_serialize(i) for i in integrations],
    }


@router.post("/")
async def create_integration(
    body: IntegrationCreate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Connect a new integration."""
    try:
        int_type = IntegrationType(body.type)
    except ValueError:
        valid = [t.value for t in IntegrationType]
        raise HTTPException(400, f"Invalid type '{body.type}'. Valid: {valid}")

    existing = await db.execute(
        select(Integration).where(
            Integration.team_id == team.id,
            Integration.type == int_type,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"Integration '{body.type}' already connected. Disconnect first.")

    integration = Integration(
        team_id=team.id,
        type=int_type,
        config_enc=body.config,
        status=IntegrationStatus.active,
        sync_frequency_seconds=body.sync_frequency_seconds,
    )
    db.add(integration)
    await db.commit()
    await db.refresh(integration)

    return {"success": True, "result": _serialize(integration)}


@router.get("/{integration_id}")
async def get_integration(
    integration_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Get a single integration's details."""
    integration = await _get_integration(db, team.id, integration_id)
    return {"success": True, "result": _serialize(integration)}


@router.patch("/{integration_id}")
async def update_integration(
    integration_id: UUID,
    body: IntegrationUpdate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Update integration config or sync frequency."""
    integration = await _get_integration(db, team.id, integration_id)

    if body.config is not None:
        integration.config_enc = body.config
        integration.status = IntegrationStatus.active
        integration.error_message = None
        integration.error_at = None
    if body.sync_frequency_seconds is not None:
        integration.sync_frequency_seconds = body.sync_frequency_seconds

    await db.commit()
    await db.refresh(integration)

    return {"success": True, "result": _serialize(integration)}


@router.delete("/{integration_id}")
async def disconnect_integration(
    integration_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Disconnect (soft-delete) an integration."""
    integration = await _get_integration(db, team.id, integration_id)
    integration.status = IntegrationStatus.disconnected
    await db.commit()

    return {"success": True, "result": {"id": str(integration_id), "status": "disconnected"}}


@router.post("/{integration_id}/reconnect")
async def reconnect_integration(
    integration_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Re-activate an errored or disconnected integration."""
    integration = await _get_integration(db, team.id, integration_id)
    integration.status = IntegrationStatus.active
    integration.error_message = None
    integration.error_at = None
    await db.commit()
    await db.refresh(integration)

    return {"success": True, "result": _serialize(integration)}


async def _get_integration(db: AsyncSession, team_id: UUID, integration_id: UUID) -> Integration:
    result = await db.execute(
        select(Integration).where(
            Integration.id == integration_id,
            Integration.team_id == team_id,
        )
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(404, "Integration not found")
    return integration


def _serialize(i: Integration) -> dict:
    config_safe = dict(i.config_enc) if i.config_enc else {}
    for key in ("token", "api_token", "api_key", "secret"):
        if key in config_safe:
            val = config_safe[key]
            if isinstance(val, str) and len(val) > 8:
                config_safe[key] = val[:4] + "..." + val[-4:]

    return {
        "id": str(i.id),
        "type": i.type.value if hasattr(i.type, "value") else str(i.type),
        "config": config_safe,
        "status": i.status.value if hasattr(i.status, "value") else str(i.status),
        "last_synced_at": i.last_synced_at.isoformat() if i.last_synced_at else None,
        "error_message": i.error_message,
        "error_at": i.error_at.isoformat() if i.error_at else None,
        "sync_frequency_seconds": i.sync_frequency_seconds,
        "created_at": i.created_at.isoformat() if i.created_at else None,
    }
