"""
Clustering utilities for RAPTOR tree building.

Uses UMAP for dimensionality reduction and GMM for soft clustering.
Ported from IncidentFox raptor_lib/cluster_utils.py.
"""

import logging
from typing import List, Optional

import numpy as np

logger = logging.getLogger(__name__)

RANDOM_SEED = 224


def global_cluster_embeddings(
    embeddings: np.ndarray,
    dim: int,
    n_neighbors: Optional[int] = None,
    metric: str = "cosine",
) -> np.ndarray:
    """Reduce embeddings to `dim` dimensions using UMAP (global)."""
    n = len(embeddings)
    if n <= 3:
        return embeddings[:, : min(dim, embeddings.shape[1])]

    import umap

    if n_neighbors is None:
        n_neighbors = int((n - 1) ** 0.5)
    n_neighbors = max(2, min(n_neighbors, n - 1))

    np.random.seed(RANDOM_SEED)
    return umap.UMAP(
        n_neighbors=n_neighbors, n_components=dim, metric=metric, random_state=RANDOM_SEED
    ).fit_transform(embeddings)


def local_cluster_embeddings(
    embeddings: np.ndarray,
    dim: int,
    num_neighbors: int = 10,
    metric: str = "cosine",
) -> np.ndarray:
    """Reduce embeddings to `dim` dimensions using UMAP (local cluster)."""
    n = len(embeddings)
    if n <= 3:
        return embeddings[:, : min(dim, embeddings.shape[1])]

    import umap

    actual_neighbors = max(2, min(num_neighbors, n - 1))
    np.random.seed(RANDOM_SEED)
    return umap.UMAP(
        n_neighbors=actual_neighbors, n_components=dim, metric=metric, random_state=RANDOM_SEED
    ).fit_transform(embeddings)


def get_optimal_clusters(
    embeddings: np.ndarray,
    max_clusters: int = 50,
) -> int:
    """Find optimal number of clusters via BIC on GMM."""
    from sklearn.mixture import GaussianMixture

    max_clusters = min(max_clusters, len(embeddings))
    n_clusters = np.arange(1, max_clusters)
    bics = []
    for n in n_clusters:
        gm = GaussianMixture(n_components=n, random_state=RANDOM_SEED)
        gm.fit(embeddings)
        bics.append(gm.bic(embeddings))
    return int(n_clusters[np.argmin(bics)])


def gmm_cluster(
    embeddings: np.ndarray,
    threshold: float,
    max_clusters: int = 50,
):
    """Soft cluster with GMM, returning labels where P(cluster) > threshold."""
    from sklearn.mixture import GaussianMixture

    n_clusters = get_optimal_clusters(embeddings, max_clusters=max_clusters)
    gm = GaussianMixture(n_components=n_clusters, random_state=RANDOM_SEED)
    gm.fit(embeddings)
    probs = gm.predict_proba(embeddings)
    labels = [np.where(prob > threshold)[0] for prob in probs]
    return labels, n_clusters


def perform_clustering(
    embeddings: np.ndarray,
    dim: int = 10,
    threshold: float = 0.1,
    max_clusters: int = 50,
) -> List[np.ndarray]:
    """
    Two-level clustering: global UMAP+GMM then local UMAP+GMM per global cluster.

    Returns per-point cluster labels (soft assignment).
    """
    n = len(embeddings)
    if n <= 3:
        return [np.array([0]) for _ in range(n)]

    effective_dim = max(1, min(dim, n - 2))
    reduced_global = global_cluster_embeddings(embeddings, effective_dim)
    global_clusters, n_global = gmm_cluster(reduced_global, threshold, max_clusters=max_clusters)

    all_local_clusters = [np.array([]) for _ in range(n)]
    total_clusters = 0

    for i in range(n_global):
        global_mask = np.array([i in gc for gc in global_clusters])
        global_indices = np.where(global_mask)[0]
        if len(global_indices) == 0:
            continue

        cluster_embeddings = embeddings[global_indices]

        if len(global_indices) <= dim + 1:
            local_clusters = [np.array([0]) for _ in global_indices]
            n_local = 1
        else:
            reduced_local = local_cluster_embeddings(cluster_embeddings, dim)
            local_clusters, n_local = gmm_cluster(
                reduced_local, threshold, max_clusters=max_clusters
            )

        for j in range(n_local):
            local_mask = np.array([j in lc for lc in local_clusters])
            local_subset = np.where(local_mask)[0]
            original_indices = global_indices[local_subset]
            for idx in original_indices:
                all_local_clusters[idx] = np.append(all_local_clusters[idx], j + total_clusters)

        total_clusters += n_local

    return all_local_clusters


def cluster_nodes(
    nodes: list,
    reduction_dimension: int = 10,
    threshold: float = 0.1,
    max_clusters: int = 50,
    max_length_in_cluster: int = 3500,
) -> List[list]:
    """
    Cluster Node objects using RAPTOR's global+local scheme.

    Returns list of node clusters, potentially re-splitting oversized clusters.
    """
    import tiktoken

    tokenizer = tiktoken.get_encoding("cl100k_base")

    def _total_tokens(ns):
        return sum(len(tokenizer.encode(n.text)) for n in ns)

    pending = [nodes]
    out = []
    seen = set()

    while pending:
        cur_nodes = pending.pop()
        if len(cur_nodes) <= 1 or max_length_in_cluster <= 0:
            out.append(cur_nodes)
            continue

        key = frozenset(n.index for n in cur_nodes)
        if key in seen:
            out.append(cur_nodes)
            continue
        seen.add(key)

        if _total_tokens(cur_nodes) <= max_length_in_cluster:
            out.append(cur_nodes)
            continue

        cur_nodes = sorted(cur_nodes, key=lambda n: n.index)
        embeddings = np.array([n.embedding for n in cur_nodes if n.embedding is not None])

        if len(embeddings) != len(cur_nodes) or len(embeddings) == 0:
            out.append(cur_nodes)
            continue

        labels_per_point = perform_clustering(
            embeddings, dim=reduction_dimension, threshold=threshold, max_clusters=max_clusters
        )

        try:
            all_labels = np.unique(np.concatenate(labels_per_point))
        except Exception:
            out.append(cur_nodes)
            continue

        if len(all_labels) == 0:
            out.append(cur_nodes)
            continue

        new_clusters = []
        for label in all_labels:
            idxs = [i for i, labs in enumerate(labels_per_point) if label in labs]
            if idxs:
                new_clusters.append([cur_nodes[i] for i in idxs])

        if len(new_clusters) <= 1:
            out.append(cur_nodes)
            continue

        pending.extend(new_clusters)

    return out
