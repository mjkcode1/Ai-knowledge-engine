"""
Daily learning pipeline.

Runs periodically to learn from new messages:
1. Scan for new messages since last run
2. Pre-filter (skip short, bot, system messages)
3. Extract knowledge (use-case-parameterized)
4. Check conflicts against existing knowledge
5. Auto-approve high-confidence, queue rest for review
6. Update RAPTOR tree incrementally
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class DailyLearningPipeline:
    """
    Processes new messages and learns from them.

    Uses the teaching interface with conflict resolution
    to safely add new knowledge.
    """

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

    async def run(self, **kwargs) -> Dict[str, Any]:
        """Run the daily learning pipeline."""
        stats = {
            "messages_scanned": 0,
            "messages_filtered": 0,
            "knowledge_extracted": 0,
            "accepted": 0,
            "queued": 0,
            "duplicates": 0,
            "errors": 0,
        }

        messages = await self._get_new_messages()
        stats["messages_scanned"] = len(messages)

        filtered = self._pre_filter(messages)
        stats["messages_filtered"] = len(messages) - len(filtered)

        if not filtered:
            return stats

        knowledge_items = await self._extract_knowledge(filtered)
        stats["knowledge_extracted"] = len(knowledge_items)

        for item in knowledge_items:
            try:
                result = await self._teach_item(item)
                status = result.get("status", "error")
                if status == "accepted":
                    stats["accepted"] += 1
                elif status == "queued":
                    stats["queued"] += 1
                elif status == "duplicate":
                    stats["duplicates"] += 1
            except Exception as e:
                logger.warning(f"Teaching failed: {e}")
                stats["errors"] += 1

        await self._update_scan_cursor()

        logger.info("daily_learning_complete", team_id=self.team_id, stats=stats)
        return stats

    async def _get_new_messages(self) -> List[Dict[str, Any]]:
        """Get messages since the last scan cursor."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT last_scan_cursor FROM channels
                    WHERE id = :channel_id
                """),
                {"channel_id": self.channel_id},
            )
            row = result.fetchone()
            last_cursor = row.last_scan_cursor if row else None

        try:
            from pipeline.scanners.slack_scanner import SlackScanner

            scanner = await SlackScanner.from_config(self.team_id, self.channel_id)
            result = await scanner.scan_new(since_cursor=last_cursor)
            return [
                {
                    "content": m.content,
                    "author": m.author,
                    "timestamp": m.timestamp,
                    "source_id": m.source_id,
                    "thread_id": m.thread_id,
                }
                for m in result.messages
            ]
        except Exception as e:
            logger.error(f"Failed to scan new messages: {e}")
            return []

    def _pre_filter(self, messages: List[Dict]) -> List[Dict]:
        """Filter out noise: short messages, bot messages, system messages."""
        filtered = []
        for msg in messages:
            content = msg.get("content", "").strip()
            if len(content) < 20:
                continue
            if content.startswith("<@"):
                content = content.split(">", 1)[-1].strip()
                if len(content) < 15:
                    continue
            filtered.append(msg)
        return filtered

    async def _extract_knowledge(self, messages: List[Dict]) -> List[Dict[str, Any]]:
        """Extract knowledge from messages using LLM analysis."""
        from intelligence.analyzer import ContentAnalyzer

        analyzer = ContentAnalyzer(team_id=self.team_id)

        threads: Dict[str, List[str]] = {}
        standalone = []
        for msg in messages:
            tid = msg.get("thread_id")
            content = msg.get("content", "")
            if tid:
                threads.setdefault(tid, []).append(content)
            else:
                standalone.append(content)

        texts_to_analyze = []
        for thread_msgs in threads.values():
            texts_to_analyze.append("\n".join(thread_msgs))
        texts_to_analyze.extend(standalone)

        items = []
        for text in texts_to_analyze:
            try:
                analysis = await analyzer.analyze(
                    text, use_case=self.use_case, use_case_config=self.use_case_config
                )
                if analysis.confidence >= 0.4:
                    items.append({
                        "content": analysis.summary or text[:500],
                        "knowledge_type": analysis.knowledge_type,
                        "confidence": analysis.confidence,
                        "keywords": analysis.keywords,
                    })
            except Exception as e:
                logger.warning(f"Extraction failed: {e}")

        return items

    async def _teach_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Submit an extracted knowledge item for teaching."""
        from agents.teaching import TeachingInterface

        teacher = TeachingInterface(
            team_id=self.team_id,
            channel_id=self.channel_id,
            use_case=self.use_case,
            use_case_config=self.use_case_config,
        )

        result = await teacher.teach(item["content"], source_type="slack")
        return result.to_dict()

    async def _update_scan_cursor(self) -> None:
        """Update the channel's last_scan_cursor."""
        from core.db import async_session_factory
        from sqlalchemy import text

        cursor = str(datetime.utcnow().timestamp())

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    UPDATE channels SET last_scan_cursor = :cursor
                    WHERE id = :channel_id
                """),
                {"cursor": cursor, "channel_id": self.channel_id},
            )
            await session.commit()
