"""
Unified retriever — orchestrates multi-strategy retrieval.

Combines multiple strategies, reranks results, and records
observations for continuous learning.

The main entry point for RAG queries in the learning engine.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from .reranker import (
    CohereReranker,
    CrossEncoderReranker,
    EnsembleReranker,
    ImportanceReranker,
    LLMReranker,
    RerankConfig,
    Reranker,
)
from .strategies import (
    BM25HybridStrategy,
    HybridStrategy,
    HyDEStrategy,
    MultiQueryStrategy,
    QueryAnalysis,
    QueryDecompositionStrategy,
    QueryIntent,
    RetrievalStrategy,
    RetrievedChunk,
    SemanticStrategy,
)

logger = logging.getLogger(__name__)


def _deduplicate_by_content(chunks: list) -> list:
    """Remove chunks with near-identical text content, keeping highest-scored."""
    if not chunks:
        return chunks

    seen_texts = {}
    deduped = []

    for chunk in sorted(chunks, key=lambda c: c.combined_score, reverse=True):
        normalized = chunk.text.strip().lower()[:200]
        if normalized in seen_texts:
            continue
        is_dupe = False
        for seen in seen_texts:
            if len(normalized) > 30 and len(seen) > 30:
                shorter = min(len(normalized), len(seen))
                if normalized[:shorter] == seen[:shorter]:
                    is_dupe = True
                    break
        if not is_dupe:
            seen_texts[normalized] = chunk.node_id
            deduped.append(chunk)

    return deduped


class RetrievalMode(str, Enum):
    STANDARD = "standard"
    FAST = "fast"
    THOROUGH = "thorough"


@dataclass
class RetrievalConfig:
    default_mode: RetrievalMode = RetrievalMode.STANDARD
    default_top_k: int = 10
    max_top_k: int = 50
    enable_reranking: bool = True
    timeout_seconds: float = 15.0


@dataclass
class RetrievalResult:
    query: str
    query_analysis: QueryAnalysis
    chunks: List[RetrievedChunk]
    mode: RetrievalMode
    strategies_used: List[str]
    total_candidates: int
    retrieval_time_ms: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "intent": self.query_analysis.intent.value,
            "chunks": [c.to_dict() for c in self.chunks],
            "mode": self.mode.value,
            "strategies_used": self.strategies_used,
            "total_candidates": self.total_candidates,
            "retrieval_time_ms": round(self.retrieval_time_ms, 1),
        }

    @property
    def answer_text(self) -> str:
        return "\n\n".join(c.text for c in self.chunks)

    @property
    def top_confidence(self) -> float:
        return self.chunks[0].combined_score if self.chunks else 0.0

    @property
    def sources(self) -> List[Dict[str, Any]]:
        return [
            {
                "node_id": c.node_id,
                "score": round(c.combined_score, 3),
                "text": c.text,
                "preview": c.text[:150],
                "metadata": c.metadata,
            }
            for c in self.chunks
        ]


class UnifiedRetriever:
    """
    Main retriever that orchestrates all retrieval components.

    Usage:
        retriever = UnifiedRetriever(team_id="team-123")
        result = await retriever.retrieve("How do I reset a password?")
    """

    def __init__(
        self,
        *,
        team_id: str,
        graph=None,
        config: Optional[RetrievalConfig] = None,
    ):
        self.team_id = team_id
        self.graph = graph
        self.config = config or RetrievalConfig()

        self._strategies: Dict[str, RetrievalStrategy] = {
            "semantic": SemanticStrategy(),
            "multi_query": MultiQueryStrategy(),
            "hybrid": HybridStrategy(),
            "bm25_hybrid": BM25HybridStrategy(),
            "hyde": HyDEStrategy(),
            "query_decomposition": QueryDecompositionStrategy(),
        }

        self._reranker: Reranker = ImportanceReranker()

    async def retrieve(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        mode: Optional[RetrievalMode] = None,
        use_case: str = "helpdesk",
        channel_id: Optional[str] = None,
    ) -> RetrievalResult:
        """Run multi-strategy retrieval."""
        start = datetime.utcnow()
        top_k = min(top_k or self.config.default_top_k, self.config.max_top_k)
        mode = mode or self.config.default_mode

        base_strategy = self._strategies.get("semantic")
        analysis = base_strategy.analyze_query(query)

        selected = self._select_strategies(mode, analysis)

        tasks = [
            s.retrieve(query, self.team_id, top_k * 2, graph=self.graph, channel_id=channel_id)
            for s in selected
        ]

        try:
            results = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=self.config.timeout_seconds,
            )
        except asyncio.TimeoutError:
            logger.warning("Retrieval timeout")
            results = []

        all_chunks: Dict[str, RetrievedChunk] = {}
        for result in results:
            if isinstance(result, Exception):
                logger.error(f"Strategy failed: {result}")
                continue
            for chunk in result:
                if chunk.node_id not in all_chunks or chunk.score > all_chunks[chunk.node_id].score:
                    all_chunks[chunk.node_id] = chunk

        total_candidates = len(all_chunks)
        chunks = list(all_chunks.values())

        chunks = _deduplicate_by_content(chunks)

        if self.config.enable_reranking and chunks:
            chunks = await self._reranker.rerank(chunks, query, top_k)
        else:
            chunks = sorted(chunks, key=lambda c: c.combined_score, reverse=True)[:top_k]

        elapsed = (datetime.utcnow() - start).total_seconds() * 1000

        return RetrievalResult(
            query=query,
            query_analysis=analysis,
            chunks=chunks,
            mode=mode,
            strategies_used=[s.name for s in selected],
            total_candidates=total_candidates,
            retrieval_time_ms=elapsed,
        )

    def _select_strategies(
        self, mode: RetrievalMode, analysis: QueryAnalysis
    ) -> List[RetrievalStrategy]:
        if mode == RetrievalMode.FAST:
            return [self._strategies["semantic"]]
        elif mode == RetrievalMode.THOROUGH:
            return list(self._strategies.values())
        else:
            # Standard mode: semantic + BM25 hybrid + intent-specific strategy
            strategies = [
                self._strategies["semantic"],
                self._strategies["bm25_hybrid"],
            ]
            if analysis.intent in (QueryIntent.RELATIONAL, QueryIntent.PROCEDURAL):
                strategies.append(self._strategies["hybrid"])
            if analysis.intent == QueryIntent.TROUBLESHOOTING:
                strategies.append(self._strategies["hyde"])
            if analysis.intent in (QueryIntent.COMPARATIVE, QueryIntent.TEMPORAL):
                strategies.append(self._strategies["query_decomposition"])
            return strategies
