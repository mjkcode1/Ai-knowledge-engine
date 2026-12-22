"""
RAPTOR tree building pipeline.

Takes existing flat knowledge nodes and builds a hierarchical
RAPTOR tree: leaves → cluster summaries → root.

This creates the parent→child relationships that enable
multi-level abstraction retrieval and tree visualization.
"""

import json
import logging
import uuid
from typing import Any, Dict, List

from core import llm
from core.db import async_session_factory

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"


async def build_tree_from_nodes(
    team_id: str = DEFAULT_TEAM_ID,
    max_leaves: int = 50,
) -> Dict[str, Any]:
    """
    Build a RAPTOR tree from existing leaf nodes in the DB.

    1. Fetch all leaf nodes with embeddings
    2. Cluster them (UMAP + GMM)
    3. Summarize each cluster → create parent (summary) nodes
    4. Recurse until top layer is small enough
    5. Save hierarchy back to DB with parent_id references
    """
    from sqlalchemy import text

    # 1. Fetch leaf nodes
    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, content, embedding, importance_score, metadata
                FROM knowledge_nodes
                WHERE team_id = :team_id
                  AND node_type = 'leaf'
                  AND embedding IS NOT NULL
                ORDER BY importance_score DESC
                LIMIT :limit
            """),
            {"team_id": team_id, "limit": max_leaves},
        )
        rows = result.fetchall()

    if len(rows) < 3:
        return {"status": "skipped", "reason": f"Only {len(rows)} leaves (need 3+)"}

    # Limit to prevent OOM in clustering
    if len(rows) > max_leaves:
        rows = rows[:max_leaves]

    logger.info(f"Building RAPTOR tree from {len(rows)} leaf nodes")

    # 2. Cluster leaves using k-means (lighter than UMAP+GMM)
    import numpy as np
    from sklearn.cluster import KMeans

    leaf_ids = [str(row.id) for row in rows]
    leaf_texts = [row.content[:500] for row in rows]

    # Convert pgvector embeddings to uniform numpy arrays
    leaf_embeddings = []
    for row in rows:
        emb = row.embedding
        if emb is None:
            continue
        if isinstance(emb, str):
            emb = json.loads(emb.replace("'", '"'))
        if isinstance(emb, (list, tuple)):
            leaf_embeddings.append([float(x) for x in emb])
        elif hasattr(emb, "tolist"):
            leaf_embeddings.append(emb.tolist())
        else:
            try:
                leaf_embeddings.append([float(x) for x in emb])
            except (TypeError, ValueError):
                continue

    if len(leaf_embeddings) != len(rows):
        return {"status": "error", "reason": "Some nodes missing embeddings"}

    n = len(rows)
    n_clusters = max(3, min(n // 5, 15))

    try:
        emb_array = np.array(leaf_embeddings, dtype=np.float32)
        if emb_array.ndim != 2:
            return {"status": "error", "reason": f"Bad embedding shape: {emb_array.shape}"}
        kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=3)
        labels = kmeans.fit_predict(emb_array)
    except Exception as e:
        logger.error(f"Clustering failed: {e}")
        return {"status": "error", "reason": str(e)}

    # 3. Summarize each cluster
    from raptor_lib import summarization

    clusters: Dict[int, List[int]] = {}
    for i, label in enumerate(labels):
        clusters.setdefault(int(label), []).append(i)

    summary_nodes = []
    for cluster_id, member_indices in clusters.items():
        member_texts = [leaf_texts[i][:300] for i in member_indices[:10]]
        context = "\n\n".join(member_texts)

        try:
            summary_text = await summarization.summarize(
                context, max_tokens=80, layer=1, team_id=team_id
            )
        except Exception as e:
            summary_text = f"Cluster {cluster_id}: {len(member_indices)} related knowledge items"

        summary_embedding = await llm.embed_single(summary_text, team_id=team_id)

        summary_nodes.append({
            "text": summary_text,
            "embedding": summary_embedding,
            "children_indices": member_indices,
            "cluster_id": cluster_id,
        })

    # 4. Create root node summarizing all summaries
    root_context = "\n".join(s["text"] for s in summary_nodes)
    try:
        root_text = await summarization.summarize(
            root_context, max_tokens=120, layer=2, team_id=team_id
        )
    except Exception:
        root_text = f"Knowledge base: {n} items across {n_clusters} topics"
    root_embedding = await llm.embed_single(root_text, team_id=team_id)

    # Build a simple tree structure for saving
    class SimpleTree:
        pass

    tree = SimpleTree()
    tree.num_layers = 2
    tree.leaf_nodes = {i: type("N", (), {"index": i, "text": leaf_texts[i], "children": set(), "embedding": leaf_embeddings[i]})() for i in range(n)}
    tree.layer_to_nodes = {0: list(tree.leaf_nodes.values())}

    # Create summary nodes
    next_idx = n
    layer1_nodes = []
    for sn in summary_nodes:
        node = type("N", (), {
            "index": next_idx,
            "text": sn["text"],
            "children": set(sn["children_indices"]),
            "embedding": sn["embedding"],
        })()
        layer1_nodes.append(node)
        next_idx += 1
    tree.layer_to_nodes[1] = layer1_nodes

    # Root node
    root_node = type("N", (), {
        "index": next_idx,
        "text": root_text,
        "children": set(range(n, next_idx)),
        "embedding": root_embedding,
    })()
    tree.layer_to_nodes[2] = [root_node]

    # 3. Save summary/root nodes to DB with parent_id references
    stats = {"leaves": len(rows), "summaries_created": 0, "layers": tree.num_layers}

    async with async_session_factory() as session:
        # Clear old summary nodes for this team
        await session.execute(
            text("""
                DELETE FROM knowledge_nodes
                WHERE team_id = :team_id AND node_type IN ('summary', 'root')
            """),
            {"team_id": team_id},
        )

        # Map tree indices to DB IDs
        index_to_db_id: Dict[int, str] = {}

        # Leaf nodes keep their existing DB IDs
        for i, leaf_id in enumerate(leaf_ids):
            if i in tree.leaf_nodes:
                index_to_db_id[i] = leaf_id

        # Create summary and root nodes
        for layer in range(1, tree.num_layers + 1):
            layer_nodes = tree.layer_to_nodes.get(layer, [])
            for node in layer_nodes:
                node_id = str(uuid.uuid4())
                index_to_db_id[node.index] = node_id

                node_type = "root" if layer == tree.num_layers else "summary"
                embedding_str = None
                if node.embedding:
                    embedding_str = "[" + ",".join(str(x) for x in node.embedding) + "]"

                # Find which children this node summarizes
                child_db_ids = []
                for child_idx in node.children:
                    if child_idx in index_to_db_id:
                        child_db_ids.append(index_to_db_id[child_idx])

                metadata = {
                    "knowledge_type": "summary",
                    "layer": layer,
                    "children_count": len(child_db_ids),
                    "child_ids": child_db_ids[:20],
                }

                await session.execute(
                    text("""
                        INSERT INTO knowledge_nodes
                            (id, team_id, content, embedding, metadata,
                             importance_score, node_type, source_type,
                             created_at, updated_at)
                        VALUES
                            (:id, :team_id, :content, CAST(:embedding AS vector),
                             CAST(:metadata AS jsonb),
                             :importance, :node_type, 'manual',
                             NOW(), NOW())
                    """),
                    {
                        "id": node_id,
                        "team_id": team_id,
                        "content": node.text,
                        "embedding": embedding_str,
                        "metadata": json.dumps(metadata),
                        "importance": 0.4,
                        "node_type": node_type,
                    },
                )

                stats["summaries_created"] += 1

        # Update leaf nodes with parent_id references
        for layer in range(1, tree.num_layers + 1):
            for node in tree.layer_to_nodes.get(layer, []):
                parent_db_id = index_to_db_id.get(node.index)
                if not parent_db_id:
                    continue
                for child_idx in node.children:
                    child_db_id = index_to_db_id.get(child_idx)
                    if child_db_id:
                        await session.execute(
                            text("""
                                UPDATE knowledge_nodes
                                SET parent_id = :parent_id
                                WHERE id = :id AND team_id = :team_id
                            """),
                            {
                                "parent_id": parent_db_id,
                                "id": child_db_id,
                                "team_id": team_id,
                            },
                        )

        await session.commit()

    logger.info(f"RAPTOR tree built: {stats}")
    return {"status": "built", **stats}


async def get_tree_structure(
    team_id: str = DEFAULT_TEAM_ID,
) -> Dict[str, Any]:
    """Get the tree structure for visualization."""
    from sqlalchemy import text

    async with async_session_factory() as session:
        # Get all nodes with their relationships
        result = await session.execute(
            text("""
                SELECT id, content, node_type, parent_id, importance_score,
                       metadata, created_at
                FROM knowledge_nodes
                WHERE team_id = :team_id
                ORDER BY node_type DESC, importance_score DESC
            """),
            {"team_id": team_id},
        )
        rows = result.fetchall()

    # Build node list
    nodes = []
    for row in rows:
        meta = row.metadata or {}
        layer = meta.get("layer", 0) if row.node_type != "leaf" else 0

        nodes.append({
            "id": str(row.id),
            "text": row.content[:200],
            "full_text": row.content,
            "node_type": row.node_type,
            "parent_id": str(row.parent_id) if row.parent_id else None,
            "layer": layer,
            "importance": float(row.importance_score),
            "knowledge_type": meta.get("knowledge_type", "factual"),
            "children_count": meta.get("children_count", 0),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        })

    # Stats
    type_counts = {}
    for n in nodes:
        t = n["node_type"]
        type_counts[t] = type_counts.get(t, 0) + 1

    return {
        "nodes": nodes,
        "total": len(nodes),
        "by_type": type_counts,
        "layers": max((n["layer"] for n in nodes), default=0),
    }
