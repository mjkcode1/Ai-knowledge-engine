"""
Retrieval strategies for multi-strategy RAG.

Each strategy provides a different approach to finding relevant knowledge:
- SemanticStrategy: pgvector cosine similarity
- GraphStrategy: Knowledge graph traversal → node expansion
- MultiQueryStrategy: LLM-expanded query variations
- HyDEStrategy: Hypothetical document embeddings
- HybridStrategy: Combines semantic + graph for best results

All strategies are use-case-aware.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from core import llm

logger = logging.getLogger(__name__)


def calibrate_confidence(raw_similarity: float) -> float:
    """
    Calibrate raw cosine similarity to human-meaningful confidence.

    text-embedding-3-small with pgvector (1 - cosine_distance):
    - Self-match: 1.0
    - Same topic, different wording: 0.3-0.6
    - Related topic: 0.15-0.3
    - Unrelated: 0.05-0.15

    A question-to-answer similarity of 0.15-0.25 is typical and indicates
    a relevant result for this embedding model.
    """
    import math

    if raw_similarity <= 0:
        return 0.0
    if raw_similarity >= 0.7:
        return 0.98

    # Shifted midpoint for text-embedding-3-small
    midpoint = 0.18
    steepness = 15.0
    x = steepness * (raw_similarity - midpoint)
    calibrated = 1.0 / (1.0 + math.exp(-x))

    return round(min(0.98, max(0.02, calibrated)), 3)


class QueryIntent(str, Enum):
    FACTUAL = "factual"
    PROCEDURAL = "procedural"
    TROUBLESHOOTING = "troubleshooting"
    EXPLORATORY = "exploratory"
    COMPARATIVE = "comparative"
    RELATIONAL = "relational"
    TEMPORAL = "temporal"


@dataclass
class QueryAnalysis:
    original_query: str
    intent: QueryIntent
    entities: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    urgency: float = 0.5

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.original_query,
            "intent": self.intent.value,
            "entities": self.entities,
            "keywords": self.keywords,
            "urgency": self.urgency,
        }


@dataclass
class RetrievedChunk:
    """A chunk retrieved by a strategy."""

    node_id: str
    text: str
    score: float
    importance: float = 0.5
    strategy: str = ""
    layer: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def combined_score(self) -> float:
        calibrated = calibrate_confidence(self.score)
        return 0.7 * calibrated + 0.3 * self.importance

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "text": self.text[:200] + "..." if len(self.text) > 200 else self.text,
            "score": round(self.score, 3),
            "importance": round(self.importance, 3),
            "combined_score": round(self.combined_score, 3),
            "strategy": self.strategy,
        }


class RetrievalStrategy(ABC):
    name: str = "base"

    @abstractmethod
    async def retrieve(
        self,
        query: str,
        team_id: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        pass

    def analyze_query(self, query: str) -> QueryAnalysis:
        """Heuristic query analysis (fast, no LLM call)."""
        q = query.lower()
        intent = QueryIntent.FACTUAL

        if any(kw in q for kw in ["how to", "how do", "steps to", "procedure"]):
            intent = QueryIntent.PROCEDURAL
        elif any(kw in q for kw in ["error", "fail", "issue", "debug", "fix", "broken"]):
            intent = QueryIntent.TROUBLESHOOTING
        elif any(kw in q for kw in ["who", "owns", "responsible", "team", "contact"]):
            intent = QueryIntent.RELATIONAL
        elif any(kw in q for kw in ["when", "last", "history", "changed"]):
            intent = QueryIntent.TEMPORAL
        elif any(kw in q for kw in ["compare", "difference", "vs"]):
            intent = QueryIntent.COMPARATIVE

        stop_words = {"how", "do", "i", "the", "a", "an", "to", "for", "in", "is",
                      "what", "why", "where", "when", "can", "could", "would", "should"}
        keywords = [w for w in q.split() if w not in stop_words and len(w) > 2]

        urgency = 0.5
        if any(kw in q for kw in ["urgent", "asap", "critical", "down", "outage"]):
            urgency = 0.9

        return QueryAnalysis(
            original_query=query, intent=intent, keywords=keywords, urgency=urgency
        )


class SemanticStrategy(RetrievalStrategy):
    """Direct pgvector cosine similarity search."""

    name = "semantic"

    def __init__(self, embedding_model: str = "text-embedding-3-small"):
        self.embedding_model = embedding_model

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        channel_id = kwargs.get("channel_id")
        query_embedding = await llm.embed_single(
            query, model=self.embedding_model, team_id=team_id
        )

        from core.db import async_session_factory
        from sqlalchemy import text

        embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

        logger.info(f"semantic_search: emb_len={len(query_embedding)} str_len={len(embedding_str)} first5={query_embedding[:3]}")

        channel_filter = ""
        params = {
            "embedding": embedding_str,
            "team_id": team_id,
            "limit": top_k,
        }
        if channel_id:
            channel_filter = "AND kn.channel_id = :channel_id"
            params["channel_id"] = channel_id

        async with async_session_factory() as session:
            result = await session.execute(
                text(f"""
                    SELECT kn.id, kn.content, kn.metadata, kn.importance_score, kn.node_type,
                           kn.created_at, kn.updated_at, kn.source_type,
                           kn.channel_id, ch.name as channel_name,
                           1 - (kn.embedding <=> CAST(:embedding AS vector)) as similarity
                    FROM knowledge_nodes kn
                    LEFT JOIN channels ch ON kn.channel_id = ch.id
                    WHERE kn.team_id = :team_id AND kn.embedding IS NOT NULL
                    {channel_filter}
                    ORDER BY kn.embedding <=> CAST(:embedding AS vector)
                    LIMIT :limit
                """),
                params,
            )
            rows = result.fetchall()

        return [
            RetrievedChunk(
                node_id=str(row.id),
                text=row.content,
                score=max(0.0, float(row.similarity)),
                importance=float(row.importance_score),
                strategy=self.name,
                metadata={
                    **(row.metadata or {}),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                    "source_type": row.source_type if hasattr(row, "source_type") else None,
                    "channel_id": str(row.channel_id) if row.channel_id else None,
                    "channel_name": row.channel_name if hasattr(row, "channel_name") else None,
                },
            )
            for row in rows
        ]


class GraphStrategy(RetrievalStrategy):
    """Knowledge graph traversal → expand to knowledge nodes."""

    name = "graph"

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        graph = kwargs.get("graph")
        if not graph:
            return []

        analysis = self.analyze_query(query)
        chunks = []

        for entity_name in analysis.entities + analysis.keywords[:3]:
            entity = graph.find_entity(entity_name)
            if not entity:
                continue

            node_ids = graph.expand_to_node_ids(entity.entity_id, max_hops=2)
            if not node_ids:
                continue

            from core.db import async_session_factory
            from sqlalchemy import text

            async with async_session_factory() as session:
                result = await session.execute(
                    text("""
                        SELECT kn.id, kn.content, kn.importance_score, kn.metadata,
                               kn.channel_id, ch.name as channel_name
                        FROM knowledge_nodes kn
                        LEFT JOIN channels ch ON kn.channel_id = ch.id
                        WHERE kn.id = ANY(:ids) AND kn.team_id = :team_id
                    """),
                    {"ids": node_ids, "team_id": team_id},
                )
                for row in result.fetchall():
                    chunks.append(
                        RetrievedChunk(
                            node_id=str(row.id),
                            text=row.content,
                            score=0.7,
                            importance=float(row.importance_score),
                            strategy=self.name,
                            metadata={
                                **(row.metadata or {}),
                                "channel_id": str(row.channel_id) if row.channel_id else None,
                                "channel_name": row.channel_name if hasattr(row, "channel_name") else None,
                            },
                        )
                    )

        return chunks[:top_k]


class MultiQueryStrategy(RetrievalStrategy):
    """Expand query into multiple perspectives using LLM, search each."""

    name = "multi_query"

    def __init__(self, num_variations: int = 3):
        self.num_variations = num_variations
        self._semantic = SemanticStrategy()

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        variations = await self._expand_query(query, team_id)

        all_chunks: Dict[str, RetrievedChunk] = {}
        for variation in variations:
            chunks = await self._semantic.retrieve(variation, team_id, top_k)
            for chunk in chunks:
                if chunk.node_id not in all_chunks or chunk.score > all_chunks[chunk.node_id].score:
                    all_chunks[chunk.node_id] = chunk

        return sorted(all_chunks.values(), key=lambda c: c.combined_score, reverse=True)[:top_k]

    async def _expand_query(self, query: str, team_id: str) -> List[str]:
        variations = [query]
        try:
            result = await llm.completion(
                f"Generate {self.num_variations} different ways to search for: {query}\n"
                "Output only the variations, one per line.",
                system="You are a search query expansion expert. Keep variations concise.",
                max_tokens=200,
                temperature=0.7,
                team_id=team_id,
            )
            for line in result.strip().split("\n"):
                line = line.strip()
                if line and len(line) > 5:
                    variations.append(line)
        except Exception as e:
            logger.warning(f"Query expansion failed: {e}")

        return variations[: self.num_variations + 1]


class HybridStrategy(RetrievalStrategy):
    """Combines semantic search + graph traversal for best results."""

    name = "hybrid"

    def __init__(self):
        self._semantic = SemanticStrategy()
        self._graph = GraphStrategy()

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        import asyncio

        semantic_task = self._semantic.retrieve(query, team_id, top_k)
        graph_task = self._graph.retrieve(query, team_id, top_k, **kwargs)

        semantic_results, graph_results = await asyncio.gather(
            semantic_task, graph_task, return_exceptions=True
        )

        all_chunks: Dict[str, RetrievedChunk] = {}

        if not isinstance(semantic_results, Exception):
            for chunk in semantic_results:
                all_chunks[chunk.node_id] = chunk

        if not isinstance(graph_results, Exception):
            for chunk in graph_results:
                if chunk.node_id in all_chunks:
                    all_chunks[chunk.node_id].score = min(
                        1.0, all_chunks[chunk.node_id].score + 0.1
                    )
                else:
                    all_chunks[chunk.node_id] = chunk

        return sorted(all_chunks.values(), key=lambda c: c.combined_score, reverse=True)[:top_k]


class HyDEStrategy(RetrievalStrategy):
    """
    Hypothetical Document Embeddings (HyDE).

    Generates a hypothetical answer document using LLM, then searches with
    its embedding. Bridges the gap between question and document embeddings.
    Ported from ultimate_rag — adds ~0.5% recall improvement.
    """

    name = "hyde"

    def __init__(self, num_hypotheses: int = 2):
        self.num_hypotheses = num_hypotheses
        self._semantic = SemanticStrategy()

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        hypotheses = await self._generate_hypotheses(query, team_id)

        all_chunks: Dict[str, RetrievedChunk] = {}

        for hypothesis in hypotheses:
            chunks = await self._semantic.retrieve(hypothesis, team_id, top_k)
            for chunk in chunks:
                if chunk.node_id not in all_chunks:
                    chunk.score *= 0.9
                    all_chunks[chunk.node_id] = chunk
                else:
                    all_chunks[chunk.node_id].score = min(
                        1.0, all_chunks[chunk.node_id].score + 0.1
                    )

        original_chunks = await self._semantic.retrieve(query, team_id, top_k)
        for chunk in original_chunks:
            if chunk.node_id not in all_chunks:
                all_chunks[chunk.node_id] = chunk

        return sorted(all_chunks.values(), key=lambda c: c.combined_score, reverse=True)[:top_k]

    async def _generate_hypotheses(self, query: str, team_id: str) -> List[str]:
        analysis = self.analyze_query(query)
        if analysis.intent == QueryIntent.PROCEDURAL:
            doc_type = "a step-by-step procedure or runbook"
        elif analysis.intent == QueryIntent.TROUBLESHOOTING:
            doc_type = "a troubleshooting guide with root causes and solutions"
        elif analysis.intent == QueryIntent.RELATIONAL:
            doc_type = "documentation about ownership, dependencies, or relationships"
        else:
            doc_type = "technical documentation or reference material"

        try:
            result = await llm.completion(
                f"Write {self.num_hypotheses} hypothetical documentation excerpts "
                f"({doc_type}) that would answer:\n\n{query}\n\n"
                "Each excerpt should be 50-100 words. Separate with ---",
                system="You are a technical documentation writer. Write as documentation, not conversation.",
                max_tokens=500,
                temperature=0.7,
                team_id=team_id,
            )
            hypotheses = [h.strip() for h in result.split("---") if h.strip() and len(h.strip()) > 20]
            if hypotheses:
                return hypotheses[:self.num_hypotheses]
        except Exception as e:
            logger.warning(f"HyDE generation failed: {e}")

        return [query]


class BM25HybridStrategy(RetrievalStrategy):
    """
    Hybrid BM25 + Dense retrieval with Reciprocal Rank Fusion.

    Combines sparse (BM25 keyword) and dense (pgvector embedding) retrieval.
    BM25 excels at exact keyword/entity matching. Dense excels at semantic similarity.
    Ported from ultimate_rag — adds ~0.6% recall improvement.
    """

    name = "bm25_hybrid"

    def __init__(self, bm25_weight: float = 0.4, dense_weight: float = 0.6):
        self.bm25_weight = bm25_weight
        self.dense_weight = dense_weight
        self._semantic = SemanticStrategy()

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        import asyncio

        channel_id = kwargs.get("channel_id")
        bm25_task = self._bm25_search(query, team_id, top_k * 2, channel_id=channel_id)
        dense_task = self._semantic.retrieve(query, team_id, top_k * 2, **kwargs)

        bm25_results, dense_results = await asyncio.gather(
            bm25_task, dense_task, return_exceptions=True
        )

        if isinstance(bm25_results, Exception):
            logger.warning(f"BM25 search failed: {bm25_results}")
            bm25_results = []
        if isinstance(dense_results, Exception):
            logger.warning(f"Dense search failed: {dense_results}")
            dense_results = []

        return self._reciprocal_rank_fusion(
            bm25_results, dense_results, top_k
        )

    async def _bm25_search(
        self, query: str, team_id: str, top_k: int, channel_id: Optional[str] = None
    ) -> List[RetrievedChunk]:
        """BM25 via PostgreSQL ts_rank (no extra dependencies needed)."""
        from core.db import async_session_factory
        from sqlalchemy import text

        words = [w for w in query.lower().split() if len(w) > 2]
        if not words:
            return []
        tsquery = " | ".join(words)

        channel_filter = ""
        params = {"tsquery": tsquery, "team_id": team_id, "limit": top_k}
        if channel_id:
            channel_filter = "AND kn.channel_id = :channel_id"
            params["channel_id"] = channel_id

        async with async_session_factory() as session:
            result = await session.execute(
                text(f"""
                    SELECT kn.id, kn.content, kn.importance_score, kn.metadata,
                           kn.channel_id, ch.name as channel_name,
                           ts_rank(to_tsvector('english', kn.content), to_tsquery('english', :tsquery)) as rank
                    FROM knowledge_nodes kn
                    LEFT JOIN channels ch ON kn.channel_id = ch.id
                    WHERE kn.team_id = :team_id
                      AND to_tsvector('english', kn.content) @@ to_tsquery('english', :tsquery)
                      {channel_filter}
                    ORDER BY rank DESC
                    LIMIT :limit
                """),
                params,
            )
            rows = result.fetchall()

        max_rank = max((float(row.rank) for row in rows), default=1.0)
        return [
            RetrievedChunk(
                node_id=str(row.id),
                text=row.content,
                score=float(row.rank) / max_rank if max_rank > 0 else 0,
                importance=float(row.importance_score),
                strategy=self.name,
                metadata={
                    **(row.metadata or {}),
                    "channel_id": str(row.channel_id) if row.channel_id else None,
                    "channel_name": row.channel_name if hasattr(row, "channel_name") else None,
                },
            )
            for row in rows
        ]

    def _reciprocal_rank_fusion(
        self,
        bm25_results: List[RetrievedChunk],
        dense_results: List[RetrievedChunk],
        top_k: int,
        k: int = 60,
    ) -> List[RetrievedChunk]:
        rrf_scores: Dict[str, float] = {}
        chunk_map: Dict[str, RetrievedChunk] = {}

        for rank, chunk in enumerate(bm25_results):
            rrf_scores[chunk.node_id] = rrf_scores.get(chunk.node_id, 0) + self.bm25_weight / (k + rank + 1)
            if chunk.node_id not in chunk_map:
                chunk_map[chunk.node_id] = chunk

        for rank, chunk in enumerate(dense_results):
            rrf_scores[chunk.node_id] = rrf_scores.get(chunk.node_id, 0) + self.dense_weight / (k + rank + 1)
            if chunk.node_id not in chunk_map:
                chunk_map[chunk.node_id] = chunk

        sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
        results = []
        for node_id in sorted_ids[:top_k]:
            chunk = chunk_map[node_id]
            chunk.score = rrf_scores[node_id]
            results.append(chunk)
        return results


class QueryDecompositionStrategy(RetrievalStrategy):
    """
    Decompose complex multi-hop queries into simpler sub-queries.

    Uses LLM to break down questions requiring multiple facts,
    retrieves for each sub-query, then merges results.
    Ported from ultimate_rag — critical for multi-hop questions.
    """

    name = "query_decomposition"

    def __init__(self):
        self._semantic = SemanticStrategy()

    async def retrieve(
        self, query: str, team_id: str, top_k: int = 10, **kwargs
    ) -> List[RetrievedChunk]:
        sub_queries = await self._decompose(query, team_id)

        all_chunks: Dict[str, RetrievedChunk] = {}
        hit_counts: Dict[str, int] = {}

        for sub_q in sub_queries:
            chunks = await self._semantic.retrieve(sub_q, team_id, top_k)
            for chunk in chunks:
                hit_counts[chunk.node_id] = hit_counts.get(chunk.node_id, 0) + 1
                if chunk.node_id not in all_chunks or chunk.score > all_chunks[chunk.node_id].score:
                    all_chunks[chunk.node_id] = chunk

        # Boost chunks found by multiple sub-queries
        for node_id, chunk in all_chunks.items():
            if hit_counts[node_id] > 1:
                chunk.score = min(1.0, chunk.score * (1.0 + 0.2 * (hit_counts[node_id] - 1)))

        return sorted(all_chunks.values(), key=lambda c: c.score, reverse=True)[:top_k]

    async def _decompose(self, query: str, team_id: str) -> List[str]:
        try:
            result = await llm.completion(
                f"Break this complex question into simpler sub-questions and entity searches.\n\n"
                f"Question: {query}\n\n"
                "Output 3-5 focused search queries, one per line. "
                "Include entity-only searches for any named entities.",
                system="Extract sub-questions and entity searches. Output only the queries, one per line.",
                max_tokens=200,
                temperature=0.3,
                team_id=team_id,
            )
            sub_queries = [line.strip() for line in result.strip().split("\n") if line.strip() and len(line.strip()) > 3]
            return [query] + sub_queries
        except Exception as e:
            logger.warning(f"Query decomposition failed: {e}")
            return [query]
