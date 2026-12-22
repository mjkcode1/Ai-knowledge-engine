"""
Teaching interface for knowledge ingestion.

Handles new knowledge processing:
1. Content analysis (type, entities, importance)
2. Deduplication via semantic similarity
3. Conflict resolution (contradiction detection, merge)
4. Auto-approve high-confidence, queue uncertain for review
5. Persist approved knowledge to database

Ported from IncidentFox — generalized for all use cases.
"""

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from core import llm
from core.metadata import NodeMetadata, SourceInfo, ValidationStatus
from core.node import KnowledgeNode
from core.types import KnowledgeType
from intelligence.analyzer import ContentAnalyzer
from intelligence.conflict_resolver import ConflictResolver
from intelligence.models import ConflictRecommendation

logger = logging.getLogger(__name__)


class TeachStatus(str, Enum):
    ACCEPTED = "accepted"
    QUEUED = "queued"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    MERGED = "merged"


@dataclass
class TeachResult:
    status: TeachStatus
    node_id: Optional[str] = None
    message: str = ""
    confidence: float = 0.0
    conflicts: List[Dict[str, Any]] = None

    def __post_init__(self):
        if self.conflicts is None:
            self.conflicts = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "node_id": self.node_id,
            "message": self.message,
            "confidence": self.confidence,
        }


class TeachingInterface:
    """
    Main teaching interface for knowledge ingestion.

    Usage:
        teacher = TeachingInterface(team_id="team-123")
        result = await teacher.teach("PostgreSQL connections pool at 20 by default...")
    """

    def __init__(
        self,
        *,
        team_id: str,
        channel_id: Optional[str] = None,
        channel_name: Optional[str] = None,
        use_case: str = "helpdesk",
        use_case_config: Optional[Dict[str, Any]] = None,
        auto_approve_threshold: float = 0.8,
        similarity_threshold: float = 0.85,
        embedding_model: str = "text-embedding-3-small",
    ):
        self.team_id = team_id
        self.channel_id = channel_id
        self.channel_name = channel_name
        self.use_case = use_case
        self.use_case_config = use_case_config
        self.auto_approve_threshold = auto_approve_threshold
        self.similarity_threshold = similarity_threshold
        self.embedding_model = embedding_model
        self._channel_name_resolved = False

        self.analyzer = ContentAnalyzer(team_id=team_id)
        self.conflict_resolver = ConflictResolver(
            team_id=team_id,
            similarity_threshold=similarity_threshold,
            embedding_model=embedding_model,
        )

    async def _resolve_channel_name(self) -> Optional[str]:
        """Look up channel name from DB if we have channel_id but no name."""
        if self.channel_name:
            return self.channel_name
        if self._channel_name_resolved or not self.channel_id:
            return self.channel_name
        self._channel_name_resolved = True
        try:
            from core.db import async_session_factory
            from sqlalchemy import text

            async with async_session_factory() as session:
                result = await session.execute(
                    text("SELECT name FROM channels WHERE id = :id"),
                    {"id": self.channel_id},
                )
                row = result.fetchone()
                if row:
                    self.channel_name = row.name
        except Exception as e:
            logger.debug(f"channel_name_lookup_failed: {e}")
        return self.channel_name

    async def teach(
        self,
        content: str,
        *,
        source_type: str = "slack",
        source: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TeachResult:
        """
        Submit new knowledge for learning.

        1. Analyze content
        2. Check for duplicates/conflicts
        3. Auto-approve or queue for review
        """
        analysis = await self.analyzer.analyze(
            content, use_case=self.use_case, use_case_config=self.use_case_config
        )

        existing_nodes = await self._find_similar_nodes(content)

        if existing_nodes:
            resolution = await self.conflict_resolver.resolve_and_apply(
                content,
                existing_nodes,
                use_case=self.use_case,
                auto_approve_threshold=self.auto_approve_threshold,
            )

            action = resolution["action"]

            if action == "skip":
                return TeachResult(
                    status=TeachStatus.DUPLICATE,
                    message="Duplicate knowledge detected",
                    confidence=resolution["conflicts"][0].confidence if resolution["conflicts"] else 0.9,
                )

            if action == "replace" and resolution.get("auto_applied"):
                node_id = await self._replace_node(
                    resolution["existing_node_id"], content, analysis, source_type, source
                )
                return TeachResult(
                    status=TeachStatus.ACCEPTED,
                    node_id=node_id,
                    message="Replaced outdated knowledge",
                    confidence=analysis.confidence,
                )

            if action == "merge" and resolution.get("merged_content"):
                node_id = await self._replace_node(
                    resolution["existing_node_id"],
                    resolution["merged_content"],
                    analysis,
                    source_type,
                    source,
                )
                return TeachResult(
                    status=TeachStatus.MERGED,
                    node_id=node_id,
                    message="Merged with existing knowledge",
                    confidence=analysis.confidence,
                )

            if action == "flag_review":
                teaching_id = await self._queue_for_review(
                    content, analysis, source_type, source
                )
                return TeachResult(
                    status=TeachStatus.QUEUED,
                    node_id=teaching_id,
                    message=resolution.get("reason", "Needs human review"),
                    confidence=analysis.confidence,
                    conflicts=[c.__dict__ for c in resolution.get("conflicts", [])],
                )

        if analysis.confidence >= self.auto_approve_threshold:
            node_id = await self._create_node(content, analysis, source_type, source)
            return TeachResult(
                status=TeachStatus.ACCEPTED,
                node_id=node_id,
                message="Knowledge accepted and stored",
                confidence=analysis.confidence,
            )

        teaching_id = await self._queue_for_review(content, analysis, source_type, source)
        return TeachResult(
            status=TeachStatus.QUEUED,
            node_id=teaching_id,
            message="Queued for buddy review (confidence below threshold)",
            confidence=analysis.confidence,
        )

    async def teach_from_correction(
        self,
        original_content: str,
        correction: str,
        *,
        source: Optional[str] = None,
    ) -> TeachResult:
        """Learn from a user correction — routes through teach() for dedup."""
        return await self.teach(
            correction,
            source_type="correction",
            source=source,
        )

    async def _find_similar_nodes(self, content: str) -> List[Dict[str, Any]]:
        """Find existing knowledge nodes similar to the new content."""
        from core.db import async_session_factory
        from sqlalchemy import text

        embedding = await llm.embed_single(
            content, model=self.embedding_model, team_id=self.team_id
        )

        embedding_str = "[" + ",".join(str(x) for x in embedding) + "]"

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, content,
                           1 - (embedding <=> CAST(:embedding AS vector)) as similarity
                    FROM knowledge_nodes
                    WHERE team_id = :team_id
                      AND embedding IS NOT NULL
                      AND 1 - (embedding <=> CAST(:embedding AS vector)) > :threshold
                    ORDER BY embedding <=> CAST(:embedding AS vector)
                    LIMIT 5
                """),
                {
                    "embedding": embedding_str,
                    "team_id": self.team_id,
                    "threshold": self.similarity_threshold,
                },
            )
            rows = result.fetchall()

        return [
            {
                "id": str(row.id),
                "content": row.content,
            }
            for row in rows
        ]

    async def _create_node(
        self,
        content: str,
        analysis,
        source_type: str,
        source: Optional[str],
    ) -> str:
        """Create and persist a new knowledge node."""
        node_id = str(uuid.uuid4())
        embedding = await llm.embed_single(
            content, model=self.embedding_model, team_id=self.team_id
        )

        channel_name = await self._resolve_channel_name()

        node = KnowledgeNode(
            node_id=node_id,
            text=content,
            team_id=self.team_id,
            embedding=embedding,
            knowledge_type=KnowledgeType.from_string(analysis.knowledge_type),
            keywords=analysis.keywords,
            channel_id=self.channel_id,
            source_type=source_type,
            metadata=NodeMetadata(
                knowledge_type=analysis.knowledge_type,
                topics=analysis.topics,
                confidence=analysis.confidence,
                source=SourceInfo(
                    source_type=source_type,
                    source_url=source,
                    channel_id=self.channel_id,
                    channel_name=channel_name,
                ),
                entities_mentioned=[e.name for e in analysis.entities],
                structured=analysis.structured,
            ),
        )

        await node.persist()

        await self._populate_graph(node_id, analysis)

        logger.info(
            "knowledge_created",
            node_id=node_id,
            team_id=self.team_id,
            knowledge_type=analysis.knowledge_type,
            confidence=analysis.confidence,
            entities=len(analysis.entities),
            relationships=len(analysis.relationships),
        )
        return node_id

    async def _populate_graph(self, node_id: str, analysis) -> None:
        """Store entity relationships as knowledge edges (not separate nodes)."""
        from core.db import async_session_factory
        from sqlalchemy import text

        if not analysis.relationships:
            return

        try:
            async with async_session_factory() as session:
                for rel in analysis.relationships:
                    await session.execute(
                        text("""
                            INSERT INTO knowledge_edges
                                (id, source_id, target_id, relationship, weight, created_at)
                            VALUES (:id, :source_id, :source_id, :relationship, :weight, NOW())
                            ON CONFLICT DO NOTHING
                        """),
                        {
                            "id": str(uuid.uuid4()),
                            "source_id": node_id,
                            "relationship": f"{rel.source} {rel.relationship_type} {rel.target}",
                            "weight": rel.confidence,
                        },
                    )
                await session.commit()
        except Exception as e:
            logger.warning(f"graph_edge_error: {e}")

    async def _replace_node(
        self,
        existing_id: str,
        new_content: str,
        analysis,
        source_type: str,
        source: Optional[str],
    ) -> str:
        """Replace an existing node's content."""
        from core.db import async_session_factory
        from sqlalchemy import text

        embedding = await llm.embed_single(
            new_content, model=self.embedding_model, team_id=self.team_id
        )

        channel_name = await self._resolve_channel_name()

        metadata = NodeMetadata(
            knowledge_type=analysis.knowledge_type,
            topics=analysis.topics,
            confidence=analysis.confidence,
            source=SourceInfo(
                source_type=source_type,
                source_url=source,
                channel_id=self.channel_id,
                channel_name=channel_name,
            ),
            structured=analysis.structured,
        )

        embedding_str = "[" + ",".join(str(x) for x in embedding) + "]"

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    UPDATE knowledge_nodes
                    SET content = :content, embedding = CAST(:embedding AS vector),
                        metadata = CAST(:metadata AS jsonb), importance_score = :importance
                    WHERE id = :id
                """),
                {
                    "id": existing_id,
                    "content": new_content,
                    "embedding": embedding_str,
                    "metadata": json.dumps(metadata.to_dict()),
                    "importance": analysis.importance.overall,
                },
            )
            await session.commit()

        return existing_id

    async def _queue_for_review(
        self,
        content: str,
        analysis,
        source_type: str,
        source: Optional[str],
    ) -> str:
        """Queue knowledge for human review via buddy channel."""
        from core.db import async_session_factory
        from sqlalchemy import text

        teaching_id = str(uuid.uuid4())

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO pending_teachings
                        (id, team_id, channel_id, content, source, source_type, confidence, status, created_at, updated_at)
                    VALUES
                        (:id, :team_id, :channel_id, :content, :source, :source_type, :confidence, 'pending', NOW(), NOW())
                """),
                {
                    "id": teaching_id,
                    "team_id": self.team_id,
                    "channel_id": self.channel_id,
                    "content": content,
                    "source": source,
                    "source_type": source_type,
                    "confidence": analysis.confidence,
                },
            )
            await session.commit()

        return teaching_id
