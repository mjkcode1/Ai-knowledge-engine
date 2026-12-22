"""
Pipeline orchestrator.

Coordinates the three pipeline types:
1. Onboarding: scan channel history → extract → build tree → report
2. Daily learning: new messages → pre-filter → extract → teach
3. Maintenance: stale detection, gap analysis, contradiction finding

Records pipeline runs in the database for progress tracking.
"""

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from core.db import async_session_factory

logger = logging.getLogger(__name__)


class PipelineOrchestrator:
    """Coordinates pipeline runs and tracks progress."""

    def __init__(
        self,
        *,
        team_id: str,
        channel_id: Optional[str] = None,
        use_case: str = "helpdesk",
        use_case_config: Optional[Dict[str, Any]] = None,
    ):
        self.team_id = team_id
        self.channel_id = channel_id
        self.use_case = use_case
        self.use_case_config = use_case_config

    async def run_onboarding(self, **kwargs) -> Dict[str, Any]:
        """Run the onboarding pipeline for a channel."""
        from .onboarding import OnboardingPipeline

        run_id = await self._start_run("onboarding")

        try:
            pipeline = OnboardingPipeline(
                team_id=self.team_id,
                channel_id=self.channel_id,
                use_case=self.use_case,
                use_case_config=self.use_case_config,
            )
            result = await pipeline.run(**kwargs)
            await self._complete_run(run_id, result)
            return {"run_id": run_id, "status": "completed", **result}

        except Exception as e:
            logger.error(f"Onboarding pipeline failed: {e}")
            await self._fail_run(run_id, str(e))
            return {"run_id": run_id, "status": "failed", "error": str(e)}

    async def run_daily_learning(self, **kwargs) -> Dict[str, Any]:
        """Run the daily learning pipeline."""
        from .daily_learning import DailyLearningPipeline

        run_id = await self._start_run("daily")

        try:
            pipeline = DailyLearningPipeline(
                team_id=self.team_id,
                channel_id=self.channel_id,
                use_case=self.use_case,
                use_case_config=self.use_case_config,
            )
            result = await pipeline.run(**kwargs)
            await self._complete_run(run_id, result)
            return {"run_id": run_id, "status": "completed", **result}

        except Exception as e:
            logger.error(f"Daily learning pipeline failed: {e}")
            await self._fail_run(run_id, str(e))
            return {"run_id": run_id, "status": "failed", "error": str(e)}

    async def run_maintenance(self, **kwargs) -> Dict[str, Any]:
        """Run the maintenance pipeline."""
        from .maintenance import MaintenancePipeline

        run_id = await self._start_run("maintenance")

        try:
            pipeline = MaintenancePipeline(
                team_id=self.team_id,
                use_case=self.use_case,
            )
            result = await pipeline.run(**kwargs)
            await self._complete_run(run_id, result)
            return {"run_id": run_id, "status": "completed", **result}

        except Exception as e:
            logger.error(f"Maintenance pipeline failed: {e}")
            await self._fail_run(run_id, str(e))
            return {"run_id": run_id, "status": "failed", "error": str(e)}

    async def _start_run(self, pipeline_type: str) -> str:
        """Record a pipeline run start in the database."""
        from sqlalchemy import text

        run_id = str(uuid.uuid4())

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO pipeline_runs
                        (id, team_id, channel_id, pipeline_type, status, stats, started_at)
                    VALUES (:id, :team_id, :channel_id, :pipeline_type, 'running', '{}', NOW())
                """),
                {
                    "id": run_id,
                    "team_id": self.team_id,
                    "channel_id": self.channel_id,
                    "pipeline_type": pipeline_type,
                },
            )
            await session.commit()

        logger.info(
            "pipeline_started",
            run_id=run_id,
            team_id=self.team_id,
            pipeline_type=pipeline_type,
        )
        return run_id

    async def _complete_run(self, run_id: str, stats: Dict[str, Any]) -> None:
        import json as _json
        from sqlalchemy import text

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    UPDATE pipeline_runs
                    SET status = 'completed', stats = CAST(:stats AS jsonb), completed_at = NOW()
                    WHERE id = :id
                """),
                {"id": run_id, "stats": _json.dumps(stats)},
            )
            await session.commit()

    async def _fail_run(self, run_id: str, error: str) -> None:
        import json as _json
        from sqlalchemy import text

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    UPDATE pipeline_runs
                    SET status = 'failed', stats = CAST(:stats AS jsonb), completed_at = NOW()
                    WHERE id = :id
                """),
                {"id": run_id, "stats": _json.dumps({"error": error[:500]})},
            )
            await session.commit()

    async def get_run_status(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Get the status of a pipeline run."""
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, pipeline_type, status, stats, started_at, completed_at
                    FROM pipeline_runs WHERE id = :id
                """),
                {"id": run_id},
            )
            row = result.fetchone()

        if not row:
            return None

        return {
            "run_id": str(row.id),
            "pipeline_type": row.pipeline_type,
            "status": row.status,
            "stats": row.stats,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        }
