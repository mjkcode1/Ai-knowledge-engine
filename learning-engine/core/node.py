"""
Enhanced knowledge node with importance scoring and graph integration.

Bridges RAPTOR tree nodes with the knowledge graph and database models.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from .metadata import NodeMetadata, ValidationStatus
from .types import ImportanceScore, ImportanceWeights, KnowledgeType


@dataclass
class KnowledgeNode:
    """
    A node in the knowledge tree with importance scoring,
    metadata, and knowledge graph entity references.
    """

    node_id: str
    text: str
    team_id: str

    children: Set[str] = field(default_factory=set)
    parent_id: Optional[str] = None
    layer: int = 0

    embedding: Optional[List[float]] = None
    knowledge_type: KnowledgeType = KnowledgeType.FACTUAL
    importance: ImportanceScore = field(default_factory=ImportanceScore)
    metadata: Optional[NodeMetadata] = None

    keywords: List[str] = field(default_factory=list)
    node_type: str = "leaf"  # leaf, summary, root

    channel_id: Optional[str] = None
    source_type: str = "slack"

    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)

    _content_hash: Optional[str] = field(default=None, repr=False)

    def __post_init__(self):
        if not self.node_id:
            self.node_id = str(uuid.uuid4())
        if self._content_hash is None:
            self._content_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        content = self.text.strip().lower()
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    @property
    def content_hash(self) -> str:
        if self._content_hash is None:
            self._content_hash = self._compute_hash()
        return self._content_hash

    @property
    def is_leaf(self) -> bool:
        return len(self.children) == 0

    @property
    def confidence(self) -> float:
        if self.metadata:
            return self.metadata.confidence
        return 0.5

    def get_importance(self, weights: Optional[ImportanceWeights] = None) -> float:
        ttl_days = self.knowledge_type.default_ttl_days
        return self.importance.compute_final(weights=weights, content_ttl_days=ttl_days)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "text": self.text,
            "team_id": self.team_id,
            "children": list(self.children),
            "parent_id": self.parent_id,
            "layer": self.layer,
            "knowledge_type": self.knowledge_type.value,
            "importance": {
                "explicit_priority": self.importance.explicit_priority,
                "access_count": self.importance.access_count,
                "authority_score": self.importance.authority_score,
            },
            "metadata": self.metadata.to_dict() if self.metadata else None,
            "keywords": self.keywords,
            "node_type": self.node_type,
            "channel_id": self.channel_id,
            "source_type": self.source_type,
            "content_hash": self.content_hash,
        }

    async def persist(self) -> None:
        """Save this node to the knowledge_nodes table."""
        from core.db import async_session_factory
        from sqlalchemy import text

        metadata_dict = self.metadata.to_dict() if self.metadata else {}

        embedding_str = None
        if self.embedding:
            embedding_str = "[" + ",".join(str(x) for x in self.embedding) + "]"

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO knowledge_nodes
                        (id, team_id, channel_id, content, embedding, metadata,
                         importance_score, node_type, parent_id, source_type,
                         created_at, updated_at)
                    VALUES
                        (:id, :team_id, :channel_id, :content,
                         CAST(:embedding AS vector), CAST(:metadata AS jsonb),
                         :importance_score, :node_type, :parent_id, :source_type,
                         NOW(), NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        content = :content,
                        embedding = CAST(:embedding AS vector),
                        metadata = CAST(:metadata AS jsonb),
                        importance_score = :importance_score,
                        node_type = :node_type,
                        parent_id = :parent_id,
                        updated_at = NOW()
                """),
                {
                    "id": self.node_id,
                    "team_id": self.team_id,
                    "channel_id": self.channel_id,
                    "content": self.text,
                    "embedding": embedding_str,
                    "metadata": json.dumps(metadata_dict),
                    "importance_score": self.get_importance(),
                    "node_type": self.node_type,
                    "parent_id": self.parent_id,
                    "source_type": self.source_type,
                },
            )
            await session.commit()
