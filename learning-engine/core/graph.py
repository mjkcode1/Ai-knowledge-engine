"""
Knowledge graph with entity and relationship management.

In-memory graph backed by NetworkX with persistence to the
knowledge_edges table in PostgreSQL. Supports graph traversal
for hybrid RAPTOR+Graph retrieval.

Generalized from IncidentFox SRE graph to support any use case.
"""

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx

from .entities import Entity, EntityType, Relationship, RelationshipType

logger = logging.getLogger(__name__)


class KnowledgeGraph:
    """
    In-memory knowledge graph using NetworkX.

    Entities are graph nodes, relationships are directed edges.
    Supports 2-hop entity lookup for hybrid retrieval.
    """

    def __init__(self):
        self._graph = nx.DiGraph()
        self._entities: Dict[str, Entity] = {}
        self._entities_by_name: Dict[str, Set[str]] = {}
        self.created_at = datetime.utcnow()
        self.updated_at = datetime.utcnow()

    def add_entity(self, entity: Entity) -> None:
        self._entities[entity.entity_id] = entity
        self._graph.add_node(entity.entity_id, entity=entity)

        name_key = entity.name.lower()
        self._entities_by_name.setdefault(name_key, set()).add(entity.entity_id)
        for alias in entity.aliases:
            self._entities_by_name.setdefault(alias.lower(), set()).add(entity.entity_id)

        self.updated_at = datetime.utcnow()

    def get_entity(self, entity_id: str) -> Optional[Entity]:
        return self._entities.get(entity_id)

    def find_entity(self, name: str) -> Optional[Entity]:
        """Find entity by name (case-insensitive)."""
        ids = self._entities_by_name.get(name.lower(), set())
        if ids:
            return self._entities.get(next(iter(ids)))
        for key, entity_ids in self._entities_by_name.items():
            if name.lower() in key:
                return self._entities.get(next(iter(entity_ids)))
        return None

    def find_entities(
        self,
        name: Optional[str] = None,
        entity_type: Optional[EntityType] = None,
    ) -> List[Entity]:
        candidates = list(self._entities.values())
        if entity_type:
            candidates = [e for e in candidates if e.entity_type == entity_type]
        if name:
            candidates = [e for e in candidates if e.matches_name(name)]
        return candidates

    def remove_entity(self, entity_id: str) -> bool:
        if entity_id not in self._entities:
            return False
        entity = self._entities.pop(entity_id)
        self._graph.remove_node(entity_id)
        name_key = entity.name.lower()
        if name_key in self._entities_by_name:
            self._entities_by_name[name_key].discard(entity_id)
        self.updated_at = datetime.utcnow()
        return True

    def add_relationship(self, rel: Relationship) -> None:
        self._graph.add_edge(
            rel.source_id,
            rel.target_id,
            relationship=rel,
            rel_type=rel.relationship_type,
        )
        self.updated_at = datetime.utcnow()

    def get_relationships(
        self,
        entity_id: str,
        direction: str = "both",
        rel_types: Optional[List[RelationshipType]] = None,
    ) -> List[Relationship]:
        rels = []
        if direction in ("outgoing", "both"):
            for _, target, data in self._graph.out_edges(entity_id, data=True):
                rel = data.get("relationship")
                if rel and (not rel_types or rel.relationship_type in rel_types):
                    rels.append(rel)
        if direction in ("incoming", "both"):
            for source, _, data in self._graph.in_edges(entity_id, data=True):
                rel = data.get("relationship")
                if rel and (not rel_types or rel.relationship_type in rel_types):
                    rels.append(rel)
        return rels

    def get_related_entities(
        self,
        entity_id: str,
        direction: str = "both",
        rel_types: Optional[List[RelationshipType]] = None,
    ) -> List[Entity]:
        related_ids = set()
        for rel in self.get_relationships(entity_id, direction, rel_types):
            other = rel.target_id if rel.source_id == entity_id else rel.source_id
            related_ids.add(other)
        return [self._entities[eid] for eid in related_ids if eid in self._entities]

    def traverse(
        self,
        start_entity_id: str,
        max_hops: int = 2,
        rel_types: Optional[List[RelationshipType]] = None,
        target_types: Optional[List[EntityType]] = None,
    ) -> List[Tuple[Entity, int, List[Relationship]]]:
        """BFS traversal from start entity, returning (entity, distance, path)."""
        if start_entity_id not in self._entities:
            return []

        visited = {start_entity_id}
        results = []
        queue = [(start_entity_id, 0, [])]

        while queue:
            current_id, distance, path = queue.pop(0)
            if distance > 0:
                entity = self._entities.get(current_id)
                if entity and (not target_types or entity.entity_type in target_types):
                    results.append((entity, distance, path))
            if distance >= max_hops:
                continue

            for rel in self.get_relationships(current_id, "both", rel_types):
                next_id = rel.target_id if rel.source_id == current_id else rel.source_id
                if next_id not in visited:
                    visited.add(next_id)
                    queue.append((next_id, distance + 1, path + [rel]))

        return results

    def expand_to_node_ids(
        self,
        start_entity_id: str,
        max_hops: int = 2,
    ) -> List[str]:
        """Get all knowledge node IDs reachable from an entity (for hybrid retrieval)."""
        node_ids = set()
        start = self._entities.get(start_entity_id)
        if start:
            node_ids.update(start.node_ids)

        for entity, _, _ in self.traverse(start_entity_id, max_hops):
            node_ids.update(entity.node_ids)

        return list(node_ids)

    def get_stats(self) -> Dict[str, Any]:
        type_counts = {}
        for e in self._entities.values():
            t = e.entity_type.value
            type_counts[t] = type_counts.get(t, 0) + 1

        return {
            "total_entities": len(self._entities),
            "total_relationships": self._graph.number_of_edges(),
            "entities_by_type": type_counts,
        }

    def to_dict(self) -> Dict[str, Any]:
        rels = []
        for _, _, data in self._graph.edges(data=True):
            rel = data.get("relationship")
            if rel:
                rels.append(rel.to_dict())

        return {
            "entities": [e.to_dict() for e in self._entities.values()],
            "relationships": rels,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "KnowledgeGraph":
        graph = cls()
        for e_data in data.get("entities", []):
            graph.add_entity(Entity.from_dict(e_data))
        for r_data in data.get("relationships", []):
            graph.add_relationship(Relationship.from_dict(r_data))
        return graph

    async def persist_to_db(self, team_id: str) -> None:
        """Save graph edges to the knowledge_edges table."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            for _, _, data in self._graph.edges(data=True):
                rel = data.get("relationship")
                if not rel:
                    continue
                await session.execute(
                    text("""
                        INSERT INTO knowledge_edges (id, source_id, target_id, relationship, weight)
                        VALUES (:id, :source_id, :target_id, :relationship, :weight)
                        ON CONFLICT (id) DO UPDATE SET
                            relationship = :relationship, weight = :weight
                    """),
                    {
                        "id": rel.relationship_id,
                        "source_id": rel.source_id,
                        "target_id": rel.target_id,
                        "relationship": rel.relationship_type.value,
                        "weight": rel.confidence,
                    },
                )
            await session.commit()
