"""
Agent Service — Public API

The single external API surface for the self-learning agents platform.
External systems authenticate with Bearer tokens and can:
  - Create and manage agent runs (sync, async, or streaming)
  - Query the knowledge base
  - Teach new knowledge
  - Ingest documents
  - Search and manage knowledge

Internal services (slack-bot, web-ui) can also use X-Team-ID header.
"""

import asyncio
import json
import os
import uuid
from typing import Optional

import httpx
import structlog
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from agent import AgentSession, SessionManager
from core.auth import AuthContext, authenticate, require_scope
from core.rate_limit import rate_limiter
from runs import (
    cancel_run,
    create_run,
    execute_run_agent,
    execute_run_fast,
    get_run,
    list_runs,
    stream_run,
    _should_use_fast_mode,
)

logger = structlog.get_logger(__name__)

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
CONFIG_SERVICE_URL = os.environ.get("CONFIG_SERVICE_URL", "http://localhost:8001")

app = FastAPI(
    title="Self-Learning Agents API",
    description=(
        "Public API for the self-learning agents platform. "
        "Create agent runs, query knowledge, teach facts, and ingest documents. "
        "Authenticate with `Authorization: Bearer sla_xxx`."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

session_manager = SessionManager()


# =============================================================================
# Request/Response Models
# =============================================================================


class RunCreateRequest(BaseModel):
    """Create an agent run."""
    prompt: str = Field(..., description="The question or task for the agent")
    mode: str = Field(
        "auto",
        description="Execution mode: 'fast' (RAG only, ~2s), 'agent' (full agentic loop, ~30-60s), 'auto' (service decides)",
    )
    use_case: str = Field("helpdesk", description="Agent persona: helpdesk, engineering, engineering_onboarding, chief_of_staff")
    stream: bool = Field(False, description="If true, response is SSE event stream")
    metadata: dict = Field(default_factory=dict, description="Arbitrary metadata attached to the run")


class ChatRequest(BaseModel):
    """Interactive chat (legacy endpoint, kept for backward compatibility)."""
    team_id: str
    channel_id: Optional[str] = None
    message: str
    use_case: str = "helpdesk"
    conversation_history: list = []
    thread_id: Optional[str] = None
    stream: bool = True


class KnowledgeQueryRequest(BaseModel):
    """Query the knowledge base."""
    query: str = Field(..., description="Natural language question")
    use_case: str = Field("helpdesk", description="Use case context for retrieval")
    max_results: int = Field(5, ge=1, le=20, description="Maximum results to return")


class KnowledgeTeachRequest(BaseModel):
    """Teach the knowledge base a new fact."""
    content: str = Field(..., description="The knowledge content to teach")
    source: Optional[str] = Field(None, description="Source attribution (URL, person, document)")
    source_type: str = Field("manual", description="Source type: manual, document, slack, meeting, github, notion")


class KnowledgeIngestRequest(BaseModel):
    """Ingest a document into the knowledge base."""
    content: Optional[str] = Field(None, description="Raw text/markdown content (for file ingestion)")
    url: Optional[str] = Field(None, description="URL to fetch and ingest")
    filename: Optional[str] = Field(None, description="Filename (required with content)")
    use_case: str = Field("helpdesk", description="Use case context for extraction")


class KnowledgeSearchRequest(BaseModel):
    """Search the knowledge base."""
    q: str = Field(..., description="Search query")
    limit: int = Field(10, ge=1, le=50, description="Maximum results")


class AnswerRequest(BaseModel):
    session_id: str
    answer: dict


# =============================================================================
# Health
# =============================================================================


@app.get("/health", tags=["Health"])
async def health():
    """Health check endpoint."""
    return {"status": "ok", "service": "agent-service", "version": "1.0.0"}


# =============================================================================
# Agent Runs — THE core public API
# =============================================================================


@app.post("/api/v1/runs", tags=["Agent Runs"])
async def create_agent_run(
    body: RunCreateRequest,
    auth: AuthContext = Depends(authenticate),
):
    """
    Create and execute an agent run.

    **Modes:**
    - `fast`: Direct RAG query (~2s). Best for factual questions.
    - `agent`: Full agentic loop with tool use (~30-60s). Best for complex tasks.
    - `auto`: Service decides based on query complexity.

    **Sync vs Streaming:**
    - `stream: false` (default): Blocks until complete, returns result.
    - `stream: true`: Returns SSE event stream with real-time progress.

    **Authentication:** Bearer token required (`Authorization: Bearer sla_xxx`).
    """
    require_scope(auth, "agent:invoke")
    rate_limiter.check(auth.team_id, "runs")

    run = await create_run(
        auth=auth,
        prompt=body.prompt,
        mode=body.mode,
        use_case=body.use_case,
        metadata=body.metadata,
    )
    run_id = run["run_id"]

    if body.stream:
        return EventSourceResponse(
            stream_run(run_id, auth.team_id, body.prompt, body.use_case, body.mode),
            media_type="text/event-stream",
        )

    use_fast = _should_use_fast_mode(body.prompt, body.mode)

    try:
        if use_fast:
            result = await execute_run_fast(run_id, auth.team_id, body.prompt, body.use_case)
        else:
            result = await execute_run_agent(run_id, auth.team_id, body.prompt, body.use_case)

        return {
            "success": True,
            "result": {
                "run_id": run_id,
                "status": "completed",
                "mode": "fast" if use_fast else "agent",
                **result,
            },
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e)[:500],
            "result": {
                "run_id": run_id,
                "status": "failed",
            },
        }


@app.get("/api/v1/runs", tags=["Agent Runs"])
async def list_agent_runs(
    status: Optional[str] = Query(None, description="Filter by status: queued, running, completed, failed, cancelled"),
    limit: int = Query(20, ge=1, le=100, description="Max results"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    auth: AuthContext = Depends(authenticate),
):
    """List agent runs for your team, newest first."""
    require_scope(auth, "agent:invoke")
    rate_limiter.check(auth.team_id, "runs")
    runs = await list_runs(auth, status=status, limit=limit, offset=offset)
    return {"success": True, "result": runs}


@app.get("/api/v1/runs/{run_id}", tags=["Agent Runs"])
async def get_agent_run(
    run_id: str,
    auth: AuthContext = Depends(authenticate),
):
    """Get details and result of a specific run."""
    require_scope(auth, "agent:invoke")
    rate_limiter.check(auth.team_id, "runs")
    run = await get_run(auth, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"success": True, "result": run}


@app.post("/api/v1/runs/{run_id}/cancel", tags=["Agent Runs"])
async def cancel_agent_run(
    run_id: str,
    auth: AuthContext = Depends(authenticate),
):
    """Cancel a queued or running agent run."""
    require_scope(auth, "agent:invoke")
    rate_limiter.check(auth.team_id, "runs")
    cancelled = await cancel_run(auth, run_id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="Run not found or not cancellable")
    return {"success": True, "result": {"run_id": run_id, "status": "cancelled"}}


# =============================================================================
# Knowledge API — proxied to learning-engine
# =============================================================================


@app.post("/api/v1/knowledge/query", tags=["Knowledge"])
async def knowledge_query(
    body: KnowledgeQueryRequest,
    auth: AuthContext = Depends(authenticate),
):
    """
    Query the knowledge base using RAG retrieval.

    Returns an answer with confidence score and source citations.
    """
    require_scope(auth, "knowledge:read")
    rate_limiter.check(auth.team_id, "knowledge_read")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/query",
            json={
                "team_id": auth.team_id,
                "query": body.query,
                "use_case": body.use_case,
                "max_results": body.max_results,
            },
        )
        data = response.json()
    return data


@app.get("/api/v1/knowledge/search", tags=["Knowledge"])
async def knowledge_search(
    q: str = Query(..., description="Search query"),
    limit: int = Query(10, ge=1, le=50),
    auth: AuthContext = Depends(authenticate),
):
    """Semantic search over the knowledge base. Returns matching knowledge chunks."""
    require_scope(auth, "knowledge:read")
    rate_limiter.check(auth.team_id, "knowledge_read")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/knowledge/search",
            params={"team_id": auth.team_id, "q": q, "limit": limit},
        )
        data = response.json()
    return data


@app.post("/api/v1/knowledge/teach", tags=["Knowledge"])
async def knowledge_teach(
    body: KnowledgeTeachRequest,
    auth: AuthContext = Depends(authenticate),
):
    """
    Teach a new fact to the knowledge base.

    High-confidence items are auto-approved. Lower confidence items
    are queued for human review.
    """
    require_scope(auth, "knowledge:write")
    rate_limiter.check(auth.team_id, "knowledge_write")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/teach",
            json={
                "team_id": auth.team_id,
                "content": body.content,
                "source": body.source,
                "source_type": body.source_type,
            },
        )
        data = response.json()
    return data


@app.post("/api/v1/knowledge/ingest", tags=["Knowledge"])
async def knowledge_ingest(
    body: KnowledgeIngestRequest,
    auth: AuthContext = Depends(authenticate),
):
    """
    Ingest a document into the knowledge base.

    Provide either `url` (to fetch and ingest a web page) or
    `content` + `filename` (to ingest raw text/markdown).
    """
    require_scope(auth, "knowledge:write")
    rate_limiter.check(auth.team_id, "knowledge_write")

    if body.url:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/ingest/url",
                json={
                    "team_id": auth.team_id,
                    "url": body.url,
                    "use_case": body.use_case,
                },
            )
            return response.json()

    if body.content and body.filename:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/ingest/file",
                json={
                    "team_id": auth.team_id,
                    "content": body.content,
                    "filename": body.filename,
                    "use_case": body.use_case,
                },
            )
            return response.json()

    raise HTTPException(
        status_code=400,
        detail="Provide either 'url' or both 'content' and 'filename'",
    )


@app.get("/api/v1/knowledge/stats", tags=["Knowledge"])
async def knowledge_stats(
    auth: AuthContext = Depends(authenticate),
):
    """Get knowledge base statistics: total nodes, types, average importance."""
    require_scope(auth, "knowledge:read")
    rate_limiter.check(auth.team_id, "knowledge_read")
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/knowledge/stats",
            params={"team_id": auth.team_id},
        )
        return response.json()


# =============================================================================
# Legacy Chat Endpoint (backward compatibility)
# =============================================================================


@app.post("/api/v1/chat", tags=["Chat (Legacy)"])
async def chat(request: ChatRequest):
    """
    Interactive chat with the AI agent (legacy endpoint).

    Kept for backward compatibility with slack-bot and web-ui.
    New integrations should use POST /api/v1/runs instead.
    """
    session_id = request.thread_id or str(uuid.uuid4())

    if request.stream:
        return EventSourceResponse(
            _stream_agent(session_id, request),
            media_type="text/event-stream",
        )

    result = await _run_agent(session_id, request)
    return {"success": True, "result": result}


@app.post("/api/v1/answer", tags=["Chat (Legacy)"])
async def answer_question(request: AnswerRequest):
    """Provide an answer to an AskUserQuestion from the agent."""
    session = session_manager._sessions.get(request.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    await session.answer_question(request.answer)
    return {"success": True}


@app.post("/api/v1/interrupt/{session_id}", tags=["Chat (Legacy)"])
async def interrupt(session_id: str):
    """Interrupt the agent's current execution."""
    session = session_manager._sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    await session.interrupt()
    return {"success": True}


@app.post("/api/v1/detect-correction", tags=["Chat (Legacy)"])
async def detect_correction(request: dict):
    """Proxy correction detection to learning engine."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/detect-correction",
            json=request,
        )
        return response.json()


# =============================================================================
# Lifecycle
# =============================================================================


@app.on_event("shutdown")
async def shutdown():
    await session_manager.shutdown()


# =============================================================================
# Internal helpers for legacy chat
# =============================================================================


async def _stream_agent(session_id: str, request: ChatRequest):
    yield {
        "event": "start",
        "data": json.dumps({"session_id": session_id, "status": "processing"}),
    }

    try:
        session = await session_manager.get_or_create(
            session_id=session_id,
            team_id=request.team_id,
            channel_id=request.channel_id,
            use_case=request.use_case,
        )

        async for event_str in session.execute(request.message):
            event_data = json.loads(event_str.split("data: ", 1)[1].split("\n")[0])
            event_type = event_data.pop("type", "thought")
            yield {"event": event_type, "data": json.dumps(event_data)}

    except Exception as e:
        logger.error(f"agent_stream_error: {e} session={session_id}")
        yield {"event": "error", "data": json.dumps({"error": str(e)})}


async def _run_agent(session_id: str, request: ChatRequest) -> dict:
    try:
        session = await session_manager.get_or_create(
            session_id=session_id,
            team_id=request.team_id,
            channel_id=request.channel_id,
            use_case=request.use_case,
        )

        result_text = ""
        tools_used = []

        async for event_str in session.execute(request.message):
            event_data = json.loads(event_str.split("data: ", 1)[1].split("\n")[0])
            event_type = event_data.get("type", "")
            if event_type == "result":
                result_text = event_data.get("text", "")
            elif event_type == "tool_start":
                tools_used.append(event_data.get("tool", ""))

        return {"answer": result_text, "tools_used": tools_used, "session_id": session_id}

    except Exception as e:
        logger.error(f"agent_error: {e}")
        return {
            "answer": f"I encountered an error: {str(e)[:200]}",
            "tools_used": [],
            "session_id": session_id,
        }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8003")))
