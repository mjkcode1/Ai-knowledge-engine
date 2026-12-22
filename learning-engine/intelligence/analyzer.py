"""
Content analyzer using LLM for knowledge extraction.

Analyzes text content to extract knowledge type, entities,
relationships, importance, and keywords. All analysis is
parameterized by use case.
"""

import logging
from typing import Any, Dict, List, Optional

from core import llm

from .models import (
    ContentAnalysisResult,
    ExtractedEntity,
    ExtractedRelationship,
    ImportanceAssessment,
)
from .prompts import content_analysis_prompt

logger = logging.getLogger(__name__)


class ContentAnalyzer:
    """
    Analyzes content to extract structured knowledge.

    Uses a single LLM call for combined analysis (knowledge type,
    entities, relationships, importance, keywords).
    """

    def __init__(self, team_id: Optional[str] = None):
        self.team_id = team_id

    async def analyze(
        self,
        content: str,
        *,
        use_case: str = "helpdesk",
        use_case_config: Optional[Dict[str, Any]] = None,
    ) -> ContentAnalysisResult:
        """
        Analyze content and extract structured knowledge.

        Returns a ContentAnalysisResult with entities, relationships,
        importance scores, and classification.
        """
        system, user = content_analysis_prompt(content, use_case, use_case_config)

        try:
            data = await llm.completion_json(user, system=system, team_id=self.team_id)
        except Exception as e:
            logger.warning(f"LLM analysis failed, using defaults: {e}")
            return ContentAnalysisResult(
                summary=content[:200],
                confidence=0.1,
            )

        entities = []
        for e in data.get("entities", []):
            entities.append(
                ExtractedEntity(
                    name=e.get("name", ""),
                    entity_type=e.get("type", "concept"),
                    description=e.get("description"),
                    confidence=float(e.get("confidence", 0.5)),
                )
            )

        relationships = []
        for r in data.get("relationships", []):
            relationships.append(
                ExtractedRelationship(
                    source=r.get("source", ""),
                    target=r.get("target", ""),
                    relationship_type=r.get("type", "related_to"),
                    confidence=float(r.get("confidence", 0.5)),
                )
            )

        imp_data = data.get("importance", {})
        importance = ImportanceAssessment(
            relevance=float(imp_data.get("relevance", 0.5)),
            authority=float(imp_data.get("authority", 0.5)),
            uniqueness=float(imp_data.get("uniqueness", 0.5)),
            actionability=float(imp_data.get("actionability", 0.5)),
            timeliness=float(imp_data.get("timeliness", 0.5)),
            overall=float(imp_data.get("overall", 0.5)),
        )

        structured = {}
        raw_structured = data.get("structured", {})
        if isinstance(raw_structured, dict):
            for field_name, items in raw_structured.items():
                if isinstance(items, list):
                    structured[field_name] = [
                        item for item in items if isinstance(item, dict)
                    ]

        return ContentAnalysisResult(
            knowledge_type=data.get("knowledge_type", "factual"),
            summary=data.get("summary", ""),
            entities=entities,
            relationships=relationships,
            importance=importance,
            keywords=data.get("keywords", []),
            topics=data.get("topics", []),
            confidence=float(data.get("confidence", 0.5)),
            structured=structured,
        )

    async def analyze_batch(
        self,
        contents: List[str],
        *,
        use_case: str = "helpdesk",
        use_case_config: Optional[Dict[str, Any]] = None,
    ) -> List[ContentAnalysisResult]:
        """Analyze multiple content items."""
        import asyncio

        tasks = [
            self.analyze(content, use_case=use_case, use_case_config=use_case_config)
            for content in contents
        ]
        return await asyncio.gather(*tasks)
