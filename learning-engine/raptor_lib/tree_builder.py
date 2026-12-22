"""
RAPTOR tree builder.

Builds hierarchical summarization trees from text chunks:
1. Create leaf nodes from chunks (with embeddings)
2. Cluster leaves via UMAP + GMM
3. Summarize each cluster → create parent nodes
4. Recurse until top layer is small enough

Ported from IncidentFox — uses litellm via core/llm.py and stores
results in PostgreSQL via knowledge_nodes table.
"""

import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Set

import numpy as np
import tiktoken

from core import llm

from .cluster_utils import cluster_nodes
from .embedding_cache import EmbeddingCache
from .tree_structures import Node, Tree

logger = logging.getLogger(__name__)


def split_text(
    text: str,
    max_tokens: int = 200,
    overlap: int = 0,
) -> List[str]:
    """Split text into chunks by sentence boundaries within token budget."""
    tokenizer = tiktoken.get_encoding("cl100k_base")
    delimiters = [".", "!", "?", "\n"]
    regex_pattern = "|".join(map(re.escape, delimiters))
    sentences = re.split(regex_pattern, text)

    n_tokens = [len(tokenizer.encode(" " + s)) for s in sentences]
    chunks = []
    current_chunk = []
    current_length = 0

    for sentence, token_count in zip(sentences, n_tokens):
        if not sentence.strip():
            continue

        if current_length + token_count > max_tokens and current_chunk:
            chunks.append(" ".join(current_chunk))
            current_chunk = current_chunk[-overlap:] if overlap > 0 else []
            current_length = sum(
                len(tokenizer.encode(" " + s)) for s in current_chunk
            )

        current_chunk.append(sentence)
        current_length += token_count

    if current_chunk:
        chunks.append(" ".join(current_chunk))

    return chunks


class TreeBuilder:
    """
    Builds RAPTOR trees using litellm for summarization and embeddings.

    Usage:
        builder = TreeBuilder(team_id="team-123")
        tree = await builder.build_from_text(long_document)
        tree = await builder.build_from_chunks(["chunk1", "chunk2", ...])
    """

    def __init__(
        self,
        *,
        team_id: Optional[str] = None,
        max_tokens_per_chunk: int = 200,
        summarization_length: int = 150,
        num_layers: int = 5,
        threshold: float = 0.1,
        reduction_dimension: int = 10,
        max_length_in_cluster: int = 3500,
        target_top_nodes: int = 75,
        embedding_model: str = "text-embedding-3-small",
    ):
        self.team_id = team_id
        self.max_tokens = max_tokens_per_chunk
        self.summarization_length = summarization_length
        self.num_layers = num_layers
        self.threshold = threshold
        self.reduction_dimension = reduction_dimension
        self.max_length_in_cluster = max_length_in_cluster
        self.target_top_nodes = target_top_nodes
        self.embedding_model = embedding_model
        self._cache = EmbeddingCache()

    async def build_from_text(self, text: str) -> Tree:
        """Build a tree from raw text (splits into chunks first)."""
        chunks = split_text(text, self.max_tokens)
        logger.info(f"Split text into {len(chunks)} chunks")
        return await self.build_from_chunks(chunks)

    async def build_from_chunks(self, chunks: List[str]) -> Tree:
        """Build a RAPTOR tree from pre-chunked text."""
        if not chunks:
            raise ValueError("chunks must be non-empty")

        logger.info(f"Building tree from {len(chunks)} chunks")

        leaf_nodes = await self._create_leaf_nodes(chunks)
        layer_to_nodes = {0: list(leaf_nodes.values())}
        all_nodes = dict(leaf_nodes)

        current_level = dict(leaf_nodes)
        layer = 0

        while layer < self.num_layers:
            node_list = sorted(current_level.values(), key=lambda n: n.index)

            if len(node_list) <= self.target_top_nodes and layer > 0:
                logger.info(
                    f"Auto-depth stop: {len(node_list)} nodes <= target {self.target_top_nodes}"
                )
                break

            if len(node_list) <= self.reduction_dimension + 1:
                logger.info(f"Cannot cluster further at layer {layer}")
                break

            clusters = cluster_nodes(
                node_list,
                reduction_dimension=self.reduction_dimension,
                threshold=self.threshold,
                max_clusters=50,
                max_length_in_cluster=self.max_length_in_cluster,
            )

            logger.info(f"Layer {layer}: {len(clusters)} clusters from {len(node_list)} nodes")

            next_index = max(all_nodes.keys()) + 1
            new_level = {}

            for cluster in clusters:
                context = "\n\n".join(
                    " ".join(n.text.splitlines()) for n in cluster if n.text.strip()
                )

                from . import summarization

                summary = await summarization.summarize(
                    context,
                    max_tokens=self.summarization_length,
                    layer=layer + 1,
                    team_id=self.team_id,
                )

                embedding = await self._embed_text(summary)
                children = {n.index for n in cluster}

                parent = Node(
                    text=summary,
                    index=next_index,
                    children=children,
                    embedding=embedding,
                    layer=layer + 1,
                )

                new_level[next_index] = parent
                all_nodes[next_index] = parent
                next_index += 1

            layer_to_nodes[layer + 1] = list(new_level.values())
            current_level = new_level
            layer += 1

        actual_layers = max(layer_to_nodes.keys())
        root_nodes = {n.index: n for n in layer_to_nodes[actual_layers]}
        leaf_node_dict = {n.index: n for n in layer_to_nodes[0]}

        tree = Tree(
            all_nodes=all_nodes,
            root_nodes=root_nodes,
            leaf_nodes=leaf_node_dict,
            num_layers=actual_layers,
            layer_to_nodes=layer_to_nodes,
        )

        logger.info(
            f"Tree built: {tree.node_count} nodes, {actual_layers} layers, "
            f"{len(leaf_node_dict)} leaves, {len(root_nodes)} roots"
        )
        return tree

    async def _create_leaf_nodes(self, chunks: List[str]) -> Dict[int, Node]:
        """Create leaf nodes with embeddings for all chunks."""
        embeddings = await self._embed_batch(chunks)

        nodes = {}
        for i, (text, emb) in enumerate(zip(chunks, embeddings)):
            nodes[i] = Node(
                text=text,
                index=i,
                children=set(),
                embedding=emb,
                layer=0,
            )
        return nodes

    async def _embed_text(self, text: str) -> List[float]:
        """Embed a single text, using cache."""
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        embedding = await llm.embed_single(text, model=self.embedding_model, team_id=self.team_id)
        self._cache.put(text, embedding)
        return embedding

    async def _embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of texts, using cache for hits."""
        results, miss_indices = self._cache.get_batch(texts)

        if miss_indices:
            miss_texts = [texts[i] for i in miss_indices]
            new_embeddings = await llm.embed(
                miss_texts, model=self.embedding_model, team_id=self.team_id
            )
            for idx, emb in zip(miss_indices, new_embeddings):
                results[idx] = emb
                self._cache.put(texts[idx], emb)

        return results
