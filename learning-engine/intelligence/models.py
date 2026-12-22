"""
Data models for LLM-powered content analysis.

Defines structured output types for knowledge extraction,
conflict resolution, and content analysis.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class ConflictRelationship(str, Enum):
    DUPLICATE = "duplicate"
    SUPERSEDES = "supersedes"
    CONTRADICTS = "contradicts"
    COMPLEMENTS = "complements"
    UNRELATED = "unrelated"


class ConflictRecommendation(str, Enum):
    SKIP = "skip"
    REPLACE = "replace"
    MERGE = "merge"
    ADD_AS_NEW = "add_as_new"
    FLAG_REVIEW = "flag_review"


@dataclass
class ExtractedEntity:
    """An entity extracted from content by LLM analysis."""

    name: str
    entity_type: str
    description: Optional[str] = None
    aliases: List[str] = field(default_factory=list)
    confidence: float = 0.5


@dataclass
class ExtractedRelationship:
    """A relationship extracted from content by LLM analysis."""

    source: str
    target: str
    relationship_type: str
    description: Optional[str] = None
    confidence: float = 0.5


@dataclass
class ImportanceAssessment:
    """Multi-dimensional importance assessment from LLM."""

    relevance: float = 0.5
    authority: float = 0.5
    uniqueness: float = 0.5
    actionability: float = 0.5
    timeliness: float = 0.5
    overall: float = 0.5

    def to_dict(self) -> Dict[str, float]:
        return {
            "relevance": self.relevance,
            "authority": self.authority,
            "uniqueness": self.uniqueness,
            "actionability": self.actionability,
            "timeliness": self.timeliness,
            "overall": self.overall,
        }


@dataclass
class ContentAnalysisResult:
    """Combined result of content analysis."""

    knowledge_type: str = "factual"
    summary: str = ""
    entities: List[ExtractedEntity] = field(default_factory=list)
    relationships: List[ExtractedRelationship] = field(default_factory=list)
    importance: ImportanceAssessment = field(default_factory=ImportanceAssessment)
    keywords: List[str] = field(default_factory=list)
    topics: List[str] = field(default_factory=list)
    confidence: float = 0.5
    # Use-case-driven structured extractions (action items, decisions, etc.)
    # Keys are field names from the use case's structured_extractions config.
    # Values are lists of dicts matching the field's schema.
    structured: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "knowledge_type": self.knowledge_type,
            "summary": self.summary,
            "entities": [
                {"name": e.name, "type": e.entity_type, "description": e.description}
                for e in self.entities
            ],
            "relationships": [
                {"source": r.source, "target": r.target, "type": r.relationship_type}
                for r in self.relationships
            ],
            "importance": self.importance.to_dict(),
            "keywords": self.keywords,
            "topics": self.topics,
            "confidence": self.confidence,
            "structured": self.structured,
        }


@dataclass
class ConflictResolutionResult:
    """Result of comparing new knowledge against existing."""

    relationship: ConflictRelationship
    recommendation: ConflictRecommendation
    explanation: str = ""
    confidence: float = 0.5
    merged_content: Optional[str] = None
    existing_node_id: Optional[str] = None


@dataclass
class PendingKnowledgeChange:
    """A queued knowledge change awaiting human review."""

    change_id: str
    team_id: str
    new_content: str
    existing_content: Optional[str] = None
    existing_node_id: Optional[str] = None
    conflict: Optional[ConflictResolutionResult] = None
    analysis: Optional[ContentAnalysisResult] = None
    source_type: str = "slack"
    status: str = "pending"  # pending, approved, rejected
    created_at: datetime = field(default_factory=datetime.utcnow)
