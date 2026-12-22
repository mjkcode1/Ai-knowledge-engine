"""
Metadata structures for knowledge nodes.

Tracks provenance, validation status, and source information.
Ported from IncidentFox core/metadata.py.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class ValidationStatus(str, Enum):
    VALIDATED = "validated"
    PROVISIONAL = "provisional"
    NEEDS_REVIEW = "needs_review"
    STALE = "stale"
    DEPRECATED = "deprecated"
    CONTRADICTION = "contradiction"


@dataclass
class SourceInfo:
    """Where knowledge came from."""

    source_type: str
    source_url: Optional[str] = None
    source_id: Optional[str] = None
    author: Optional[str] = None
    channel_id: Optional[str] = None
    channel_name: Optional[str] = None
    message_ts: Optional[str] = None
    ingested_at: datetime = field(default_factory=datetime.utcnow)
    content_hash: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_type": self.source_type,
            "source_url": self.source_url,
            "source_id": self.source_id,
            "author": self.author,
            "channel_id": self.channel_id,
            "channel_name": self.channel_name,
            "message_ts": self.message_ts,
            "ingested_at": self.ingested_at.isoformat(),
            "content_hash": self.content_hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SourceInfo":
        return cls(
            source_type=data.get("source_type", "unknown"),
            source_url=data.get("source_url"),
            source_id=data.get("source_id"),
            author=data.get("author"),
            channel_id=data.get("channel_id"),
            channel_name=data.get("channel_name"),
            message_ts=data.get("message_ts"),
            content_hash=data.get("content_hash"),
        )


@dataclass
class NodeMetadata:
    """Comprehensive metadata for a knowledge node."""

    knowledge_type: str = "factual"
    tags: List[str] = field(default_factory=list)
    topics: List[str] = field(default_factory=list)

    source: Optional[SourceInfo] = None

    validation_status: ValidationStatus = ValidationStatus.PROVISIONAL
    confidence: float = 0.5
    completeness: float = 0.5

    entities_mentioned: List[str] = field(default_factory=list)

    citations: List[Dict[str, Any]] = field(default_factory=list)
    citation_total: int = 0

    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None

    learned_from: Optional[str] = None

    # Use-case-driven structured extractions (action_items, decisions, etc.)
    # Keyed by field name from the use case's structured_extractions config.
    structured: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

    def mark_validated(self, by: str) -> None:
        self.validation_status = ValidationStatus.VALIDATED
        self.confidence = max(self.confidence, 0.8)
        self.updated_at = datetime.utcnow()

    def mark_stale(self) -> None:
        self.validation_status = ValidationStatus.STALE
        self.updated_at = datetime.utcnow()

    def mark_deprecated(self) -> None:
        self.validation_status = ValidationStatus.DEPRECATED
        self.updated_at = datetime.utcnow()

    def is_active(self) -> bool:
        if self.validation_status == ValidationStatus.DEPRECATED:
            return False
        if self.expires_at and datetime.utcnow() > self.expires_at:
            return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "knowledge_type": self.knowledge_type,
            "tags": self.tags,
            "topics": self.topics,
            "source": self.source.to_dict() if self.source else None,
            "validation_status": self.validation_status.value,
            "confidence": self.confidence,
            "completeness": self.completeness,
            "entities_mentioned": self.entities_mentioned,
            "citations": self.citations,
            "citation_total": self.citation_total,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "learned_from": self.learned_from,
            "structured": self.structured,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NodeMetadata":
        def parse_dt(s):
            return datetime.fromisoformat(s) if s else None

        return cls(
            knowledge_type=data.get("knowledge_type", "factual"),
            tags=data.get("tags", []),
            topics=data.get("topics", []),
            source=SourceInfo.from_dict(data["source"]) if data.get("source") else None,
            validation_status=ValidationStatus(data.get("validation_status", "provisional")),
            confidence=data.get("confidence", 0.5),
            completeness=data.get("completeness", 0.5),
            entities_mentioned=data.get("entities_mentioned", []),
            citations=data.get("citations", []),
            citation_total=data.get("citation_total", 0),
            created_at=parse_dt(data.get("created_at")) or datetime.utcnow(),
            updated_at=parse_dt(data.get("updated_at")) or datetime.utcnow(),
            expires_at=parse_dt(data.get("expires_at")),
            learned_from=data.get("learned_from"),
            structured=data.get("structured", {}),
        )
