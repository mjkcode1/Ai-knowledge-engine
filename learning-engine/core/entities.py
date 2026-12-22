"""
Entity types for the knowledge graph.

Generalized from IncidentFox SRE entities (services, runbooks, incidents)
to generic types suitable for any use case (helpdesk, engineering, onboarding, custom).
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class EntityType(str, Enum):
    """Generalized entity types across all use cases."""

    TOPIC = "topic"
    PROCESS = "process"
    PERSON = "person"
    TEAM = "team"
    TOOL = "tool"
    DOCUMENT = "document"
    SYSTEM = "system"
    CONCEPT = "concept"
    FAQ = "faq"
    CUSTOM = "custom"

    @classmethod
    def from_string(cls, s: str) -> "EntityType":
        mapping = {
            "topic": cls.TOPIC,
            "process": cls.PROCESS,
            "procedure": cls.PROCESS,
            "workflow": cls.PROCESS,
            "person": cls.PERSON,
            "contact": cls.PERSON,
            "expert": cls.PERSON,
            "team": cls.TEAM,
            "group": cls.TEAM,
            "tool": cls.TOOL,
            "service": cls.SYSTEM,
            "system": cls.SYSTEM,
            "application": cls.SYSTEM,
            "document": cls.DOCUMENT,
            "doc": cls.DOCUMENT,
            "concept": cls.CONCEPT,
            "faq": cls.FAQ,
            "question": cls.FAQ,
        }
        return mapping.get(s.lower().strip(), cls.CUSTOM)


class RelationshipType(str, Enum):
    """Relationship types between entities."""

    RELATED_TO = "related_to"
    DEPENDS_ON = "depends_on"
    OWNS = "owns"
    MAINTAINS = "maintains"
    EXPERT_IN = "expert_in"
    MEMBER_OF = "member_of"
    DOCUMENTS = "documents"
    REFERENCES = "references"
    SUPERSEDES = "supersedes"
    CONTRADICTS = "contradicts"
    USES = "uses"
    RESOLVES = "resolves"
    ESCALATES_TO = "escalates_to"


@dataclass
class Entity:
    """An entity in the knowledge graph."""

    entity_id: str
    entity_type: EntityType
    name: str
    display_name: Optional[str] = None
    description: Optional[str] = None
    node_ids: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)

    def __hash__(self):
        return hash(self.entity_id)

    def __eq__(self, other):
        return isinstance(other, Entity) and self.entity_id == other.entity_id

    def matches_name(self, query: str) -> bool:
        q = query.lower()
        if q in self.name.lower():
            return True
        if self.display_name and q in self.display_name.lower():
            return True
        return any(q in alias.lower() for alias in self.aliases)

    def add_alias(self, alias: str) -> None:
        if alias and alias.lower() not in [a.lower() for a in self.aliases]:
            self.aliases.append(alias)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type.value,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "node_ids": self.node_ids,
            "tags": self.tags,
            "aliases": self.aliases,
            "properties": self.properties,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Entity":
        def parse_dt(s):
            return datetime.fromisoformat(s) if s else datetime.utcnow()

        return cls(
            entity_id=data.get("entity_id", ""),
            entity_type=EntityType(data.get("entity_type", "custom")),
            name=data.get("name", ""),
            display_name=data.get("display_name"),
            description=data.get("description"),
            node_ids=data.get("node_ids", []),
            tags=data.get("tags", []),
            aliases=data.get("aliases", []),
            properties=data.get("properties", {}),
            created_at=parse_dt(data.get("created_at")),
            updated_at=parse_dt(data.get("updated_at")),
        )


@dataclass
class Relationship:
    """A directional relationship between two entities."""

    relationship_id: str
    relationship_type: RelationshipType
    source_id: str
    target_id: str
    properties: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    created_at: datetime = field(default_factory=datetime.utcnow)

    def __hash__(self):
        return hash(self.relationship_id)

    def __eq__(self, other):
        return isinstance(other, Relationship) and self.relationship_id == other.relationship_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "relationship_id": self.relationship_id,
            "relationship_type": self.relationship_type.value,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "properties": self.properties,
            "confidence": self.confidence,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Relationship":
        return cls(
            relationship_id=data.get("relationship_id", ""),
            relationship_type=RelationshipType(data.get("relationship_type", "related_to")),
            source_id=data.get("source_id", ""),
            target_id=data.get("target_id", ""),
            properties=data.get("properties", {}),
            confidence=data.get("confidence", 1.0),
        )
