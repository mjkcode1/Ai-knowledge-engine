"""
Background scheduler for automated pipelines.

Runs daily learning and maintenance pipelines on a schedule.
Uses asyncio tasks — no external scheduler dependency.
"""

import asyncio
import logging
from datetime import datetime, time, timezone
from typing import Optional

from core.db import async_session_factory

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"

DAILY_LEARNING_HOUR = 2  # 2 AM UTC
MAINTENANCE_HOUR = 4  # 4 AM UTC
PROACTIVE_HOUR = 8  # 8 AM UTC — daily digest + stale alerts + followups
WEEKLY_REPORT_DAY = 0  # Monday
WEEKLY_REPORT_HOUR = 9  # 9 AM UTC


class PipelineScheduler:
    """Background scheduler for learning and maintenance pipelines."""

    def __init__(self):
        self._running = False
        self._task: Optional[asyncio.Task] = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("scheduler_started")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
        logger.info("scheduler_stopped")

    async def _run_loop(self):
        """Main scheduler loop — checks every 30 minutes."""
        last_daily_run = None
        last_maintenance_run = None
        last_proactive_run = None
        last_weekly_report = None

        while self._running:
            try:
                now = datetime.now(timezone.utc)
                today = now.date()

                if now.hour == DAILY_LEARNING_HOUR and last_daily_run != today:
                    logger.info("scheduler_daily_learning_start")
                    await self._run_daily_learning()
                    await self._run_integration_sync()
                    last_daily_run = today

                if now.hour == MAINTENANCE_HOUR and last_maintenance_run != today:
                    logger.info("scheduler_maintenance_start")
                    await self._run_maintenance()
                    last_maintenance_run = today

                if now.hour == PROACTIVE_HOUR and last_proactive_run != today:
                    logger.info("scheduler_proactive_start")
                    await self._run_proactive_cycle()
                    last_proactive_run = today

                if (now.weekday() == WEEKLY_REPORT_DAY
                    and now.hour == WEEKLY_REPORT_HOUR
                    and last_weekly_report != today):
                    logger.info("scheduler_weekly_report_start")
                    await self._send_weekly_report()
                    last_weekly_report = today

            except Exception as e:
                logger.error(f"scheduler_error: {e}")

            await asyncio.sleep(1800)  # Check every 30 minutes

    async def _run_daily_learning(self):
        """Run daily learning for all active channels."""
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT c.id, c.team_id, c.use_case
                    FROM channels c
                    WHERE c.status = 'active'
                      AND c.onboarding_status = 'complete'
                """)
            )
            channels = result.fetchall()

        if not channels:
            channels = [type("Ch", (), {"id": None, "team_id": DEFAULT_TEAM_ID, "use_case": "helpdesk"})()]

        for channel in channels:
            try:
                from pipeline.orchestrator import PipelineOrchestrator

                orchestrator = PipelineOrchestrator(
                    team_id=str(channel.team_id),
                    channel_id=str(channel.id) if channel.id else None,
                    use_case=channel.use_case if hasattr(channel, "use_case") else "helpdesk",
                )
                result = await orchestrator.run_daily_learning()
                logger.info(f"daily_learning_complete channel={channel.id} result={result.get('status')}")
            except Exception as e:
                logger.error(f"daily_learning_failed channel={channel.id}: {e}")

    async def _send_weekly_report(self):
        """Generate and post weekly learning report to buddy channels."""
        try:
            from sqlalchemy import text

            async with async_session_factory() as session:
                report = await session.execute(
                    text("""
                        SELECT
                            COUNT(*) FILTER (WHERE event_type = 'question_answered') as questions,
                            COUNT(*) FILTER (WHERE event_type = 'knowledge_created') as knowledge_created,
                            COUNT(*) FILTER (WHERE event_type = 'correction_received') as corrections,
                            COUNT(*) FILTER (WHERE event_type = 'escalated') as escalations
                        FROM usage_events
                        WHERE team_id = :team_id
                          AND created_at > NOW() - INTERVAL '7 days'
                    """),
                    {"team_id": DEFAULT_TEAM_ID},
                )
                row = report.fetchone()

                stats = await session.execute(
                    text("""
                        SELECT COUNT(*) as total_nodes, AVG(importance_score) as avg_importance
                        FROM knowledge_nodes
                        WHERE team_id = :team_id
                    """),
                    {"team_id": DEFAULT_TEAM_ID},
                )
                stats_row = stats.fetchone()

            report_data = {
                "questions_answered": row.questions if row else 0,
                "knowledge_created": row.knowledge_created if row else 0,
                "corrections": row.corrections if row else 0,
                "escalations": row.escalations if row else 0,
                "total_nodes": stats_row.total_nodes if stats_row else 0,
                "avg_importance": float(stats_row.avg_importance) if stats_row and stats_row.avg_importance else 0,
            }

            logger.info(f"weekly_report_generated: {report_data}")

        except Exception as e:
            logger.error(f"weekly_report_failed: {e}")

    async def _run_integration_sync(self):
        """Sync all connected integrations (GitHub, Confluence, Notion, etc.)."""
        try:
            from connectors.manager import ConnectorManager

            manager = ConnectorManager(team_id=DEFAULT_TEAM_ID)
            results = await manager.sync_all()
            logger.info(f"integration_sync_complete results={results}")
        except Exception as e:
            logger.error(f"integration_sync_failed: {e}")

    async def _run_maintenance(self):
        """Run maintenance for the default team."""
        try:
            from pipeline.orchestrator import PipelineOrchestrator

            orchestrator = PipelineOrchestrator(team_id=DEFAULT_TEAM_ID)
            result = await orchestrator.run_maintenance()
            logger.info(f"maintenance_complete result={result.get('status')}")
        except Exception as e:
            logger.error(f"maintenance_failed: {e}")

    async def _run_proactive_cycle(self):
        """Run proactive checks: digest, stale alerts, follow-up reminders."""
        try:
            from agents.proactive import run_proactive_cycle

            # Get staleness config from use case
            staleness_days = 30
            try:
                from sqlalchemy import text
                async with async_session_factory() as session:
                    result = await session.execute(
                        text("""
                            SELECT use_case FROM channels
                            WHERE team_id = :team_id AND status = 'active'
                            LIMIT 1
                        """),
                        {"team_id": DEFAULT_TEAM_ID},
                    )
                    row = result.fetchone()
                    if row:
                        from config_client import get_use_case_config
                        uc = get_use_case_config(row.use_case)
                        staleness_days = uc.get("staleness_days", 30) if uc else 30
            except Exception:
                pass

            alerts = await run_proactive_cycle(
                team_id=DEFAULT_TEAM_ID,
                staleness_days=staleness_days,
            )

            # Post alerts via Slack if bot token is available
            import os
            slack_token = os.environ.get("SLACK_BOT_TOKEN")
            if slack_token and alerts:
                await self._post_alerts_to_slack(alerts, slack_token)

            logger.info(f"proactive_cycle_complete alerts={len(alerts)}")
        except Exception as e:
            logger.error(f"proactive_cycle_failed: {e}")

    async def _post_alerts_to_slack(self, alerts, slack_token: str):
        """Post proactive alerts to buddy channels via Slack API."""
        import httpx
        from sqlalchemy import text

        # Find buddy channels for this team
        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT bc.external_id
                    FROM buddy_channels bc
                    JOIN channels c ON bc.channel_id = c.id
                    WHERE c.team_id = :team_id
                    LIMIT 1
                """),
                {"team_id": DEFAULT_TEAM_ID},
            )
            buddy = result.fetchone()

        if not buddy or not buddy.external_id:
            logger.info("proactive_no_buddy_channel")
            return

        buddy_channel = buddy.external_id

        async with httpx.AsyncClient(timeout=10.0) as client:
            for alert in alerts:
                try:
                    await client.post(
                        "https://slack.com/api/chat.postMessage",
                        headers={"Authorization": f"Bearer {slack_token}"},
                        json={
                            "channel": buddy_channel,
                            "text": alert.body,
                            "unfurl_links": False,
                        },
                    )
                except Exception as e:
                    logger.warning(f"proactive_slack_post_failed: {e}")


def get_use_case_config(use_case_key: str):
    """Inline config lookup to avoid circular imports."""
    configs = {
        "helpdesk": {"staleness_days": 30},
        "engineering": {"staleness_days": 90},
        "engineering_onboarding": {"staleness_days": 60},
        "chief_of_staff": {"staleness_days": 14},
    }
    return configs.get(use_case_key, {"staleness_days": 30})


scheduler = PipelineScheduler()
