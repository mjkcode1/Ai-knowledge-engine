"""Usage tracking and analytics reports."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import Team, UsageEvent
from src.middleware.auth import get_current_team

router = APIRouter()


@router.get("/events")
async def list_events(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
    event_type: Optional[str] = None,
    limit: int = Query(default=50, le=200),
):
    """List recent usage events."""
    query = select(UsageEvent).where(UsageEvent.team_id == team.id)
    if event_type:
        query = query.where(UsageEvent.event_type == event_type)
    query = query.order_by(UsageEvent.created_at.desc()).limit(limit)

    result = await db.execute(query)
    events = result.scalars().all()
    return {
        "success": True,
        "result": [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "metadata": e.metadata_,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
    }


@router.get("/summary")
async def usage_summary(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
    days: int = Query(default=7, le=90),
):
    """Get usage summary for the last N days."""
    since = datetime.now(timezone.utc) - timedelta(days=days)

    result = await db.execute(
        select(UsageEvent.event_type, func.count(UsageEvent.id))
        .where(UsageEvent.team_id == team.id, UsageEvent.created_at >= since)
        .group_by(UsageEvent.event_type)
    )
    counts = {row[0]: row[1] for row in result.all()}

    return {
        "success": True,
        "result": {
            "period_days": days,
            "events": counts,
            "total": sum(counts.values()),
        },
    }


@router.post("/record")
async def record_event(
    event_type: str,
    metadata: dict = {},
    channel_id: Optional[str] = None,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Record a usage event. Called by other services."""
    event = UsageEvent(
        team_id=team.id,
        channel_id=channel_id,
        event_type=event_type,
        metadata_=metadata,
    )
    db.add(event)
    await db.flush()
    return {"success": True, "result": {"id": str(event.id)}}
