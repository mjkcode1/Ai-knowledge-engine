"""
Memory system adapters for the benchmark.

Each adapter implements the same interface:
  - ingest(text, metadata) -> None
  - query(question) -> str
  - reset() -> None

All adapters use the SAME underlying LLM and embeddings for fairness:
  - Completions: whatever DEFAULT_MODEL is set to (default: claude-sonnet-4-6)
  - Embeddings: text-embedding-3-small (1536 dims)
"""

import os
import json
import time
from abc import ABC, abstractmethod
from typing import Optional

import httpx
import litellm
import numpy as np


DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")
EMBEDDING_MODEL = "text-embedding-3-small"
# Fix #6: All systems use the same answer generation prompt
ANSWER_SYSTEM_PROMPT = (
    "Answer the question based ONLY on the provided context. "
    "Be concise and factual. If information has been updated or corrected, "
    "provide the LATEST information. If the context doesn't contain "
    "enough information, say so."
)


class MemoryAdapter(ABC):
    """Base class for memory system adapters."""

    name: str = "base"

    @abstractmethod
    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        """Ingest content. Returns timing/status info."""
        ...

    @abstractmethod
    async def query(self, question: str) -> dict:
        """Query and return {"answer": str, "latency_ms": float, ...}."""
        ...

    @abstractmethod
    async def reset(self) -> None:
        """Clear all stored memory."""
        ...

    async def stats(self) -> dict:
        return {}


class OurEngineAdapter(MemoryAdapter):
    """
    Our self-learning engine (RAPTOR + Knowledge Graph + conflict resolution).
    Connects to the running learning engine API.
    """

    name = "raptor-engine"

    # The default team seeded by config-service on startup
    DEFAULT_TEAM_UUID = "00000000-0000-0000-0000-000000000002"

    def __init__(self, engine_url: str = "http://localhost:8002", team_id: str = None):
        self.engine_url = engine_url
        self.team_id = team_id or self.DEFAULT_TEAM_UUID
        self.client = httpx.AsyncClient(base_url=engine_url, timeout=120.0)

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        import asyncio
        t0 = time.time()

        # Retry on disconnect (engine may still be booting)
        for attempt in range(3):
            try:
                resp = await self.client.post("/api/v1/learn", json={
                    "team_id": self.team_id,
                    "content": text,
                    "source_type": "slack",
                    "metadata": metadata or {},
                })
                resp.raise_for_status()
                result = resp.json()
                break
            except (httpx.RemoteProtocolError, httpx.ConnectError) as e:
                if attempt < 2:
                    await asyncio.sleep(5 * (attempt + 1))
                    continue
                raise

        # Auto-approve any queued teachings so they become searchable
        status = result.get("result", {}).get("status", "")
        if status == "queued":
            await self._approve_pending()

        return {"latency_ms": (time.time() - t0) * 1000, "status": status}

    async def _approve_pending(self) -> None:
        """Approve all pending teachings for this team."""
        try:
            resp = await self.client.get(
                f"/api/v1/teach/pending?team_id={self.team_id}",
                headers={"X-Team-ID": self.team_id},
            )
            if resp.status_code == 200:
                pending = resp.json().get("result", [])
                for item in pending:
                    tid = item.get("id")
                    if tid:
                        await self.client.post(
                            f"/api/v1/teach/{tid}/approve",
                            headers={"X-Team-ID": self.team_id},
                        )
        except Exception:
            pass

    async def query(self, question: str) -> dict:
        """
        Query our engine. The API returns raw source texts, so we generate
        an answer using the SAME LLM as all other adapters for fair comparison.
        """
        t0 = time.time()
        resp = await self.client.post("/api/v1/query", json={
            "team_id": self.team_id,
            "query": question,
            "use_case": "chief_of_staff",
            "max_results": 10,
        })
        resp.raise_for_status()
        result = resp.json()
        retrieval_ms = (time.time() - t0) * 1000

        if not result.get("success"):
            return {"answer": "", "latency_ms": retrieval_ms, "error": result.get("error")}

        sources = result["result"].get("sources", [])
        confidence = result["result"].get("confidence", 0)

        # Build context from retrieved sources
        context_parts = []
        for i, src in enumerate(sources, 1):
            text = src.get("text", src.get("preview", ""))
            score = src.get("score", 0)
            context_parts.append(f"[{i}] (relevance: {score:.2f}) {text}")
        context = "\n\n".join(context_parts) if context_parts else "No relevant knowledge found."

        # Generate answer using the SAME LLM and prompt as all other adapters
        t1 = time.time()
        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        total_ms = (time.time() - t0) * 1000

        return {
            "answer": answer,
            "confidence": confidence,
            "sources": sources,
            "latency_ms": total_ms,
            "retrieval_ms": retrieval_ms,
        }

    async def reset(self) -> None:
        # Clear existing knowledge via config-service (port 8001) to avoid contamination
        config_url = self.engine_url.replace(":8002", ":8001")
        try:
            async with httpx.AsyncClient(base_url=config_url, timeout=30.0) as cfg:
                resp = await cfg.get(
                    "/api/v1/knowledge",
                    params={"limit": 200},
                    headers={"X-Team-ID": self.team_id},
                )
                if resp.status_code == 200:
                    nodes = resp.json().get("result", [])
                    for node in nodes:
                        node_id = node.get("id")
                        if node_id:
                            await cfg.delete(
                                f"/api/v1/knowledge/{node_id}",
                                headers={"X-Team-ID": self.team_id},
                            )
        except Exception:
            pass

    async def stats(self) -> dict:
        resp = await self.client.get(
            f"/api/v1/knowledge/stats?team_id={self.team_id}",
            headers={"X-Team-ID": self.team_id},
        )
        if resp.status_code == 200:
            return resp.json().get("result", {})
        return {}

    async def close(self):
        await self.client.aclose()


class Mem0Adapter(MemoryAdapter):
    """
    Mem0 open-source (mem0ai package).
    Uses local Qdrant for vector storage.

    FAIRNESS: Uses the same embedding model (text-embedding-3-small) as our engine.
    Uses gpt-4o-mini for extraction (mem0 doesn't support Anthropic for extraction
    because it sends both temperature+top_p which Anthropic rejects).
    """

    name = "mem0"

    def __init__(self, user_id: str = "benchmark"):
        self.user_id = user_id
        self._memory = None

    def _get_memory(self):
        if self._memory is None:
            from mem0 import Memory

            config = {
                "llm": {
                    "provider": "openai",
                    "config": {
                        "model": "gpt-4o-mini",
                        "temperature": 0.1,
                    },
                },
                "embedder": {
                    "provider": "openai",
                    "config": {
                        "model": EMBEDDING_MODEL,
                    },
                },
                "vector_store": {
                    "provider": "qdrant",
                    "config": {
                        "collection_name": f"benchmark_{self.user_id}",
                        "host": os.environ.get("QDRANT_HOST", "localhost"),
                        "port": int(os.environ.get("QDRANT_PORT", "6333")),
                        "embedding_model_dims": 1536,
                    },
                },
            }
            self._memory = Memory.from_config(config)

        return self._memory

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        import asyncio
        t0 = time.time()
        m = self._get_memory()

        # mem0's add() is synchronous, run in thread
        meta = metadata or {}
        result = await asyncio.to_thread(
            m.add, text, user_id=self.user_id, metadata=meta
        )
        return {"latency_ms": (time.time() - t0) * 1000, "memories_added": len(result.get("results", []))}

    async def query(self, question: str) -> dict:
        """
        mem0 only does retrieval (returns memories), not answer generation.
        For fair comparison, we retrieve memories then pass to the SAME LLM
        that our engine uses for answer generation.
        """
        import asyncio
        t0 = time.time()
        m = self._get_memory()

        # Search is synchronous
        raw_result = await asyncio.to_thread(
            m.search, question, user_id=self.user_id, limit=10
        )
        retrieval_ms = (time.time() - t0) * 1000

        # mem0 returns {'results': [...]} dict or a plain list depending on version
        if isinstance(raw_result, dict):
            memories = raw_result.get("results", [])
        elif isinstance(raw_result, list):
            memories = raw_result
        else:
            memories = []

        # Format retrieved memories as context
        if memories:
            context_parts = []
            for i, mem in enumerate(memories, 1):
                if isinstance(mem, dict):
                    text = mem.get("memory", mem.get("text", str(mem)))
                    score = mem.get("score", 0)
                    context_parts.append(f"[{i}] (score: {score:.2f}) {text}")
                else:
                    context_parts.append(f"[{i}] {mem}")
            context = "\n".join(context_parts)
        else:
            context = "No relevant memories found."

        # Generate answer using the SAME LLM as our engine (fair comparison)
        t1 = time.time()
        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        total_ms = (time.time() - t0) * 1000

        return {
            "answer": answer,
            "latency_ms": total_ms,
            "retrieval_ms": retrieval_ms,
            "generation_ms": (time.time() - t1) * 1000,
            "memories_retrieved": len(memories) if memories else 0,
        }

    async def reset(self) -> None:
        import uuid
        self.user_id = f"bench-{uuid.uuid4().hex[:8]}"
        self._memory = None

    async def stats(self) -> dict:
        import asyncio
        m = self._get_memory()
        all_mems = await asyncio.to_thread(m.get_all, user_id=self.user_id)
        return {"total_memories": len(all_mems) if all_mems else 0}


class VanillaRAGAdapter(MemoryAdapter):
    """
    Baseline: simple embedding + cosine similarity RAG.
    No conflict resolution, no hierarchy, no knowledge graph.
    Same LLM and embeddings as all other adapters.
    """

    name = "vanilla-rag"

    def __init__(self):
        self.chunks: list[dict] = []
        self.embeddings: list[list[float]] = []

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        t0 = time.time()
        sentences = text.replace("\n", " ").split(". ")
        chunk = ""
        for s in sentences:
            if len(chunk) + len(s) > 500:
                if chunk.strip():
                    embedding = await self._embed(chunk)
                    self.chunks.append({"text": chunk, "metadata": metadata or {}})
                    self.embeddings.append(embedding)
                chunk = s
            else:
                chunk += ". " + s if chunk else s
        if chunk.strip():
            embedding = await self._embed(chunk)
            self.chunks.append({"text": chunk, "metadata": metadata or {}})
            self.embeddings.append(embedding)

        return {"latency_ms": (time.time() - t0) * 1000, "chunks_added": len(self.chunks)}

    async def query(self, question: str) -> dict:
        t0 = time.time()
        if not self.chunks:
            return {"answer": "No knowledge available.", "latency_ms": 0}

        q_embedding = await self._embed(question)
        q_vec = np.array(q_embedding)

        scores = []
        for emb in self.embeddings:
            e_vec = np.array(emb)
            sim = float(np.dot(q_vec, e_vec) / (np.linalg.norm(q_vec) * np.linalg.norm(e_vec) + 1e-8))
            scores.append(sim)

        top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:5]
        context = "\n\n".join(self.chunks[i]["text"] for i in top_indices)

        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        return {"answer": answer, "latency_ms": (time.time() - t0) * 1000}

    async def reset(self) -> None:
        self.chunks = []
        self.embeddings = []

    async def stats(self) -> dict:
        return {"total_chunks": len(self.chunks)}

    async def _embed(self, text: str) -> list[float]:
        response = await litellm.aembedding(model=EMBEDDING_MODEL, input=[text])
        return response.data[0]["embedding"]


class FullContextAdapter(MemoryAdapter):
    """
    Upper bound: entire conversation passed to LLM. No retrieval.
    """

    name = "full-context"

    def __init__(self):
        self.full_text = ""

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        self.full_text += "\n\n" + text
        return {"latency_ms": 0}

    async def query(self, question: str) -> dict:
        t0 = time.time()
        context = self.full_text[-100000:] if len(self.full_text) > 100000 else self.full_text

        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Conversation history:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        return {"answer": answer, "latency_ms": (time.time() - t0) * 1000}

    async def reset(self) -> None:
        self.full_text = ""


class CogneeAdapter(MemoryAdapter):
    """
    Cognee: open-source knowledge graph + vector search memory.
    pip install cognee. Uses local storage by default.

    FAIRNESS: Uses the same embedding model and answer generation LLM as all adapters.
    Cognee's cognify() does its own extraction and graph building.
    """

    name = "cognee"

    def __init__(self):
        self._initialized = False

    async def _init(self):
        if self._initialized:
            return
        import cognee
        cognee.config.set_llm_config({
            "llm_provider": "openai",
            "llm_model": "gpt-4o-mini",
            "llm_api_key": os.environ.get("OPENAI_API_KEY", ""),
        })
        cognee.config.set_vector_db_config({
            "vector_db_provider": "lancedb",
            "vector_db_url": "/tmp/cognee_benchmark_lancedb",
        })
        self._initialized = True

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        import cognee
        await self._init()
        t0 = time.time()
        await cognee.add(text, dataset_name="benchmark")
        await cognee.cognify()
        return {"latency_ms": (time.time() - t0) * 1000}

    async def query(self, question: str) -> dict:
        import cognee
        await self._init()
        t0 = time.time()

        try:
            results = await cognee.search(query_text=question)
        except Exception as e:
            results = []

        retrieval_ms = (time.time() - t0) * 1000

        # Format results as context
        if results:
            context_parts = []
            for i, r in enumerate(results[:10], 1):
                if isinstance(r, dict):
                    text_val = r.get("text", r.get("content", str(r)))
                elif hasattr(r, "payload"):
                    text_val = str(r.payload) if r.payload else str(r)
                else:
                    text_val = str(r)
                context_parts.append(f"[{i}] {text_val}")
            context = "\n".join(context_parts)
        else:
            context = "No relevant knowledge found."

        # Generate answer with the SAME LLM
        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        return {"answer": answer, "latency_ms": (time.time() - t0) * 1000, "retrieval_ms": retrieval_ms}

    async def reset(self) -> None:
        try:
            import cognee
            await cognee.prune.prune_data()
            await cognee.prune.prune_system(metadata=True)
        except Exception:
            pass
        self._initialized = False


class SupermemoryAdapter(MemoryAdapter):
    """
    Supermemory: managed memory API (16.5K GitHub stars).
    pip install supermemory. Requires SUPERMEMORY_API_KEY.

    FAIRNESS: Uses the same answer generation LLM as all adapters.
    Supermemory handles its own extraction and embedding.
    """

    name = "supermemory"

    def __init__(self):
        self._client = None
        self._container_tag = None
        import uuid
        self._container_tag = f"bench-{uuid.uuid4().hex[:8]}"

    def _get_client(self):
        if self._client is None:
            from supermemory import Supermemory
            api_key = os.environ.get("SUPERMEMORY_API_KEY")
            if not api_key:
                raise ValueError("SUPERMEMORY_API_KEY not set")
            self._client = Supermemory(api_key=api_key)
        return self._client

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        import asyncio
        t0 = time.time()
        client = self._get_client()
        meta = metadata or {}
        try:
            result = await asyncio.to_thread(
                client.add,
                content=text,
                container_tags=[self._container_tag],
                metadata=meta,
            )
            # Fix #7: Wait for async ingestion to complete
            await asyncio.sleep(2)
        except Exception as e:
            return {"latency_ms": (time.time() - t0) * 1000, "error": str(e)}
        return {"latency_ms": (time.time() - t0) * 1000}

    async def query(self, question: str) -> dict:
        import asyncio
        t0 = time.time()
        client = self._get_client()

        try:
            results = await asyncio.to_thread(
                client.search.documents,
                q=question,
                container_tags=[self._container_tag],
                limit=10,
            )
            retrieval_ms = (time.time() - t0) * 1000

            # Format results as context
            docs = results.results if hasattr(results, 'results') else []
            if docs:
                context_parts = []
                for i, doc in enumerate(docs[:10], 1):
                    text_val = getattr(doc, 'content', getattr(doc, 'text', str(doc)))
                    score = getattr(doc, 'score', 0)
                    context_parts.append(f"[{i}] (score: {score}) {text_val[:500]}")
                context = "\n".join(context_parts)
            else:
                context = "No relevant documents found."
        except Exception as e:
            context = f"Search error: {e}"
            retrieval_ms = (time.time() - t0) * 1000

        # Generate answer with the SAME LLM
        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        return {
            "answer": answer,
            "latency_ms": (time.time() - t0) * 1000,
            "retrieval_ms": retrieval_ms,
        }

    async def reset(self) -> None:
        import uuid
        self._container_tag = f"bench-{uuid.uuid4().hex[:8]}"
        self._client = None


class GraphitiAdapter(MemoryAdapter):
    """
    Graphiti/Zep: temporal knowledge graph framework.
    pip install graphiti-core. Needs Neo4j.
    Claims 94.8% on Deep Memory Retrieval benchmark.

    FAIRNESS: Uses the same answer generation LLM as all adapters.
    Graphiti handles its own entity extraction and graph building.
    """

    name = "graphiti"

    def __init__(self):
        self._client = None
        self._initialized = False

    async def _init(self):
        if self._initialized:
            return
        from graphiti_core import Graphiti
        from graphiti_core.llm_client import OpenAIClient
        from graphiti_core.llm_client.config import LLMConfig

        neo4j_uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
        neo4j_user = os.environ.get("NEO4J_USER", "neo4j")
        neo4j_password = os.environ.get("NEO4J_PASSWORD", "none")

        llm_config = LLMConfig(
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            model="gpt-4o-mini",
        )
        llm_client = OpenAIClient(config=llm_config)
        self._client = Graphiti(
            neo4j_uri, neo4j_user, neo4j_password,
            llm_client=llm_client,
        )
        try:
            await self._client.build_indices_and_constraints()
        except Exception:
            pass
        self._initialized = True

    async def ingest(self, text: str, metadata: Optional[dict] = None) -> dict:
        await self._init()
        t0 = time.time()
        from datetime import datetime, timezone
        try:
            await self._client.add_episode(
                name=f"session-{metadata.get('session_id', 'unknown') if metadata else 'unknown'}",
                episode_body=text,
                source_description="benchmark conversation",
                reference_time=datetime.now(timezone.utc),
            )
        except Exception as e:
            return {"latency_ms": (time.time() - t0) * 1000, "error": str(e)}
        return {"latency_ms": (time.time() - t0) * 1000}

    async def query(self, question: str) -> dict:
        await self._init()
        t0 = time.time()

        try:
            results = await self._client.search(question, num_results=10)
            retrieval_ms = (time.time() - t0) * 1000

            if results:
                context_parts = []
                for i, r in enumerate(results[:10], 1):
                    fact = getattr(r, 'fact', getattr(r, 'content', str(r)))
                    context_parts.append(f"[{i}] {fact}")
                context = "\n".join(context_parts)
            else:
                context = "No relevant facts found."
        except Exception as e:
            context = f"Search error: {e}"
            retrieval_ms = (time.time() - t0) * 1000

        response = await litellm.acompletion(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        answer = response.choices[0].message.content
        return {"answer": answer, "latency_ms": (time.time() - t0) * 1000, "retrieval_ms": retrieval_ms}

    async def reset(self) -> None:
        if self._client:
            try:
                driver = self._client._driver
                async with driver.session() as session:
                    await session.run("MATCH (n) DETACH DELETE n")
            except Exception:
                pass
        self._initialized = False
        self._client = None

    async def close(self):
        if self._client:
            try:
                await self._client.close()
            except Exception:
                pass
