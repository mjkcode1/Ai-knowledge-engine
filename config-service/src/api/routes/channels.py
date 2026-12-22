"""Channel and buddy channel management."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import (
    BuddyChannel,
    Channel,
    ChannelStatus,
    OnboardingStatus,
    Platform,
    Team,
    UseCase,
    UsageEvent,
)
from src.middleware.auth import get_current_team

router = APIRouter()


class ChannelCreate(BaseModel):
    platform: Platform
    external_id: str
    name: str
    use_case: UseCase
    use_case_description: Optional[str] = None
    config: dict = {}


class BuddyChannelCreate(BaseModel):
    external_id: str
    buddy_user_ids: list[str]
    config: dict = {}


@router.get("/")
async def list_channels(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """List all channels for the current team."""
    result = await db.execute(
        select(Channel).where(
            Channel.team_id == team.id,
            Channel.status != ChannelStatus.archived,
        )
    )
    channels = result.scalars().all()
    return {
        "success": True,
        "result": [
            {
                "id": str(ch.id),
                "platform": ch.platform.value,
                "external_id": ch.external_id,
                "name": ch.name,
                "use_case": ch.use_case.value,
                "status": ch.status.value,
                "onboarding_status": ch.onboarding_status.value,
            }
            for ch in channels
        ],
    }


@router.post("/")
async def create_channel(
    body: ChannelCreate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Register a new channel for learning."""
    channel = Channel(
        team_id=team.id,
        platform=body.platform,
        external_id=body.external_id,
        name=body.name,
        use_case=body.use_case,
        use_case_description=body.use_case_description,
        config=body.config,
    )
    db.add(channel)

    # Record analytics event
    event = UsageEvent(
        team_id=team.id,
        event_type="channel_created",
        metadata_={"use_case": body.use_case.value, "platform": body.platform.value},
    )
    db.add(event)

    await db.flush()
    return {
        "success": True,
        "result": {
            "id": str(channel.id),
            "external_id": channel.external_id,
            "use_case": channel.use_case.value,
        },
    }


@router.get("/{channel_id}")
async def get_channel(
    channel_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Get channel details."""
    result = await db.execute(
        select(Channel).where(Channel.id == channel_id, Channel.team_id == team.id)
    )
    channel = result.scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")
    return {"success": True, "result": _channel_to_dict(channel)}


@router.post("/{channel_id}/buddy")
async def create_buddy_channel(
    channel_id: UUID,
    body: BuddyChannelCreate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Create or update the buddy channel for a configured channel."""
    result = await db.execute(
        select(Channel).where(Channel.id == channel_id, Channel.team_id == team.id)
    )
    channel = result.scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    buddy = BuddyChannel(
        channel_id=channel.id,
        external_id=body.external_id,
        buddy_user_ids=body.buddy_user_ids,
        config=body.config,
    )
    db.add(buddy)
    await db.flush()
    return {
        "success": True,
        "result": {"id": str(buddy.id), "external_id": buddy.external_id},
    }


@router.patch("/{channel_id}/onboarding-status")
async def update_onboarding_status(
    channel_id: UUID,
    status: OnboardingStatus,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Update the onboarding status of a channel."""
    result = await db.execute(
        select(Channel).where(Channel.id == channel_id, Channel.team_id == team.id)
    )
    channel = result.scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    channel.onboarding_status = status
    await db.flush()

    if status == OnboardingStatus.complete:
        event = UsageEvent(
            team_id=team.id,
            channel_id=channel.id,
            event_type="onboarding_completed",
        )
        db.add(event)

    return {"success": True, "result": {"onboarding_status": status.value}}


@router.get("/by-external/{platform}/{external_id}")
async def get_channel_by_external_id(
    platform: Platform,
    external_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Look up a channel by platform + external ID (internal use)."""
    result = await db.execute(
        select(Channel).where(
            Channel.platform == platform,
            Channel.external_id == external_id,
        )
    )
    channel = result.scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")
    return {"success": True, "result": _channel_to_dict(channel)}


def _channel_to_dict(channel: Channel) -> dict:
    return {
        "id": str(channel.id),
        "team_id": str(channel.team_id),
        "platform": channel.platform.value,
        "external_id": channel.external_id,
        "name": channel.name,
        "use_case": channel.use_case.value,
        "use_case_description": channel.use_case_description,
        "config": channel.config,
        "status": channel.status.value,
        "onboarding_status": channel.onboarding_status.value,
        "last_scan_cursor": channel.last_scan_cursor,
    }
