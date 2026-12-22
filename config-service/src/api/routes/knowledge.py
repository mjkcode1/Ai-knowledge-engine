"""Knowledge CRUD and search endpoints."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import get_db
from src.db.models import KnowledgeNode, KnowledgeNodeType, SourceType, Team
from src.middleware.auth import get_current_team

router = APIRouter()


class KnowledgeNodeCreate(BaseModel):
    content: str
    metadata: dict = {}
    node_type: KnowledgeNodeType = KnowledgeNodeType.leaf
    source_type: SourceType = SourceType.slack
    channel_id: Optional[UUID] = None
    parent_id: Optional[UUID] = None


@router.get("/")
async def list_knowledge(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
    node_type: Optional[KnowledgeNodeType] = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
):
    """List knowledge nodes for the team."""
    query = select(KnowledgeNode).where(KnowledgeNode.team_id == team.id)
    if node_type:
        query = query.where(KnowledgeNode.node_type == node_type)
    query = query.order_by(KnowledgeNode.importance_score.desc()).offset(offset).limit(limit)

    result = await db.execute(query)
    nodes = result.scalars().all()
    return {
        "success": True,
        "result": [_node_to_dict(n) for n in nodes],
    }


@router.post("/")
async def create_knowledge_node(
    body: KnowledgeNodeCreate,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Create a knowledge node."""
    node = KnowledgeNode(
        team_id=team.id,
        channel_id=body.channel_id,
        content=body.content,
        metadata_=body.metadata,
        node_type=body.node_type,
        source_type=body.source_type,
        parent_id=body.parent_id,
    )
    db.add(node)
    await db.flush()
    return {"success": True, "result": _node_to_dict(node)}


@router.get("/stats")
async def knowledge_stats(
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Get knowledge base statistics."""
    total = await db.execute(
        select(func.count(KnowledgeNode.id)).where(KnowledgeNode.team_id == team.id)
    )
    by_type = await db.execute(
        select(KnowledgeNode.node_type, func.count(KnowledgeNode.id))
        .where(KnowledgeNode.team_id == team.id)
        .group_by(KnowledgeNode.node_type)
    )
    return {
        "success": True,
        "result": {
            "total_nodes": total.scalar() or 0,
            "by_type": {row[0].value: row[1] for row in by_type.all()},
        },
    }


@router.delete("/{node_id}")
async def delete_knowledge_node(
    node_id: UUID,
    team: Team = Depends(get_current_team),
    db: AsyncSession = Depends(get_db),
):
    """Delete a knowledge node."""
    result = await db.execute(
        select(KnowledgeNode).where(
            KnowledgeNode.id == node_id, KnowledgeNode.team_id == team.id
        )
    )
    node = result.scalar_one_or_none()
    if not node:
        raise HTTPException(status_code=404, detail="Knowledge node not found")
    await db.delete(node)
    return {"success": True, "result": {"deleted": True}}


def _node_to_dict(node: KnowledgeNode) -> dict:
    return {
        "id": str(node.id),
        "content": node.content,
        "metadata": node.metadata_,
        "importance_score": node.importance_score,
        "node_type": node.node_type.value,
        "source_type": node.source_type.value,
        "channel_id": str(node.channel_id) if node.channel_id else None,
        "parent_id": str(node.parent_id) if node.parent_id else None,
        "created_at": node.created_at.isoformat(),
        "updated_at": node.updated_at.isoformat(),
    }
