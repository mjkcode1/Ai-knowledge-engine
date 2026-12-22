"""
RAPTOR tree data structures.

Ported from IncidentFox — these are the in-memory representations used
during tree building and retrieval. Final results are persisted to
PostgreSQL via the knowledge_nodes table.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


@dataclass
class Node:
    """A node in the hierarchical RAPTOR tree."""

    text: str
    index: int
    children: Set[int]
    embedding: Optional[List[float]] = None
    keywords: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    layer: int = 0

    @property
    def is_leaf(self) -> bool:
        return len(self.children) == 0


@dataclass
class Tree:
    """The full hierarchical RAPTOR tree."""

    all_nodes: Dict[int, Node]
    root_nodes: Dict[int, Node]
    leaf_nodes: Dict[int, Node]
    num_layers: int
    layer_to_nodes: Dict[int, List[Node]]

    @property
    def node_count(self) -> int:
        return len(self.all_nodes)

    def get_nodes_at_layer(self, layer: int) -> List[Node]:
        return self.layer_to_nodes.get(layer, [])

    def get_path_to_root(self, node_index: int) -> List[Node]:
        """Walk from a node up to root through parent summaries."""
        path = []
        visited = set()
        current = self.all_nodes.get(node_index)
        if not current:
            return path

        path.append(current)
        visited.add(node_index)

        for layer in range(current.layer + 1, self.num_layers + 1):
            layer_nodes = self.layer_to_nodes.get(layer, [])
            parent = None
            for candidate in layer_nodes:
                if node_index in candidate.children or (
                    current and current.index in candidate.children
                ):
                    parent = candidate
                    break
            if parent and parent.index not in visited:
                path.append(parent)
                visited.add(parent.index)
                current = parent
            else:
                break

        return path
