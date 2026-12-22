"""
Knowledge maintenance agent.

Handles periodic maintenance tasks:
1. Stale content detection (based on use case TTL)
2. Gap analysis (clusters of unanswered queries)
3. Contradiction finding
4. Near-duplicate detection
5. Importance score recalculation
6. Low-value node archiving

Runs as part of the maintenance pipeline.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional

from core import llm
from core.types import KnowledgeType

logger = logging.getLogger(__name__)


class MaintenanceTaskType(str, Enum):
    STALE_DETECTION = "stale_detection"
    GAP_ANALYSIS = "gap_analysis"
    CONTRADICTION_CHECK = "contradiction_check"
    DUPLICATE_DETECTION = "duplicate_detection"
    IMPORTANCE_RECALC = "importance_recalculation"
    ARCHIVE = "archive"


@dataclass
class MaintenanceTask:
    task_id: str = ""
    task_type: MaintenanceTaskType = MaintenanceTaskType.STALE_DETECTION
    node_ids: List[str] = field(default_factory=list)
    description: str = ""
    priority: float = 0.5
    created_at: datetime = field(default_factory=datetime.utcnow)

    def __post_init__(self):
        if not self.task_id:
            self.task_id = str(uuid.uuid4())


@dataclass
class MaintenanceReport:
    stale_nodes: int = 0
    gaps_found: int = 0
    contradictions: int = 0
    duplicates: int = 0
    archived: int = 0
    importance_updated: int = 0
    tasks: List[MaintenanceTask] = field(default_factory=list)
    duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stale_nodes": self.stale_nodes,
            "gaps_found": self.gaps_found,
            "contradictions": self.contradictions,
            "duplicates": self.duplicates,
            "archived": self.archived,
            "importance_updated": self.importance_updated,
            "task_count": len(self.tasks),
            "duration_seconds": self.duration_seconds,
        }


class MaintenanceAgent:
    """
    Runs knowledge maintenance cycles.

    Parameterized by use case for staleness thresholds
    and importance weights.
    """

    def __init__(
        self,
        *,
        team_id: str,
        use_case: str = "helpdesk",
        staleness_days: int = 30,
    ):
        self.team_id = team_id
        self.use_case = use_case
        self.staleness_days = staleness_days

    async def run_maintenance_cycle(self) -> MaintenanceReport:
        """Run a full maintenance cycle."""
        start = datetime.utcnow()
        report = MaintenanceReport()

        stale = await self.detect_stale_content()
        report.stale_nodes = len(stale)
        report.tasks.extend(stale)

        gaps = await self.analyze_gaps()
        report.gaps_found = len(gaps)
        report.tasks.extend(gaps)

        dupes = await self.find_duplicates()
        report.duplicates = len(dupes)
        report.tasks.extend(dupes)

        updated = await self.recalculate_importance()
        report.importance_updated = updated

        archived = await self.archive_low_value()
        report.archived = archived

        report.duration_seconds = (datetime.utcnow() - start).total_seconds()

        logger.info(
            "maintenance_cycle_complete",
            team_id=self.team_id,
            report=report.to_dict(),
        )
        return report

    async def detect_stale_content(self) -> List[MaintenanceTask]:
        """Find knowledge nodes that haven't been updated within the TTL."""
        from core.db import async_session_factory
        from sqlalchemy import text

        cutoff = datetime.utcnow() - timedelta(days=self.staleness_days)

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, content, updated_at
                    FROM knowledge_nodes
                    WHERE team_id = :team_id
                      AND updated_at < :cutoff
                      AND node_type = 'leaf'
                    ORDER BY updated_at ASC
                    LIMIT 100
                """),
                {"team_id": self.team_id, "cutoff": cutoff},
            )
            rows = result.fetchall()

        tasks = []
        for row in rows:
            tasks.append(
                MaintenanceTask(
                    task_type=MaintenanceTaskType.STALE_DETECTION,
                    node_ids=[str(row.id)],
                    description=f"Node not updated since {row.updated_at}",
                    priority=0.6,
                )
            )
        return tasks

    async def analyze_gaps(self) -> List[MaintenanceTask]:
        """Find knowledge gaps from recent failed queries."""
        from agents.observations import ObservationCollector

        collector = ObservationCollector(self.team_id)
        failures = await collector.get_recent_failures(limit=50)

        if not failures:
            return []

        queries = [f["query"] for f in failures]
        embeddings = await llm.embed(queries, team_id=self.team_id)

        import numpy as np
        from sklearn.cluster import DBSCAN

        if len(embeddings) < 3:
            return [
                MaintenanceTask(
                    task_type=MaintenanceTaskType.GAP_ANALYSIS,
                    description=f"Unanswered query: {q}",
                    priority=0.7,
                )
                for q in queries
            ]

        emb_array = np.array(embeddings)
        clustering = DBSCAN(eps=0.3, min_samples=2, metric="cosine").fit(emb_array)

        tasks = []
        for label in set(clustering.labels_):
            if label == -1:
                continue
            cluster_indices = [i for i, l in enumerate(clustering.labels_) if l == label]
            cluster_queries = [queries[i] for i in cluster_indices]
            tasks.append(
                MaintenanceTask(
                    task_type=MaintenanceTaskType.GAP_ANALYSIS,
                    description=f"Knowledge gap cluster ({len(cluster_queries)} queries): {cluster_queries[0][:100]}",
                    priority=0.8,
                )
            )
        return tasks

    async def find_duplicates(self) -> List[MaintenanceTask]:
        """Find near-duplicate knowledge nodes."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT a.id as id_a, b.id as id_b,
                           1 - (a.embedding <=> b.embedding) as similarity
                    FROM knowledge_nodes a
                    JOIN knowledge_nodes b ON a.id < b.id
                        AND a.team_id = b.team_id
                    WHERE a.team_id = :team_id
                      AND a.embedding IS NOT NULL
                      AND b.embedding IS NOT NULL
                      AND 1 - (a.embedding <=> b.embedding) > 0.92
                    LIMIT 50
                """),
                {"team_id": self.team_id},
            )
            rows = result.fetchall()

        tasks = []
        for row in rows:
            tasks.append(
                MaintenanceTask(
                    task_type=MaintenanceTaskType.DUPLICATE_DETECTION,
                    node_ids=[str(row.id_a), str(row.id_b)],
                    description=f"Near-duplicate pair (similarity: {row.similarity:.2f})",
                    priority=0.5,
                )
            )
        return tasks

    async def recalculate_importance(self) -> int:
        """Recalculate importance scores based on observations."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    UPDATE knowledge_nodes kn
                    SET importance_score = GREATEST(0.05, LEAST(1.0,
                        0.5 +
                        COALESCE((
                            SELECT 0.1 * COUNT(*) FILTER (WHERE o.observation_type IN ('query_success', 'knowledge_used'))
                                 - 0.15 * COUNT(*) FILTER (WHERE o.observation_type IN ('query_failure', 'outdated'))
                            FROM observations o
                            WHERE o.node_id = kn.id
                              AND o.created_at > NOW() - INTERVAL '30 days'
                        ), 0)
                    ))
                    WHERE kn.team_id = :team_id
                      AND kn.node_type = 'leaf'
                    RETURNING kn.id
                """),
                {"team_id": self.team_id},
            )
            updated = len(result.fetchall())
            await session.commit()

        return updated

    async def archive_low_value(self, threshold: float = 0.1) -> int:
        """Archive nodes with very low importance and no recent access."""
        from core.db import async_session_factory
        from sqlalchemy import text

        cutoff = datetime.utcnow() - timedelta(days=90)

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    DELETE FROM knowledge_nodes
                    WHERE team_id = :team_id
                      AND importance_score < :threshold
                      AND (accessed_at IS NULL OR accessed_at < :cutoff)
                      AND node_type = 'leaf'
                    RETURNING id
                """),
                {
                    "team_id": self.team_id,
                    "threshold": threshold,
                    "cutoff": cutoff,
                },
            )
            archived = len(result.fetchall())
            await session.commit()

        return archived
