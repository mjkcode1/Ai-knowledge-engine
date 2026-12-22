"""
Tree merging for combining knowledge from multiple sources.

Supports:
1. Full merge: combine all leaves, rebuild upper layers
2. Incremental merge: attach new leaves to existing clusters

Ported from IncidentFox — uses litellm for re-summarization.
"""

import copy
import logging
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from .tree_structures import Node, Tree

logger = logging.getLogger(__name__)


def cosine_similarity(a, b) -> float:
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) + 1e-12
    return float(np.dot(a, b) / denom)


async def merge_trees(
    trees: List[Tree],
    builder=None,
    rebuild_upper_layers: bool = True,
) -> Tree:
    """
    Merge multiple RAPTOR trees into a single tree.

    If rebuild_upper_layers is True, collects all leaves and rebuilds
    the hierarchy using the builder. Otherwise concatenates all layers.
    """
    if not trees:
        raise ValueError("At least one tree is required")
    if len(trees) == 1:
        return copy.deepcopy(trees[0])
    if rebuild_upper_layers and builder is None:
        raise ValueError("builder is required when rebuild_upper_layers=True")

    merged_leaves: Dict[int, Node] = {}
    merged_all: Dict[int, Node] = {}
    next_idx = 0

    for tree_i, tree in enumerate(trees):
        leaf_count = 0
        for old_idx, node in tree.leaf_nodes.items():
            new_node = Node(
                text=node.text,
                index=next_idx,
                children=set(),
                embedding=copy.deepcopy(node.embedding),
                keywords=list(node.keywords),
                metadata=copy.deepcopy(node.metadata),
                layer=0,
            )
            merged_leaves[next_idx] = new_node
            merged_all[next_idx] = new_node
            next_idx += 1
            leaf_count += 1
        logger.info(f"Tree {tree_i}: merged {leaf_count} leaves")

    logger.info(f"Total merged leaves: {len(merged_leaves)}")

    if rebuild_upper_layers:
        chunks = [n.text for n in sorted(merged_leaves.values(), key=lambda n: n.index)]
        merged_tree = await builder.build_from_chunks(chunks)
        return merged_tree
    else:
        layer_to_nodes = {0: list(merged_leaves.values())}
        root_nodes = merged_leaves
        merged_tree = Tree(
            all_nodes=merged_all,
            root_nodes=root_nodes,
            leaf_nodes=merged_leaves,
            num_layers=0,
            layer_to_nodes=layer_to_nodes,
        )
        return merged_tree


async def incremental_merge(
    base_tree: Tree,
    new_leaves: List[str],
    builder=None,
    similarity_threshold: float = 0.25,
) -> Tuple[Set[int], List[int]]:
    """
    Incrementally add new leaf nodes to an existing tree.

    For each new leaf:
    1. Embed it
    2. Find the most similar existing layer-1 parent
    3. If similarity > threshold, add to that cluster and re-summarize
    4. Otherwise, create a new parent cluster

    Returns (updated_parent_indices, created_parent_indices).
    """
    if builder is None:
        raise ValueError("builder is required for incremental merge")

    from core import llm

    next_idx = max(base_tree.all_nodes.keys()) + 1 if base_tree.all_nodes else 0
    new_nodes: Dict[int, Node] = {}

    embeddings = await llm.embed(new_leaves, team_id=builder.team_id)
    for text, emb in zip(new_leaves, embeddings):
        node = Node(text=text, index=next_idx, children=set(), embedding=emb, layer=0)
        new_nodes[next_idx] = node
        next_idx += 1

    if 0 not in base_tree.layer_to_nodes:
        base_tree.layer_to_nodes[0] = []
    if 1 not in base_tree.layer_to_nodes:
        base_tree.layer_to_nodes[1] = []

    for idx, node in new_nodes.items():
        base_tree.leaf_nodes[idx] = node
        base_tree.all_nodes[idx] = node
        base_tree.layer_to_nodes[0].append(node)

    layer1_nodes = base_tree.layer_to_nodes[1]
    updated_parents: Set[int] = set()
    created_parents: List[int] = []

    for leaf_idx, leaf_node in new_nodes.items():
        best_parent = None
        best_sim = -1.0

        for parent in layer1_nodes:
            if parent.embedding is None:
                continue
            sim = cosine_similarity(leaf_node.embedding, parent.embedding)
            if sim > best_sim:
                best_sim = sim
                best_parent = parent

        if best_parent is None or best_sim < similarity_threshold:
            summary = await _summarize_for_parent(leaf_node.text, builder)
            emb = await llm.embed_single(summary, team_id=builder.team_id)
            parent_idx = max(base_tree.all_nodes.keys()) + 1
            new_parent = Node(
                text=summary, index=parent_idx, children={leaf_idx},
                embedding=emb, layer=1,
            )
            base_tree.all_nodes[parent_idx] = new_parent
            base_tree.layer_to_nodes[1].append(new_parent)
            layer1_nodes.append(new_parent)
            created_parents.append(parent_idx)
        else:
            best_parent.children.add(leaf_idx)
            updated_parents.add(best_parent.index)

            child_texts = []
            for child_idx in sorted(best_parent.children):
                child = base_tree.all_nodes.get(child_idx)
                if child:
                    child_texts.append(child.text)
            context = "\n\n".join(child_texts)
            summary = await _summarize_for_parent(context, builder)
            emb = await llm.embed_single(summary, team_id=builder.team_id)
            best_parent.text = summary
            best_parent.embedding = emb

    logger.info(
        f"Incremental merge: {len(updated_parents)} updated, "
        f"{len(created_parents)} created from {len(new_nodes)} new leaves"
    )

    return updated_parents, created_parents


async def _summarize_for_parent(context: str, builder) -> str:
    from . import summarization

    return await summarization.summarize(
        context,
        max_tokens=builder.summarization_length,
        layer=1,
        team_id=builder.team_id,
    )
