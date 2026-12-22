"""
Reranking module for retrieval results.

Improves retrieval quality by:
- Incorporating importance and freshness signals
- Applying diversity constraints (max N from same source)
- LLM-based relevance scoring for top candidates
"""

import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from core import llm

from .strategies import RetrievedChunk

logger = logging.getLogger(__name__)


@dataclass
class RerankConfig:
    similarity_weight: float = 0.4
    importance_weight: float = 0.3
    freshness_weight: float = 0.15
    diversity_weight: float = 0.15
    min_score: float = 0.1
    freshness_decay_days: int = 90
    max_same_source: int = 3


class Reranker(ABC):
    name: str = "base"

    @abstractmethod
    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        pass


class ImportanceReranker(Reranker):
    """Reranker that combines similarity with importance and freshness."""

    name = "importance"

    def __init__(self, config: Optional[RerankConfig] = None):
        self.config = config or RerankConfig()

    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        try:
            for chunk in chunks:
                freshness = self._compute_freshness(chunk)
                chunk.score = (
                    self.config.similarity_weight * chunk.score
                    + self.config.importance_weight * chunk.importance
                    + self.config.freshness_weight * freshness
                )

            filtered = [c for c in chunks if c.score >= self.config.min_score]
            sorted_chunks = sorted(filtered, key=lambda c: c.score, reverse=True)
            return self._apply_diversity(sorted_chunks, top_k)
        except Exception as e:
            logger.warning(f"Reranker failed, returning by raw score: {e}")
            return sorted(chunks, key=lambda c: c.score, reverse=True)[:top_k]

    def _compute_freshness(self, chunk: RetrievedChunk) -> float:
        updated_at = chunk.metadata.get("updated_at")
        if not updated_at:
            return 0.5
        if isinstance(updated_at, str):
            updated_at = datetime.fromisoformat(updated_at)
        now = datetime.utcnow()
        if hasattr(updated_at, 'tzinfo') and updated_at.tzinfo is not None:
            updated_at = updated_at.replace(tzinfo=None)
        age_days = (now - updated_at).days
        if age_days <= 7:
            return 1.0
        if age_days <= 30:
            return 0.9
        if age_days <= self.config.freshness_decay_days:
            progress = (age_days - 30) / (self.config.freshness_decay_days - 30)
            return 0.8 - 0.5 * progress
        return 0.3

    def _apply_diversity(
        self, chunks: List[RetrievedChunk], top_k: int
    ) -> List[RetrievedChunk]:
        selected = []
        source_counts: Dict[str, int] = {}
        for chunk in chunks:
            if len(selected) >= top_k:
                break
            source = str(chunk.metadata.get("source_type", chunk.metadata.get("source", "unknown")))
            if source_counts.get(source, 0) >= self.config.max_same_source:
                continue
            selected.append(chunk)
            source_counts[source] = source_counts.get(source, 0) + 1
        return selected


class LLMReranker(Reranker):
    """LLM-based reranker for high-precision results on top candidates."""

    name = "llm"

    def __init__(self, max_candidates: int = 10):
        self.max_candidates = max_candidates

    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        team_id: Optional[str] = None,
        **kwargs,
    ) -> List[RetrievedChunk]:
        candidates = sorted(chunks, key=lambda c: c.score, reverse=True)[
            : self.max_candidates
        ]

        if not candidates:
            return []

        numbered = "\n".join(
            f"[{i}] {c.text[:300]}" for i, c in enumerate(candidates)
        )

        try:
            result = await llm.completion_json(
                f"Query: {query}\n\nDocuments:\n{numbered}\n\n"
                "Rank these documents by relevance to the query. "
                'Return JSON: {"ranking": [doc_index, ...]} '
                "with most relevant first.",
                system="You are a relevance ranking expert.",
                team_id=team_id,
            )
            ranking = result.get("ranking", list(range(len(candidates))))
            reranked = []
            for rank, idx in enumerate(ranking):
                if 0 <= idx < len(candidates):
                    chunk = candidates[idx]
                    chunk.score = 1.0 - (rank / len(ranking))
                    reranked.append(chunk)
            return reranked[:top_k]
        except Exception as e:
            logger.warning(f"LLM reranking failed: {e}")
            return candidates[:top_k]


class CohereReranker(Reranker):
    """
    Cohere neural reranker — the single highest-impact retrieval improvement.
    Adds ~9.3% recall on MultiHop-RAG benchmark.
    Uses rerank-english-v3.0 API.
    """

    name = "cohere"

    def __init__(self, model: str = "rerank-english-v3.0"):
        self.model = model
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import cohere
                import os
                api_key = os.environ.get("COHERE_API_KEY")
                if api_key:
                    self._client = cohere.Client(api_key)
            except ImportError:
                logger.warning("cohere package not installed")
        return self._client

    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        client = self._get_client()
        if not client:
            return chunks[:top_k]

        try:
            documents = [c.text for c in chunks]
            response = client.rerank(
                model=self.model,
                query=query,
                documents=documents,
                top_n=min(top_k, len(chunks)),
            )
            reranked = []
            for result in response.results:
                chunk = chunks[result.index]
                chunk.score = result.relevance_score
                reranked.append(chunk)
            return reranked
        except Exception as e:
            logger.warning(f"Cohere rerank failed: {e}")
            return chunks[:top_k]


class CrossEncoderReranker(Reranker):
    """
    Cross-encoder reranker using BAAI/bge-reranker-base.
    Runs locally, no external API needed. Fallback when Cohere is unavailable.
    """

    name = "cross_encoder"

    def __init__(self):
        self._model = None

    def _get_model(self):
        if self._model is None:
            try:
                from sentence_transformers import CrossEncoder
                self._model = CrossEncoder("BAAI/bge-reranker-base")
            except ImportError:
                logger.warning("sentence-transformers not installed for cross-encoder")
        return self._model

    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        model = self._get_model()
        if not model:
            return chunks[:top_k]

        import asyncio
        pairs = [(query, c.text) for c in chunks]
        scores = await asyncio.to_thread(model.predict, pairs)
        if hasattr(scores, "tolist"):
            scores = scores.tolist()

        for chunk, score in zip(chunks, scores):
            chunk.score = 0.7 * max(0.0, min(1.0, float(score))) + 0.3 * chunk.score

        return sorted(chunks, key=lambda c: c.score, reverse=True)[:top_k]


class EnsembleReranker(Reranker):
    """Ensemble multiple rerankers using reciprocal rank fusion."""

    name = "ensemble"

    def __init__(self, rerankers: Optional[List[Reranker]] = None):
        self.rerankers = rerankers or [ImportanceReranker()]

    async def rerank(
        self,
        chunks: List[RetrievedChunk],
        query: str,
        top_k: int = 10,
        **kwargs,
    ) -> List[RetrievedChunk]:
        rrf_scores: Dict[str, float] = {}
        k = 60  # RRF constant

        for reranker in self.rerankers:
            try:
                reranked = await reranker.rerank(chunks, query, len(chunks), **kwargs)
                for rank, chunk in enumerate(reranked):
                    rrf_scores[chunk.node_id] = rrf_scores.get(chunk.node_id, 0) + 1.0 / (k + rank)
            except Exception as e:
                logger.warning(f"Reranker {reranker.name} failed: {e}")

        chunk_map = {c.node_id: c for c in chunks}
        for node_id, score in rrf_scores.items():
            if node_id in chunk_map:
                chunk_map[node_id].score = score

        return sorted(chunk_map.values(), key=lambda c: c.score, reverse=True)[:top_k]
