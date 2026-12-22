"""
Maintenance pipeline.

Runs periodically to maintain knowledge quality:
1. Detect stale content (use-case-aware TTL)
2. Analyze query logs for knowledge gaps
3. Find contradictions
4. Detect near-duplicates
5. Recalculate importance scores
6. Archive low-value nodes
"""

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


USE_CASE_STALENESS = {
    "helpdesk": 30,
    "engineering": 90,
    "engineering_onboarding": 60,
}


class MaintenancePipeline:
    """
    Runs a full maintenance cycle.

    Delegates to the MaintenanceAgent for actual work.
    """

    def __init__(
        self,
        *,
        team_id: str,
        use_case: str = "helpdesk",
        staleness_days: Optional[int] = None,
    ):
        self.team_id = team_id
        self.use_case = use_case
        self.staleness_days = staleness_days or USE_CASE_STALENESS.get(use_case, 60)

    async def run(self, **kwargs) -> Dict[str, Any]:
        """Run the full maintenance pipeline."""
        from agents.maintenance import MaintenanceAgent

        agent = MaintenanceAgent(
            team_id=self.team_id,
            use_case=self.use_case,
            staleness_days=self.staleness_days,
        )

        report = await agent.run_maintenance_cycle()

        await self._record_usage_event(report.to_dict())

        return report.to_dict()

    async def _record_usage_event(self, stats: Dict[str, Any]) -> None:
        """Record a pipeline_completed usage event."""
        from core.db import async_session_factory
        from sqlalchemy import text

        import uuid

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO usage_events (id, team_id, event_type, metadata)
                    VALUES (:id, :team_id, 'pipeline_completed', :metadata)
                """),
                {
                    "id": str(uuid.uuid4()),
                    "team_id": self.team_id,
                    "metadata": {"pipeline_type": "maintenance", **stats},
                },
            )
            await session.commit()
