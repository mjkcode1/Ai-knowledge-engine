"""
Observation collection and importance score updates.

Agents record observations about knowledge quality during retrieval.
These observations drive importance scoring and maintenance decisions.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.types import ObservationType

logger = logging.getLogger(__name__)


@dataclass
class AgentObservation:
    """An observation from an agent about knowledge quality."""

    observation_id: str = ""
    observation_type: ObservationType = ObservationType.QUERY_SUCCESS
    team_id: str = ""
    query: str = ""
    node_ids: List[str] = field(default_factory=list)
    success_score: float = 0.5
    relevance_score: float = 0.5
    completeness_score: float = 0.5
    feedback_text: Optional[str] = None
    correction_text: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)

    def __post_init__(self):
        if not self.observation_id:
            self.observation_id = str(uuid.uuid4())

    @property
    def is_positive(self) -> bool:
        return self.observation_type in (
            ObservationType.QUERY_SUCCESS,
            ObservationType.KNOWLEDGE_USED,
        )

    @property
    def is_negative(self) -> bool:
        return self.observation_type in (
            ObservationType.QUERY_FAILURE,
            ObservationType.OUTDATED,
            ObservationType.CONTRADICTION,
        )

    @property
    def indicates_gap(self) -> bool:
        return self.observation_type in (
            ObservationType.QUERY_FAILURE,
            ObservationType.INCOMPLETE,
            ObservationType.NEW_KNOWLEDGE,
        )


class ObservationCollector:
    """
    Collects and persists agent observations.

    Records observations to the database and updates
    importance scores on affected knowledge nodes.
    """

    def __init__(self, team_id: str):
        self.team_id = team_id

    async def record(self, observation: AgentObservation) -> None:
        """Persist an observation to the database."""
        observation.team_id = self.team_id

        from core.db import async_session_factory
        from sqlalchemy import text

        scores = {
            "success_score": observation.success_score,
            "relevance_score": observation.relevance_score,
            "completeness_score": observation.completeness_score,
        }

        async with async_session_factory() as session:
            for node_id in observation.node_ids or [None]:
                await session.execute(
                    text("""
                        INSERT INTO observations
                            (id, team_id, node_id, query, observation_type, scores, created_at)
                        VALUES (:id, :team_id, :node_id, :query, :obs_type, CAST(:scores AS jsonb), NOW())
                    """),
                    {
                        "id": str(uuid.uuid4()),
                        "team_id": self.team_id,
                        "node_id": node_id,
                        "query": observation.query,
                        "obs_type": observation.observation_type.value,
                        "scores": json.dumps(scores),
                    },
                )

            for nid in (observation.node_ids or []):
                if not nid:
                    continue
                if observation.is_positive:
                    boost = 0.03 * observation.success_score
                    await session.execute(
                        text("""
                            UPDATE knowledge_nodes
                            SET accessed_at = NOW(),
                                importance_score = LEAST(1.0, importance_score + :boost)
                            WHERE id = :nid AND team_id = :team_id
                        """),
                        {"nid": nid, "team_id": self.team_id, "boost": boost},
                    )
                elif observation.is_negative:
                    penalty = 0.05
                    await session.execute(
                        text("""
                            UPDATE knowledge_nodes
                            SET importance_score = GREATEST(0.05, importance_score - :penalty)
                            WHERE id = :nid AND team_id = :team_id
                        """),
                        {"nid": nid, "team_id": self.team_id, "penalty": penalty},
                    )

            await session.commit()

        logger.info(
            "observation_recorded",
            type=observation.observation_type.value,
            team_id=self.team_id,
            node_count=len(observation.node_ids),
        )

    async def record_success(
        self,
        query: str,
        node_ids: List[str],
        success_score: float = 0.8,
    ) -> None:
        await self.record(
            AgentObservation(
                observation_type=ObservationType.QUERY_SUCCESS,
                query=query,
                node_ids=node_ids,
                success_score=success_score,
            )
        )

    async def record_failure(
        self,
        query: str,
        node_ids: Optional[List[str]] = None,
        gap_description: str = "",
    ) -> None:
        await self.record(
            AgentObservation(
                observation_type=ObservationType.QUERY_FAILURE,
                query=query,
                node_ids=node_ids or [],
                success_score=0.0,
                feedback_text=gap_description,
            )
        )

    async def record_correction(
        self,
        query: str,
        node_ids: List[str],
        correction_text: str,
    ) -> None:
        await self.record(
            AgentObservation(
                observation_type=ObservationType.CORRECTION,
                query=query,
                node_ids=node_ids,
                correction_text=correction_text,
            )
        )

    async def get_recent_failures(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Get recent query failures for gap analysis."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT query, scores, created_at
                    FROM observations
                    WHERE team_id = :team_id
                      AND observation_type = 'query_failure'
                    ORDER BY created_at DESC
                    LIMIT :limit
                """),
                {"team_id": self.team_id, "limit": limit},
            )
            return [
                {"query": row.query, "scores": row.scores, "created_at": row.created_at}
                for row in result.fetchall()
            ]

    async def get_node_stats(self, node_id: str) -> Dict[str, Any]:
        """Get observation stats for a specific node."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT observation_type, COUNT(*) as count
                    FROM observations
                    WHERE node_id = :node_id AND team_id = :team_id
                    GROUP BY observation_type
                """),
                {"node_id": node_id, "team_id": self.team_id},
            )
            stats = {row.observation_type: row.count for row in result.fetchall()}

        successes = stats.get("query_success", 0) + stats.get("knowledge_used", 0)
        failures = stats.get("query_failure", 0)
        total = successes + failures

        return {
            "total_observations": sum(stats.values()),
            "success_rate": successes / total if total > 0 else 0.5,
            "by_type": stats,
        }
