"""
Incremental updates to RAPTOR trees.

Handles the daily learning loop:
1. New messages arrive → extract knowledge → create new chunks
2. Embed new chunks
3. Find most similar existing cluster parents
4. Attach to existing or create new clusters
5. Propagate summary changes upward through tree

This is an ONLINE approximation — periodic full rebuilds correct drift.
"""

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from .tree_structures import Node, Tree

logger = logging.getLogger(__name__)


@dataclass
class IncrementalConfig:
    similarity_threshold: float = 0.25
    max_children_per_parent: int = 50
    max_summary_context_tokens: int = 12000


def _cosine_similarity(a, b) -> float:
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) + 1e-12
    return float(np.dot(a, b) / denom)


def find_best_parent(
    node: Node,
    candidates: List[Node],
    threshold: float,
) -> Tuple[Optional[Node], float]:
    """Find the most similar parent node by cosine similarity."""
    if node.embedding is None:
        return None, -1.0

    best = None
    best_sim = -1.0

    for parent in candidates:
        if parent.embedding is None:
            continue
        sim = _cosine_similarity(node.embedding, parent.embedding)
        if sim > best_sim:
            best_sim = sim
            best = parent

    if best_sim < threshold:
        return None, best_sim
    return best, best_sim


async def add_leaves_to_tree(
    tree: Tree,
    new_leaf_nodes: Dict[int, Node],
    *,
    config: Optional[IncrementalConfig] = None,
    summarize_fn=None,
    embed_fn=None,
) -> Tuple[Set[int], List[int]]:
    """
    Add new leaf nodes and propagate changes through ALL layers.

    Args:
        tree: The existing RAPTOR tree
        new_leaf_nodes: New leaf nodes to add (already embedded)
        config: Incremental update configuration
        summarize_fn: async fn(context, layer) -> summary text
        embed_fn: async fn(text) -> embedding

    Returns:
        (updated_parent_indices, created_parent_indices)
    """
    if summarize_fn is None or embed_fn is None:
        raise ValueError("summarize_fn and embed_fn are required")

    cfg = config or IncrementalConfig()

    if 0 not in tree.layer_to_nodes:
        tree.layer_to_nodes[0] = []

    for idx, node in new_leaf_nodes.items():
        tree.leaf_nodes[idx] = node
        tree.all_nodes[idx] = node
        tree.layer_to_nodes[0].append(node)

    logger.info(f"Added {len(new_leaf_nodes)} new leaf nodes")

    all_updated: Set[int] = set()
    all_created: List[int] = []

    affected_nodes = list(new_leaf_nodes.values())
    current_layer = 0

    while affected_nodes and current_layer < tree.num_layers:
        next_layer = current_layer + 1

        if next_layer not in tree.layer_to_nodes:
            tree.layer_to_nodes[next_layer] = []
            tree.num_layers = next_layer

        layer_parents = tree.layer_to_nodes[next_layer]
        next_affected = []

        for node in affected_nodes:
            best_parent, sim = find_best_parent(node, layer_parents, cfg.similarity_threshold)

            if best_parent is not None:
                best_parent.children.add(node.index)
                all_updated.add(best_parent.index)

                child_texts = _collect_child_texts(tree, best_parent, cfg)
                summary = await summarize_fn(child_texts, next_layer)
                embedding = await embed_fn(summary)
                best_parent.text = summary
                best_parent.embedding = embedding

                if best_parent not in next_affected:
                    next_affected.append(best_parent)
            else:
                parent_idx = max(tree.all_nodes.keys()) + 1
                summary = await summarize_fn(node.text, next_layer)
                embedding = await embed_fn(summary)

                new_parent = Node(
                    text=summary,
                    index=parent_idx,
                    children={node.index},
                    embedding=embedding,
                    layer=next_layer,
                )
                tree.all_nodes[parent_idx] = new_parent
                tree.layer_to_nodes[next_layer].append(new_parent)
                layer_parents.append(new_parent)
                all_created.append(parent_idx)
                next_affected.append(new_parent)

        affected_nodes = next_affected
        current_layer = next_layer

    tree.root_nodes = {n.index: n for n in tree.layer_to_nodes.get(tree.num_layers, [])}

    logger.info(
        f"Incremental update: {len(all_updated)} updated, {len(all_created)} created"
    )
    return all_updated, all_created


def _collect_child_texts(
    tree: Tree,
    parent: Node,
    cfg: IncrementalConfig,
) -> str:
    """Collect child texts for re-summarization, respecting token budget."""
    import tiktoken

    tokenizer = tiktoken.get_encoding("cl100k_base")
    parts = []
    total = 0

    for idx in sorted(parent.children)[: cfg.max_children_per_parent]:
        child = tree.all_nodes.get(idx)
        if not child:
            continue
        text = child.text.strip()
        if not text:
            continue
        toks = len(tokenizer.encode(text))
        if parts and total + toks > cfg.max_summary_context_tokens:
            break
        parts.append(text)
        total += toks

    return "\n\n".join(parts)
