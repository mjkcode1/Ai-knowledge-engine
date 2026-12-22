"""
MCP Server for the Self-Learning Knowledge Engine.

Exposes the learning engine's capabilities as MCP tools, compatible with
OpenClaw, Claude Desktop, Cursor, and any MCP-compatible client.

Requires the learning engine running at LEARNING_ENGINE_URL (default: http://localhost:8002).

Run:
    python server.py              # stdio mode (for MCP clients)
    python server.py --http 8010  # HTTP mode (for testing)
"""

import os
import json
from typing import Optional

import httpx
from mcp.server.fastmcp import FastMCP

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "default")

mcp = FastMCP(
    "raptor-memory",
    description=(
        "Self-learning knowledge engine with RAPTOR trees, knowledge graphs, "
        "conflict resolution, and importance scoring. Replaces flat-file memory "
        "with structured, hierarchical knowledge that actually improves over time."
    ),
)

_client: Optional[httpx.AsyncClient] = None


async def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=LEARNING_ENGINE_URL, timeout=120.0)
    return _client


async def api_call(method: str, path: str, **kwargs) -> dict:
    client = await get_client()
    try:
        resp = await getattr(client, method)(path, **kwargs)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPStatusError as e:
        return {"success": False, "error": f"API error {e.response.status_code}: {e.response.text}"}
    except httpx.ConnectError:
        return {"success": False, "error": f"Cannot connect to learning engine at {LEARNING_ENGINE_URL}. Is it running?"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
async def learn_knowledge(
    content: str,
    source_type: str = "conversation",
    source: str = "openclaw",
) -> str:
    """Feed content to the self-learning engine. Extracts structured knowledge
    (facts, procedures, relationships, decisions), detects duplicates and conflicts,
    and builds hierarchical RAPTOR summaries. Use whenever you encounter important
    information worth remembering."""
    result = await api_call("post", "/api/v1/learn", json={
        "team_id": DEFAULT_TEAM_ID,
        "content": content,
        "source_type": source_type,
        "metadata": {"source": source},
    })
    return json.dumps(result, indent=2, default=str)


@mcp.tool()
async def query_knowledge(
    query: str,
    use_case: str = "chief_of_staff",
) -> str:
    """Ask a question against learned knowledge. Uses multi-strategy retrieval
    (semantic search + knowledge graph + RAPTOR hierarchy) to find the best answer.
    Returns grounded answers with source citations and confidence scores.
    Use before answering questions about past events, decisions, or facts."""
    result = await api_call("post", "/api/v1/query", json={
        "team_id": DEFAULT_TEAM_ID,
        "query": query,
        "use_case": use_case,
    })
    return json.dumps(result, indent=2, default=str)


@mcp.tool()
async def teach_knowledge(
    content: str,
    source: str = "user",
) -> str:
    """Explicitly teach the engine a fact, procedure, or piece of knowledge.
    Higher confidence than passive learning. The engine checks for duplicates
    and conflicts before accepting. Use when someone says 'remember this' or
    you want to store an explicit fact."""
    result = await api_call("post", "/api/v1/teach", json={
        "team_id": DEFAULT_TEAM_ID,
        "content": content,
        "source": source,
        "source_type": "manual",
    })
    return json.dumps(result, indent=2, default=str)


@mcp.tool()
async def search_knowledge(
    query: str,
    limit: int = 5,
) -> str:
    """Search the knowledge base for specific topics. Returns matching knowledge
    nodes with relevance scores. Use to check what you know about a topic
    before answering or to find related knowledge."""
    result = await api_call(
        "get",
        f"/api/v1/knowledge/search?team_id={DEFAULT_TEAM_ID}&q={query}&limit={limit}",
    )
    return json.dumps(result, indent=2, default=str)


@mcp.tool()
async def detect_correction(
    original_message: str,
    follow_up_message: str,
    thread_context: list[str] | None = None,
) -> str:
    """Detect if a follow-up message corrects previous information. If a correction
    is detected, the engine automatically updates its knowledge. Use when someone
    says 'actually...', 'that's not right', or provides updated information."""
    result = await api_call("post", "/api/v1/detect-correction", json={
        "team_id": DEFAULT_TEAM_ID,
        "original_message": original_message,
        "follow_up_message": follow_up_message,
        "thread_context": thread_context or [],
    })

    if result.get("success") and result.get("result", {}).get("is_correction"):
        correction = result["result"]
        learn_result = await api_call("post", "/api/v1/teach", json={
            "team_id": DEFAULT_TEAM_ID,
            "content": correction.get("correction_text", follow_up_message),
            "source": "correction",
            "source_type": "correction",
        })
        result["result"]["learn_result"] = learn_result.get("result")

    return json.dumps(result, indent=2, default=str)


@mcp.tool()
async def knowledge_stats() -> str:
    """Get statistics about the knowledge base: total nodes, types, average
    importance, last update time. Use to understand what the engine knows
    and how the knowledge base is growing."""
    result = await api_call("get", f"/api/v1/knowledge/stats?team_id={DEFAULT_TEAM_ID}")
    return json.dumps(result, indent=2, default=str)


if __name__ == "__main__":
    import sys

    if "--http" in sys.argv:
        idx = sys.argv.index("--http")
        port = int(sys.argv[idx + 1]) if idx + 1 < len(sys.argv) else 8010
        mcp.run(transport="sse", port=port)
    else:
        mcp.run(transport="stdio")
