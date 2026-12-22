"""Slack OAuth token storage and retrieval."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import SlackInstallation, Team

router = APIRouter()


class InstallationCreate(BaseModel):
    team_id: str
    workspace_id: str
    workspace_name: str = ""
    bot_token_enc: str
    bot_user_id: str = ""
    data: dict = {}


@router.get("/slack/{workspace_id}")
async def get_installation(
    workspace_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get Slack installation by workspace ID (internal use)."""
    result = await db.execute(
        select(SlackInstallation).where(SlackInstallation.workspace_id == workspace_id)
    )
    installation = result.scalar_one_or_none()
    if not installation:
        raise HTTPException(status_code=404, detail="Installation not found")
    return {
        "success": True,
        "result": {
            "id": str(installation.id),
            "team_id": str(installation.team_id),
            "workspace_id": installation.workspace_id,
            "bot_token_enc": installation.bot_token_enc,
            "bot_user_id": installation.bot_user_id,
            "data": installation.data,
        },
    }


@router.post("/slack")
async def save_installation(
    body: InstallationCreate,
    db: AsyncSession = Depends(get_db),
):
    """Save or update a Slack installation (called during OAuth)."""
    result = await db.execute(
        select(SlackInstallation).where(
            SlackInstallation.workspace_id == body.workspace_id
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.bot_token_enc = body.bot_token_enc
        existing.bot_user_id = body.bot_user_id
        existing.workspace_name = body.workspace_name
        existing.data = body.data
    else:
        installation = SlackInstallation(
            team_id=body.team_id,
            workspace_id=body.workspace_id,
            workspace_name=body.workspace_name,
            bot_token_enc=body.bot_token_enc,
            bot_user_id=body.bot_user_id,
            data=body.data,
        )
        db.add(installation)

    await db.flush()
    return {"success": True, "result": {"workspace_id": body.workspace_id}}
