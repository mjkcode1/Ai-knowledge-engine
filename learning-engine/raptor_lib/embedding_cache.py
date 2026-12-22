"""
Embedding cache to reduce API costs during tree building.

Uses an in-memory LRU cache keyed by content hash. For production,
embeddings are stored in the knowledge_nodes table (pgvector column).
"""

import hashlib
from typing import Dict, List, Optional

import numpy as np


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


class EmbeddingCache:
    """
    In-memory embedding cache for a single tree-building session.

    Avoids re-embedding the same text multiple times during
    cluster → summarize → embed cycles.
    """

    def __init__(self, max_size: int = 50000):
        self._cache: Dict[str, List[float]] = {}
        self._max_size = max_size

    def get(self, text: str) -> Optional[List[float]]:
        key = _sha256(text)
        return self._cache.get(key)

    def put(self, text: str, embedding: List[float]) -> None:
        if len(self._cache) >= self._max_size:
            oldest = next(iter(self._cache))
            del self._cache[oldest]
        key = _sha256(text)
        self._cache[key] = embedding

    def get_batch(self, texts: List[str]) -> tuple[List[Optional[List[float]]], List[int]]:
        """
        Check cache for a batch of texts.

        Returns:
            (results, miss_indices) where results[i] is the cached embedding
            or None, and miss_indices lists the indices that need embedding.
        """
        results = []
        miss_indices = []
        for i, text in enumerate(texts):
            cached = self.get(text)
            results.append(cached)
            if cached is None:
                miss_indices.append(i)
        return results, miss_indices

    def put_batch(self, texts: List[str], embeddings: List[List[float]]) -> None:
        for text, emb in zip(texts, embeddings):
            self.put(text, emb)

    @property
    def size(self) -> int:
        return len(self._cache)

    def clear(self) -> None:
        self._cache.clear()
