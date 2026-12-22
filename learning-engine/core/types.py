"""
Core types for the self-learning system.

Defines knowledge classification, observation types, and importance scoring.
Ported from IncidentFox ultimate_rag/core/types.py — generalized for multi-use-case.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class KnowledgeType(str, Enum):
    """Classification of knowledge types across all use cases."""

    # How to do things
    PROCEDURAL = "procedural"  # SOPs, playbooks, workflows, how-tos

    # What things are
    FACTUAL = "factual"  # Docs, specs, product knowledge

    # How things connect
    RELATIONAL = "relational"  # Dependencies, integrations, architecture

    # What happened and when
    TEMPORAL = "temporal"  # Decisions, changes, events

    # Who knows what
    SOCIAL = "social"  # SMEs, teams, escalation paths, contacts

    # Rules and constraints
    POLICY = "policy"  # Compliance, policies, SLAs

    # Knowledge about knowledge
    META = "meta"  # Staleness, authority, confidence, gaps

    @classmethod
    def from_string(cls, s: str) -> "KnowledgeType":
        """Parse knowledge type from string, with fuzzy matching."""
        s = s.lower().strip()
        mapping = {
            "procedural": cls.PROCEDURAL,
            "process": cls.PROCEDURAL,
            "how-to": cls.PROCEDURAL,
            "faq": cls.FACTUAL,
            "factual": cls.FACTUAL,
            "documentation": cls.FACTUAL,
            "relational": cls.RELATIONAL,
            "architecture": cls.RELATIONAL,
            "dependency": cls.RELATIONAL,
            "temporal": cls.TEMPORAL,
            "decision": cls.TEMPORAL,
            "social": cls.SOCIAL,
            "contact": cls.SOCIAL,
            "team": cls.SOCIAL,
            "policy": cls.POLICY,
            "compliance": cls.POLICY,
            "meta": cls.META,
        }
        return mapping.get(s, cls.FACTUAL)

    @property
    def default_ttl_days(self) -> int:
        """Default time-to-live before requiring revalidation."""
        ttl_map = {
            self.PROCEDURAL: 90,
            self.FACTUAL: 60,
            self.RELATIONAL: 30,
            self.TEMPORAL: 365,
            self.SOCIAL: 30,
            self.POLICY: 180,
            self.META: 7,
        }
        return ttl_map.get(self, 60)


class ObservationType(str, Enum):
    """Types of observations agents can report."""

    # Success indicators
    QUERY_SUCCESS = "query_success"
    KNOWLEDGE_USED = "knowledge_used"

    # Partial success
    QUERY_PARTIAL = "query_partial"

    # Failures
    QUERY_FAILURE = "query_failure"

    # Quality issues
    OUTDATED = "outdated"
    CONTRADICTION = "contradiction"
    INCOMPLETE = "incomplete"
    UNCLEAR = "unclear"

    # Learning opportunities
    CORRECTION = "correction"
    NEW_KNOWLEDGE = "new_knowledge"

    # Proactive suggestions
    SUGGESTED_UPDATE = "suggested_update"
    SUGGESTED_LINK = "suggested_link"


@dataclass
class ImportanceWeights:
    """Weights for combining importance signals. Customizable per use case."""

    explicit: float = 0.25
    frequency: float = 0.15
    recency: float = 0.10
    authority: float = 0.15
    criticality: float = 0.15
    uniqueness: float = 0.05
    rating: float = 0.10
    outcome: float = 0.05

    def to_dict(self) -> Dict[str, float]:
        return {
            "explicit": self.explicit,
            "frequency": self.frequency,
            "recency": self.recency,
            "authority": self.authority,
            "criticality": self.criticality,
            "uniqueness": self.uniqueness,
            "rating": self.rating,
            "outcome": self.outcome,
        }

    @classmethod
    def for_helpdesk(cls) -> "ImportanceWeights":
        """Weights optimized for helpdesk — recent and frequently used knowledge matters most."""
        return cls(
            explicit=0.20,
            frequency=0.25,
            recency=0.20,
            authority=0.10,
            criticality=0.10,
            uniqueness=0.05,
            rating=0.05,
            outcome=0.05,
        )

    @classmethod
    def for_engineering(cls) -> "ImportanceWeights":
        """Weights optimized for engineering — authority and completeness matter most."""
        return cls(
            explicit=0.20,
            frequency=0.10,
            recency=0.10,
            authority=0.25,
            criticality=0.15,
            uniqueness=0.10,
            rating=0.05,
            outcome=0.05,
        )

    @classmethod
    def for_onboarding(cls) -> "ImportanceWeights":
        """Weights optimized for onboarding — curated and popular content."""
        return cls(
            explicit=0.30,
            frequency=0.20,
            recency=0.05,
            authority=0.20,
            criticality=0.05,
            uniqueness=0.05,
            rating=0.10,
            outcome=0.05,
        )


DEFAULT_IMPORTANCE_WEIGHTS = ImportanceWeights()


@dataclass
class ImportanceScore:
    """Multi-signal importance score for a knowledge node."""

    # Explicit signals (human-provided)
    explicit_priority: float = 0.5

    # Usage signals (observed behavior)
    access_count: int = 0
    last_accessed: Optional[datetime] = None
    citation_count: int = 0

    # Content signals
    authority_score: float = 0.5
    criticality_score: float = 0.5
    uniqueness_score: float = 0.5

    # Quality signals
    positive_feedback: int = 0
    negative_feedback: int = 0
    task_success_count: int = 0
    task_failure_count: int = 0

    # Freshness
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)

    def compute_final(
        self,
        weights: Optional[ImportanceWeights] = None,
        max_accesses: int = 1000,
        content_ttl_days: int = 90,
    ) -> float:
        """Compute final importance score as weighted combination."""
        if weights is None:
            weights = DEFAULT_IMPORTANCE_WEIGHTS

        w = weights.to_dict()

        # Normalize signals
        freq = min(1.0, self.access_count / max_accesses) if max_accesses > 0 else 0.0

        recency = 0.0
        if self.last_accessed:
            days_since = (datetime.utcnow() - self.last_accessed).days
            recency = max(0.0, 1.0 - (days_since / 30))

        rating = 0.5
        total_feedback = self.positive_feedback + self.negative_feedback
        if total_feedback > 0:
            rating = self.positive_feedback / total_feedback

        outcome = 0.5
        total_tasks = self.task_success_count + self.task_failure_count
        if total_tasks > 0:
            outcome = self.task_success_count / total_tasks

        signals = {
            "explicit": self.explicit_priority,
            "frequency": freq,
            "recency": recency,
            "authority": self.authority_score,
            "criticality": self.criticality_score,
            "uniqueness": self.uniqueness_score,
            "rating": rating,
            "outcome": outcome,
        }

        total_weight = sum(w.values())
        base_score = sum(signals[k] * w.get(k, 0) for k in signals)
        base_score = base_score / total_weight if total_weight > 0 else 0.5

        # Apply freshness decay
        days_since_update = (datetime.utcnow() - self.updated_at).days
        freshness = max(0.0, 1.0 - (days_since_update / content_ttl_days))
        return base_score * (0.5 + 0.5 * freshness)


@dataclass
class AgentObservation:
    """An observation from an agent about knowledge quality."""

    observation_type: ObservationType = ObservationType.QUERY_SUCCESS
    query: str = ""
    retrieved_node_ids: List[str] = field(default_factory=list)
    success_score: float = 0.5
    relevance_score: float = 0.5
    completeness_score: float = 0.5
    feedback_text: Optional[str] = None
    correction_text: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
