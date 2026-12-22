"""
RAPTOR tree retrieval.

Two retrieval modes:
1. Collapsed tree: search all nodes regardless of layer (pgvector similarity)
2. Layer-by-layer: start at top layer, drill down through children

For production, uses pgvector for the initial similarity search,
then tree path scoring for context enrichment.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import spatial

from core import llm

from .tree_structures import Node, Tree

logger = logging.getLogger(__name__)


def cosine_distance(a: List[float], b: List[float]) -> float:
    """Cosine distance (0 = identical, 2 = opposite)."""
    return spatial.distance.cosine(a, b)


def cosine_similarity(a: List[float], b: List[float]) -> float:
    return 1.0 - cosine_distance(a, b)


class TreeRetriever:
    """
    Retrieves relevant nodes from a RAPTOR tree.

    Supports both in-memory retrieval (for small trees) and
    pgvector-backed retrieval (for production).
    """

    def __init__(
        self,
        tree: Tree,
        *,
        top_k: int = 5,
        embedding_model: str = "text-embedding-3-small",
        team_id: Optional[str] = None,
    ):
        self.tree = tree
        self.top_k = top_k
        self.embedding_model = embedding_model
        self.team_id = team_id

    async def retrieve(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        max_tokens: int = 3500,
        collapse_tree: bool = True,
        start_layer: Optional[int] = None,
    ) -> Tuple[List[Node], str]:
        """
        Retrieve relevant nodes and return (nodes, context_text).
        """
        top_k = top_k or self.top_k
        query_embedding = await llm.embed_single(
            query, model=self.embedding_model, team_id=self.team_id
        )

        if collapse_tree:
            return self._retrieve_collapsed(query_embedding, top_k, max_tokens)
        else:
            layer = start_layer if start_layer is not None else self.tree.num_layers
            return self._retrieve_layered(query_embedding, layer, top_k)

    def _retrieve_collapsed(
        self,
        query_embedding: List[float],
        top_k: int,
        max_tokens: int,
    ) -> Tuple[List[Node], str]:
        """Search all nodes, rank by cosine similarity, respect token budget."""
        import tiktoken

        tokenizer = tiktoken.get_encoding("cl100k_base")

        nodes_with_embeddings = [
            n for n in self.tree.all_nodes.values() if n.embedding is not None
        ]
        if not nodes_with_embeddings:
            return [], ""

        embeddings = [n.embedding for n in nodes_with_embeddings]
        distances = [cosine_distance(query_embedding, emb) for emb in embeddings]
        sorted_indices = np.argsort(distances)

        selected = []
        total_tokens = 0
        for idx in sorted_indices[:top_k]:
            node = nodes_with_embeddings[idx]
            node_tokens = len(tokenizer.encode(node.text))
            if total_tokens + node_tokens > max_tokens:
                break
            selected.append(node)
            total_tokens += node_tokens

        context = "\n\n".join(" ".join(n.text.splitlines()) for n in selected)
        return selected, context

    def _retrieve_layered(
        self,
        query_embedding: List[float],
        start_layer: int,
        top_k: int,
    ) -> Tuple[List[Node], str]:
        """Top-down retrieval: start at top layer, drill into children."""
        selected = []
        current_nodes = list(self.tree.layer_to_nodes.get(start_layer, []))

        for layer in range(start_layer, -1, -1):
            if not current_nodes:
                break

            nodes_with_emb = [n for n in current_nodes if n.embedding is not None]
            if not nodes_with_emb:
                break

            embeddings = [n.embedding for n in nodes_with_emb]
            distances = [cosine_distance(query_embedding, emb) for emb in embeddings]
            sorted_indices = np.argsort(distances)[:top_k]

            best_nodes = [nodes_with_emb[i] for i in sorted_indices]
            selected.extend(best_nodes)

            if layer > 0:
                child_indices = set()
                for node in best_nodes:
                    child_indices.update(node.children)
                current_nodes = [
                    self.tree.all_nodes[idx]
                    for idx in child_indices
                    if idx in self.tree.all_nodes
                ]

        context = "\n\n".join(" ".join(n.text.splitlines()) for n in selected)
        return selected, context


async def retrieve_from_pgvector(
    query: str,
    team_id: str,
    *,
    top_k: int = 10,
    embedding_model: str = "text-embedding-3-small",
) -> List[Dict[str, Any]]:
    """
    Retrieve knowledge nodes directly from pgvector.

    This is the production retrieval path — queries the knowledge_nodes
    table using pgvector similarity search.
    """
    query_embedding = await llm.embed_single(query, model=embedding_model, team_id=team_id)

    from core.db import async_session_factory
    from sqlalchemy import text

    embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, content, metadata, importance_score, node_type, parent_id,
                       1 - (embedding <=> CAST(:embedding AS vector)) as similarity
                FROM knowledge_nodes
                WHERE team_id = :team_id
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> CAST(:embedding AS vector)
                LIMIT :limit
            """),
            {
                "embedding": embedding_str,
                "team_id": team_id,
                "limit": top_k,
            },
        )
        rows = result.fetchall()

    return [
        {
            "id": str(row.id),
            "content": row.content,
            "metadata": row.metadata,
            "importance_score": row.importance_score,
            "node_type": row.node_type,
            "parent_id": str(row.parent_id) if row.parent_id else None,
            "similarity": float(row.similarity),
        }
        for row in rows
    ]
