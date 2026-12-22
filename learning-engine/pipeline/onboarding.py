"""
Onboarding pipeline.

Runs when a channel is first configured:
1. Scan channel history (via Slack scanner)
2. Group messages into conversation threads
3. Extract knowledge from each thread (use-case-parameterized)
4. Build RAPTOR tree from extracted knowledge
5. Build knowledge graph from entities
6. Persist everything to database
7. Report progress and suggest first questions
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from core import llm
from core.types import KnowledgeType

logger = logging.getLogger(__name__)


class OnboardingPipeline:
    """
    Scans channel history and builds initial knowledge base.

    Reports progress at each stage for the Slack bot to relay
    to users.
    """

    def __init__(
        self,
        *,
        team_id: str,
        channel_id: Optional[str] = None,
        use_case: str = "helpdesk",
        use_case_config: Optional[Dict[str, Any]] = None,
        bot_token: Optional[str] = None,
        channel_external_id: Optional[str] = None,
    ):
        self.team_id = team_id
        self.channel_id = channel_id
        self.use_case = use_case
        self.use_case_config = use_case_config
        self.bot_token = bot_token
        self.channel_external_id = channel_external_id

    async def run(self, **kwargs) -> Dict[str, Any]:
        """Run the full onboarding pipeline."""
        stats = {
            "messages_scanned": 0,
            "threads_found": 0,
            "knowledge_extracted": 0,
            "nodes_created": 0,
            "entities_found": 0,
        }

        messages = await self._scan_history()
        stats["messages_scanned"] = len(messages)

        if not messages:
            logger.info("No messages found in channel history")
            return stats

        threads = self._group_into_threads(messages)
        stats["threads_found"] = len(threads)

        knowledge_items = await self._extract_knowledge(threads)
        stats["knowledge_extracted"] = len(knowledge_items)

        if not knowledge_items:
            return stats

        nodes_created = await self._build_knowledge_base(knowledge_items)
        stats["nodes_created"] = nodes_created

        suggested = await self._generate_suggested_questions()
        stats["suggested_questions"] = suggested

        logger.info(
            "onboarding_complete",
            team_id=self.team_id,
            stats=stats,
        )
        return stats

    async def _scan_history(self) -> List[Dict[str, Any]]:
        """Scan channel history for messages."""
        if not self.bot_token or not self.channel_external_id:
            logger.warning("No bot token or channel ID — using config service")
            try:
                from pipeline.scanners.slack_scanner import SlackScanner

                scanner = await SlackScanner.from_config(
                    self.team_id, self.channel_id
                )
                result = await scanner.scan_history(limit=1000)
                return [
                    {
                        "content": m.content,
                        "author": m.author,
                        "timestamp": m.timestamp,
                        "thread_id": m.thread_id,
                        "source_id": m.source_id,
                    }
                    for m in result.messages
                ]
            except Exception as e:
                logger.error(f"Failed to scan via config service: {e}")
                return []

        from pipeline.scanners.slack_scanner import SlackScanner

        scanner = SlackScanner(
            channel_external_id=self.channel_external_id,
            bot_token=self.bot_token,
            team_id=self.team_id,
            channel_id=self.channel_id,
        )

        all_messages = []
        async for batch in scanner.scan_stream(batch_size=200):
            all_messages.extend(
                {
                    "content": m.content,
                    "author": m.author,
                    "timestamp": m.timestamp,
                    "thread_id": m.thread_id,
                    "source_id": m.source_id,
                }
                for m in batch
            )

        return all_messages

    def _group_into_threads(self, messages: List[Dict]) -> List[str]:
        """Group messages into conversation threads for knowledge extraction."""
        threads: Dict[str, List[str]] = {}
        standalone = []

        for msg in messages:
            thread_id = msg.get("thread_id")
            content = msg.get("content", "")
            if thread_id:
                threads.setdefault(thread_id, []).append(content)
            else:
                standalone.append(content)

        result = []
        for thread_msgs in threads.values():
            result.append("\n".join(thread_msgs))

        batch_size = 5
        for i in range(0, len(standalone), batch_size):
            batch = standalone[i : i + batch_size]
            result.append("\n".join(batch))

        return result

    async def _extract_knowledge(self, threads: List[str]) -> List[Dict[str, Any]]:
        """Extract knowledge items from conversation threads."""
        from intelligence.analyzer import ContentAnalyzer

        analyzer = ContentAnalyzer(team_id=self.team_id)
        items = []

        for thread in threads:
            if len(thread.strip()) < 20:
                continue

            try:
                analysis = await analyzer.analyze(
                    thread, use_case=self.use_case, use_case_config=self.use_case_config
                )
                if analysis.confidence >= 0.3:
                    items.append({
                        "content": analysis.summary or thread[:500],
                        "knowledge_type": analysis.knowledge_type,
                        "keywords": analysis.keywords,
                        "entities": analysis.entities,
                        "confidence": analysis.confidence,
                        "source_text": thread,
                    })
            except Exception as e:
                logger.warning(f"Knowledge extraction failed for thread: {e}")

        return items

    async def _build_knowledge_base(self, items: List[Dict]) -> int:
        """Build RAPTOR tree and persist knowledge nodes."""
        from agents.teaching import TeachingInterface

        teacher = TeachingInterface(
            team_id=self.team_id,
            channel_id=self.channel_id,
            use_case=self.use_case,
            use_case_config=self.use_case_config,
            auto_approve_threshold=0.5,
        )

        created = 0
        for item in items:
            try:
                result = await teacher.teach(
                    item["content"],
                    source_type="slack",
                    metadata={"onboarding": True},
                )
                if result.status.value in ("accepted", "merged"):
                    created += 1
            except Exception as e:
                logger.warning(f"Teaching failed during onboarding: {e}")

        return created

    async def _generate_suggested_questions(self) -> List[str]:
        """Generate suggested first questions based on extracted knowledge."""
        prompt_template = None
        if self.use_case_config:
            prompt_template = self.use_case_config.get("suggested_questions_prompt")

        if not prompt_template:
            prompt_template = (
                "Based on the knowledge base for this channel, "
                "generate 3-5 questions a new person would commonly ask."
            )

        try:
            result = await llm.completion(
                prompt_template,
                system="Generate helpful questions. One per line, no numbering.",
                max_tokens=300,
                team_id=self.team_id,
            )
            questions = [
                line.strip()
                for line in result.strip().split("\n")
                if line.strip() and len(line.strip()) > 10
            ]
            return questions[:5]
        except Exception as e:
            logger.warning(f"Suggested questions generation failed: {e}")
            return []
