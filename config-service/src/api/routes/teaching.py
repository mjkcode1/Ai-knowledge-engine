"""Pending teaching review queue."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import PendingTeaching, Team, TeachingStatus, UsageEvent
from src.middleware.auth import get_current_team

router = APIRouter()


class TeachingReview(BaseModel):
    status: TeachingStatus
    reviewed_by: str = "api"


@router.get("/pending")
async def list_pending_teachings(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """List pending teaching items for review."""
    result = await db.execute(
        select(PendingTeaching)
        .where(
            PendingTeaching.team_id == team.id,
            PendingTeaching.status == TeachingStatus.pending,
        )
        .order_by(PendingTeaching.created_at.desc())
    )
    teachings = result.scalars().all()
    return {
        "success": True,
        "result": [
            {
                "id": str(t.id),
                "content": t.content,
                "source": t.source,
                "source_type": t.source_type.value,
                "confidence": t.confidence,
                "status": t.status.value,
                "created_at": t.created_at.isoformat(),
            }
            for t in teachings
        ],
    }


@router.post("/{teaching_id}/review")
async def review_teaching(
    teaching_id: UUID,
    body: TeachingReview,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Approve or reject a teaching item."""
    result = await db.execute(
        select(PendingTeaching).where(
            PendingTeaching.id == teaching_id, PendingTeaching.team_id == team.id
        )
    )
    teaching = result.scalar_one_or_none()
    if not teaching:
        raise HTTPException(status_code=404, detail="Teaching item not found")

    teaching.status = body.status
    teaching.reviewed_by = body.reviewed_by

    event = UsageEvent(
        team_id=team.id,
        channel_id=teaching.channel_id,
        event_type=f"teaching_{body.status.value}",
        metadata_={"teaching_id": str(teaching_id)},
    )
    db.add(event)
    await db.flush()
    return {"success": True, "result": {"status": teaching.status.value}}
