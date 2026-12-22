"""
Learning Engine — FastAPI Server

Self-learning core: RAG retrieval, teaching, conflict resolution, pipeline.
All endpoints delegate to real implementations in the ported modules.
"""

import os
import uuid
from typing import Optional

import structlog
from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

logger = structlog.get_logger(__name__)

from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Self-Learning Agents Learning Engine", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"


# =============================================================================
# Request/Response Models
# =============================================================================


class LearnRequest(BaseModel):
    team_id: str
    channel_id: Optional[str] = None
    content: str
    source_type: str = "slack"
    use_case: str = "chief_of_staff"
    metadata: dict = {}


class QueryRequest(BaseModel):
    team_id: str
    channel_id: Optional[str] = None
    query: str
    use_case: str = "helpdesk"
    max_results: int = 5


class QueryResponse(BaseModel):
    answer: str
    confidence: float
    sources: list = []


class TeachRequest(BaseModel):
    team_id: str
    channel_id: Optional[str] = None
    content: str
    source: Optional[str] = None
    source_type: str = "manual"


class PipelineRunRequest(BaseModel):
    team_id: str
    channel_id: Optional[str] = None
    pipeline_type: str  # onboarding | daily | maintenance


class ObservationRequest(BaseModel):
    team_id: str
    node_id: Optional[str] = None
    query: str
    observation_type: str
    scores: dict = {}


class CorrectionDetectRequest(BaseModel):
    team_id: str
    original_message: str
    follow_up_message: str
    thread_context: list[str] = []


class IngestUrlRequest(BaseModel):
    team_id: str
    url: str
    channel_id: Optional[str] = None
    use_case: str = "helpdesk"


class IngestFileRequest(BaseModel):
    team_id: str
    content: str
    filename: str
    channel_id: Optional[str] = None
    use_case: str = "helpdesk"


class IngestGithubRequest(BaseModel):
    team_id: str
    repo: str  # "owner/repo" format
    token: Optional[str] = None
    use_case: str = "engineering"
    max_files: int = 50


# =============================================================================
# Health
# =============================================================================


@app.on_event("startup")
async def startup():
    from scheduler import scheduler
    scheduler.start()
    logger.info("learning_engine_started")


@app.on_event("shutdown")
async def shutdown():
    from scheduler import scheduler
    scheduler.stop()


@app.get("/health")
async def health():
    return {"status": "ok"}


# =============================================================================
# Learning Endpoints
# =============================================================================


@app.post("/api/v1/learn")
async def learn(request: LearnRequest):
    """Submit text/conversation for learning."""
    from agents.teaching import TeachingInterface

    logger.info("learn_request", team_id=request.team_id, content_len=len(request.content))

    teacher = TeachingInterface(
        team_id=request.team_id,
        channel_id=request.channel_id,
        use_case=request.use_case,
        auto_approve_threshold=0.4,
    )

    result = await teacher.teach(
        request.content,
        source_type=request.source_type,
    )

    await _record_event(request.team_id, "knowledge_created", {
        "status": result.status.value,
        "confidence": result.confidence,
    })

    return {"success": True, "result": result.to_dict()}


@app.post("/api/v1/query")
async def query(request: QueryRequest):
    """RAG retrieval — returns answer + confidence + sources."""
    from retrieval.retriever import UnifiedRetriever

    logger.info("query_request", team_id=request.team_id, query=request.query[:100])

    retriever = UnifiedRetriever(team_id=request.team_id)

    try:
        result = await retriever.retrieve(
            request.query,
            top_k=request.max_results,
            use_case=request.use_case,
            channel_id=request.channel_id,
        )
    except Exception as e:
        logger.error("query_error", error=str(e))
        return {
            "success": True,
            "result": {
                "answer": "I don't have enough knowledge yet to answer this question confidently.",
                "confidence": 0.0,
                "sources": [],
            },
        }

    if not result.chunks:
        answer = "I don't have enough knowledge yet to answer this question confidently."
        confidence = 0.0
        sources = []
    else:
        relevant = [c for c in result.chunks if c.combined_score > 0.25]
        if not relevant:
            relevant = result.chunks[:1]

        answer = result.answer_text
        confidence = result.top_confidence

        if result.chunks:
            c = result.chunks[0]
            logger.info(f"DEBUG: raw_score={c.score:.4f} importance={c.importance:.4f} combined={c.combined_score:.4f}")
        sources = result.sources

    try:
        from agents.observations import ObservationCollector

        collector = ObservationCollector(request.team_id)
        if confidence > 0.5:
            await collector.record_success(
                request.query,
                [c.node_id for c in result.chunks],
                confidence,
            )
        else:
            await collector.record_failure(request.query)
    except Exception as e:
        logger.warning("observation_error", error=str(e))

    await _record_event(request.team_id, "question_answered", {
        "confidence": confidence,
        "sources_count": len(sources),
    })

    return {
        "success": True,
        "result": {
            "answer": answer,
            "confidence": confidence,
            "sources": sources,
        },
    }


# =============================================================================
# Teaching Endpoints
# =============================================================================


@app.post("/api/v1/teach")
async def teach(request: TeachRequest):
    """Submit a teaching item."""
    from agents.teaching import TeachingInterface

    logger.info("teach_request", team_id=request.team_id, content_len=len(request.content))

    teacher = TeachingInterface(
        team_id=request.team_id,
        channel_id=request.channel_id,
    )

    result = await teacher.teach(
        request.content,
        source_type=request.source_type,
        source=request.source,
    )

    return {"success": True, "result": result.to_dict()}


@app.get("/api/v1/teach/pending")
async def pending_teachings(team_id: str):
    """List pending teaching items for a team."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, content, source, source_type, confidence, created_at
                FROM pending_teachings
                WHERE team_id = :team_id AND status = 'pending'
                ORDER BY created_at DESC
                LIMIT 50
            """),
            {"team_id": team_id},
        )
        rows = result.fetchall()

    items = [
        {
            "id": str(row.id),
            "content": row.content,
            "source": row.source,
            "source_type": row.source_type,
            "confidence": float(row.confidence),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]

    return {"success": True, "result": items}


@app.post("/api/v1/teach/{teaching_id}/approve")
async def approve_teaching(teaching_id: str):
    """Approve a pending teaching item."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("SELECT content, team_id, channel_id, source_type, source FROM pending_teachings WHERE id = :id"),
            {"id": teaching_id},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Teaching item not found")

        from agents.teaching import TeachingInterface

        teacher = TeachingInterface(
            team_id=str(row.team_id),
            channel_id=str(row.channel_id) if row.channel_id else None,
            auto_approve_threshold=0.0,
        )
        teach_result = await teacher.teach(
            row.content, source_type=row.source_type, source=row.source
        )

        await session.execute(
            text("UPDATE pending_teachings SET status = 'approved' WHERE id = :id"),
            {"id": teaching_id},
        )
        await session.commit()

    await _record_event(str(row.team_id), "teaching_approved", {"teaching_id": teaching_id})
    return {"success": True, "result": {"status": "approved", "node_id": teach_result.node_id}}


@app.post("/api/v1/teach/{teaching_id}/reject")
async def reject_teaching(teaching_id: str):
    """Reject a pending teaching item."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        await session.execute(
            text("UPDATE pending_teachings SET status = 'rejected' WHERE id = :id"),
            {"id": teaching_id},
        )
        await session.commit()

    return {"success": True, "result": {"status": "rejected"}}


# =============================================================================
# Pipeline Endpoints
# =============================================================================


@app.post("/api/v1/pipeline/run")
async def run_pipeline(request: PipelineRunRequest):
    """Trigger a pipeline run (onboarding/daily/maintenance)."""
    from pipeline.orchestrator import PipelineOrchestrator

    logger.info("pipeline_run", team_id=request.team_id, pipeline_type=request.pipeline_type)

    orchestrator = PipelineOrchestrator(
        team_id=request.team_id,
        channel_id=request.channel_id,
    )

    if request.pipeline_type == "onboarding":
        result = await orchestrator.run_onboarding()
    elif request.pipeline_type == "daily":
        result = await orchestrator.run_daily_learning()
    elif request.pipeline_type == "maintenance":
        result = await orchestrator.run_maintenance()
    else:
        raise HTTPException(status_code=400, detail=f"Unknown pipeline type: {request.pipeline_type}")

    return {"success": True, "result": result}


@app.get("/api/v1/pipeline/status/{run_id}")
async def pipeline_status(run_id: str):
    """Get pipeline run status (for progress updates)."""
    from pipeline.orchestrator import PipelineOrchestrator

    orchestrator = PipelineOrchestrator(team_id="")
    status = await orchestrator.get_run_status(run_id)

    if not status:
        raise HTTPException(status_code=404, detail="Pipeline run not found")

    return {"success": True, "result": status}


# =============================================================================
# RAPTOR Tree Endpoints
# =============================================================================


@app.post("/api/v1/tree/build")
async def build_tree(team_id: str = DEFAULT_TEAM_ID):
    """Build RAPTOR tree from existing leaf nodes."""
    from pipeline.tree_builder_pipeline import build_tree_from_nodes

    logger.info("tree_build_triggered", team_id=team_id)
    result = await build_tree_from_nodes(team_id=team_id)
    return {"success": True, "result": result}


@app.get("/api/v1/tree/structure")
async def get_tree(team_id: str = DEFAULT_TEAM_ID):
    """Get tree structure for visualization."""
    from pipeline.tree_builder_pipeline import get_tree_structure

    result = await get_tree_structure(team_id=team_id)
    return {"success": True, "result": result}


@app.get("/api/v1/tree/node/{node_id}")
async def get_tree_node(node_id: str):
    """Get full details of a tree node."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, content, node_type, parent_id, importance_score,
                       metadata, source_type, created_at, updated_at
                FROM knowledge_nodes WHERE id = :id
            """),
            {"id": node_id},
        )
        row = result.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Node not found")

    # Get children
    async with async_session_factory() as session:
        children = await session.execute(
            text("""
                SELECT id, content, node_type, importance_score, metadata
                FROM knowledge_nodes WHERE parent_id = :parent_id
                ORDER BY importance_score DESC
            """),
            {"parent_id": node_id},
        )
        child_rows = children.fetchall()

    meta = row.metadata or {}
    return {
        "success": True,
        "result": {
            "id": str(row.id),
            "content": row.content,
            "node_type": row.node_type,
            "parent_id": str(row.parent_id) if row.parent_id else None,
            "importance": float(row.importance_score),
            "metadata": meta,
            "source_type": row.source_type,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "children": [
                {
                    "id": str(c.id),
                    "text": c.content[:150],
                    "node_type": c.node_type,
                    "importance": float(c.importance_score),
                }
                for c in child_rows
            ],
        },
    }


# =============================================================================
# Document Ingestion Endpoints
# =============================================================================


@app.post("/api/v1/ingest/url")
async def ingest_url(request: IngestUrlRequest):
    """Ingest content from a URL (web page, Google Doc, etc.)."""
    from pipeline.doc_ingestion import ingest_url as _ingest_url

    logger.info("ingest_url", team_id=request.team_id, url=request.url[:100])

    result = await _ingest_url(
        request.url,
        team_id=request.team_id,
        channel_id=request.channel_id,
        use_case=request.use_case,
    )

    await _record_event(request.team_id, "document_ingested", {
        "url": request.url[:200],
        "chunks": result.get("chunks", 0),
        "accepted": result.get("accepted", 0),
    })

    return {"success": True, "result": result}


@app.post("/api/v1/ingest/file")
async def ingest_file(request: IngestFileRequest):
    """Ingest a text/markdown file content."""
    from pipeline.doc_ingestion import ingest_text_file

    logger.info("ingest_file", team_id=request.team_id, filename=request.filename)

    result = await ingest_text_file(
        request.content,
        request.filename,
        team_id=request.team_id,
        channel_id=request.channel_id,
        use_case=request.use_case,
    )

    await _record_event(request.team_id, "document_ingested", {
        "filename": request.filename,
        "chunks": result.get("chunks", 0),
        "accepted": result.get("accepted", 0),
    })

    return {"success": True, "result": result}


@app.post("/api/v1/sync/integrations")
async def sync_integrations(team_id: str = DEFAULT_TEAM_ID):
    """Trigger sync of all connected integrations."""
    from connectors.manager import ConnectorManager

    logger.info("integration_sync_triggered", team_id=team_id)
    manager = ConnectorManager(team_id=team_id)
    results = await manager.sync_all()

    return {"success": True, "result": results}


@app.post("/api/v1/sync/{integration_type}")
async def sync_single_integration(integration_type: str, team_id: str = DEFAULT_TEAM_ID):
    """Trigger sync for a single integration type."""
    from connectors.manager import ConnectorManager

    logger.info("single_integration_sync", team_id=team_id, type=integration_type)
    manager = ConnectorManager(team_id=team_id)
    result = await manager.sync_one(integration_type)

    return {"success": True, "result": result}


@app.post("/api/v1/ingest/github")
async def ingest_github(request: IngestGithubRequest):
    """Index a GitHub repository for code understanding."""
    from pipeline.github_ingestion import ingest_github_repo

    logger.info("ingest_github", team_id=request.team_id, repo=request.repo)

    result = await ingest_github_repo(
        request.repo,
        token=request.token,
        team_id=request.team_id,
        use_case=request.use_case,
        max_files=request.max_files,
    )

    await _record_event(request.team_id, "integration_connected", {
        "type": "github",
        "repo": request.repo,
        "files_indexed": result.get("files_indexed", 0),
    })

    return {"success": True, "result": result}


# =============================================================================
# Webhook Endpoints (push-based ingestion)
# =============================================================================


@app.post("/api/v1/webhook/circleback")
async def webhook_circleback(request: Request):
    """Receive meeting notes from Circleback automation webhook."""
    from webhooks.circleback import handle_circleback_webhook

    payload = await request.json()
    logger.info("circleback_webhook_received", meeting=payload.get("meeting", {}).get("name", ""))

    result = await handle_circleback_webhook(payload, team_id=DEFAULT_TEAM_ID)

    await _record_event(DEFAULT_TEAM_ID, "webhook_received", {
        "type": "circleback",
        "meeting": payload.get("meeting", {}).get("name", ""),
        "items_accepted": result.get("items_accepted", 0),
    })

    return {"success": True, "result": result}


@app.post("/api/v1/webhook/github")
async def webhook_github(request: Request):
    """Receive GitHub webhook events (PR merged, issue closed)."""
    from webhooks.github import handle_github_webhook

    event_type = request.headers.get("X-GitHub-Event", "")
    payload = await request.json()
    repo = payload.get("repository", {}).get("full_name", "")
    logger.info("github_webhook_received", event=event_type, repo=repo)

    result = await handle_github_webhook(event_type, payload, team_id=DEFAULT_TEAM_ID)

    if result.get("status") == "processed":
        await _record_event(DEFAULT_TEAM_ID, "webhook_received", {
            "type": "github",
            "event": event_type,
            "repo": repo,
        })

    return {"success": True, "result": result}


@app.post("/api/v1/integrations/validate")
async def validate_integration(request: Request):
    """Validate integration credentials without syncing."""
    from connectors.manager import _load_registry
    from connectors.errors import ConnectorError

    body = await request.json()
    int_type = body.get("type", "")
    config = body.get("config", {})

    registry = _load_registry()
    connector_cls = registry.get(int_type)
    if not connector_cls:
        return {"success": False, "error": f"Unknown integration type: {int_type}"}

    connector = connector_cls()
    try:
        await connector.validate_credentials(config)
        return {"success": True, "result": {"type": int_type, "valid": True}}
    except ConnectorError as e:
        return {"success": False, "error": str(e), "error_type": type(e).__name__}


# =============================================================================
# Knowledge Endpoints
# =============================================================================


@app.get("/api/v1/knowledge/stats")
async def knowledge_stats(team_id: str):
    """Get knowledge base statistics."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT
                    COUNT(*) as total,
                    COUNT(*) FILTER (WHERE node_type = 'leaf') as leaves,
                    COUNT(*) FILTER (WHERE node_type = 'summary') as summaries,
                    AVG(importance_score) as avg_importance,
                    MAX(updated_at) as last_updated
                FROM knowledge_nodes
                WHERE team_id = :team_id
            """),
            {"team_id": team_id},
        )
        row = result.fetchone()

    return {
        "success": True,
        "result": {
            "total_nodes": row.total if row else 0,
            "leaf_nodes": row.leaves if row else 0,
            "summary_nodes": row.summaries if row else 0,
            "avg_importance": float(row.avg_importance) if row and row.avg_importance else 0.0,
            "last_updated": row.last_updated.isoformat() if row and row.last_updated else None,
        },
    }


@app.get("/api/v1/knowledge/search")
async def knowledge_search(team_id: str, q: str, limit: int = Query(default=10, le=50)):
    """Full-text + semantic search over knowledge base."""
    from retrieval.retriever import UnifiedRetriever

    retriever = UnifiedRetriever(team_id=team_id)
    result = await retriever.retrieve(q, top_k=limit)

    return {
        "success": True,
        "result": [c.to_dict() for c in result.chunks],
    }


# =============================================================================
# Structured Extraction Endpoints
# =============================================================================


class StructuredQueryRequest(BaseModel):
    team_id: str
    field: str  # e.g. "action_items", "decisions", "blockers"
    filters: dict = {}  # e.g. {"status": "open", "assignee": "Alice"}
    limit: int = 50


@app.post("/api/v1/structured/query")
async def query_structured(request: StructuredQueryRequest):
    """
    Query structured extractions across the knowledge base.

    Generic endpoint: works for any structured field defined by the use case
    (action_items, decisions, blockers, tech_decisions, contacts, etc.).
    Filters are applied as exact matches on the structured item fields.
    """
    from core.db import async_session_factory
    from sqlalchemy import text

    logger.info(
        "structured_query",
        team_id=request.team_id,
        field=request.field,
        filters=request.filters,
    )

    # Query nodes that have the requested structured field in their metadata
    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, content, metadata, channel_id, source_type,
                       importance_score, created_at, updated_at
                FROM knowledge_nodes
                WHERE team_id = :team_id
                  AND metadata->'structured' ? :field
                  AND jsonb_array_length(metadata->'structured'->:field) > 0
                ORDER BY updated_at DESC
                LIMIT :limit
            """),
            {
                "team_id": request.team_id,
                "field": request.field,
                "limit": request.limit,
            },
        )
        rows = result.fetchall()

    items = []
    for row in rows:
        meta = row.metadata or {}
        structured = meta.get("structured", {})
        field_items = structured.get(request.field, [])

        for item in field_items:
            if not isinstance(item, dict):
                continue
            # Apply filters as exact matches
            if request.filters:
                match = all(
                    item.get(k) == v
                    for k, v in request.filters.items()
                )
                if not match:
                    continue
            items.append({
                "node_id": str(row.id),
                "channel_id": str(row.channel_id) if row.channel_id else None,
                "source_type": row.source_type,
                "source_content": row.content[:200],
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                **item,
            })

    await _record_event(request.team_id, "structured_query", {
        "field": request.field,
        "filters": request.filters,
        "results": len(items),
    })

    return {"success": True, "result": {"field": request.field, "items": items, "total": len(items)}}


@app.get("/api/v1/structured/fields")
async def list_structured_fields(team_id: str):
    """
    List all structured extraction fields that have data for a team.

    Returns field names and counts, so the UI can show what's available
    without hardcoding field names.
    """
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT key, COUNT(*) as node_count
                FROM knowledge_nodes,
                     jsonb_each(COALESCE(metadata->'structured', '{}'::jsonb)) AS kv(key, value)
                WHERE team_id = :team_id
                  AND jsonb_typeof(value) = 'array'
                  AND jsonb_array_length(value) > 0
                GROUP BY key
                ORDER BY node_count DESC
            """),
            {"team_id": team_id},
        )
        rows = result.fetchall()

    fields = [
        {"field": row.key, "node_count": row.node_count}
        for row in rows
    ]

    return {"success": True, "result": fields}


@app.patch("/api/v1/structured/update")
async def update_structured_item(request: Request):
    """
    Update a specific structured item on a knowledge node.

    Used for status changes (e.g. marking an action item as done)
    without re-ingesting the entire node.
    """
    from core.db import async_session_factory
    from sqlalchemy import text
    import json as _json

    body = await request.json()
    node_id = body.get("node_id")
    field = body.get("field")  # e.g. "action_items"
    item_index = body.get("index", 0)  # which item in the array
    updates = body.get("updates", {})  # e.g. {"status": "done"}

    if not node_id or not field or not updates:
        raise HTTPException(status_code=400, detail="node_id, field, and updates are required")

    async with async_session_factory() as session:
        result = await session.execute(
            text("SELECT metadata FROM knowledge_nodes WHERE id = :id"),
            {"id": node_id},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Node not found")

        meta = row.metadata or {}
        structured = meta.get("structured", {})
        field_items = structured.get(field, [])

        if item_index < 0 or item_index >= len(field_items):
            raise HTTPException(status_code=400, detail=f"Index {item_index} out of range for {field}")

        field_items[item_index].update(updates)
        structured[field] = field_items
        meta["structured"] = structured

        await session.execute(
            text("UPDATE knowledge_nodes SET metadata = CAST(:metadata AS jsonb) WHERE id = :id"),
            {"id": node_id, "metadata": _json.dumps(meta)},
        )
        await session.commit()

    logger.info("structured_item_updated", node_id=node_id, field=field, index=item_index)
    return {"success": True, "result": {"node_id": node_id, "field": field, "updated_item": field_items[item_index]}}


# =============================================================================
# Channel Activity Endpoints
# =============================================================================


@app.get("/api/v1/channels/activity")
async def channel_activity(team_id: str, days: int = Query(default=7, le=90)):
    """
    Per-channel activity summary: knowledge count, recent topics, source types.

    Gives cross-channel awareness — "what's been happening in each channel?"
    """
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT
                    ch.id as channel_id,
                    ch.name as channel_name,
                    ch.use_case,
                    COUNT(kn.id) as total_nodes,
                    COUNT(kn.id) FILTER (
                        WHERE kn.created_at > NOW() - MAKE_INTERVAL(days => :days)
                    ) as recent_nodes,
                    MAX(kn.created_at) as last_activity,
                    AVG(kn.importance_score) as avg_importance
                FROM channels ch
                LEFT JOIN knowledge_nodes kn ON kn.channel_id = ch.id
                WHERE ch.team_id = :team_id
                GROUP BY ch.id, ch.name, ch.use_case
                ORDER BY recent_nodes DESC
            """),
            {"team_id": team_id, "days": days},
        )
        channel_rows = result.fetchall()

    channels = []
    for row in channel_rows:
        # Fetch recent topics for this channel
        async with async_session_factory() as session:
            topics_result = await session.execute(
                text("""
                    SELECT DISTINCT jsonb_array_elements_text(metadata->'topics') as topic
                    FROM knowledge_nodes
                    WHERE channel_id = :channel_id
                      AND created_at > NOW() - MAKE_INTERVAL(days => :days)
                      AND metadata->'topics' IS NOT NULL
                    LIMIT 10
                """),
                {"channel_id": str(row.channel_id), "days": days},
            )
            topics = [t.topic for t in topics_result.fetchall()]

        channels.append({
            "channel_id": str(row.channel_id),
            "channel_name": row.channel_name,
            "use_case": row.use_case,
            "total_nodes": row.total_nodes,
            "recent_nodes": row.recent_nodes,
            "last_activity": row.last_activity.isoformat() if row.last_activity else None,
            "avg_importance": round(float(row.avg_importance), 3) if row.avg_importance else 0.0,
            "recent_topics": topics,
        })

    return {"success": True, "result": channels}


@app.get("/api/v1/channels/{channel_id}/summary")
async def channel_summary(channel_id: str, days: int = Query(default=7, le=90)):
    """
    Detailed activity summary for a specific channel.

    Returns recent knowledge nodes, structured extractions, and source breakdown.
    """
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        # Channel info
        ch_result = await session.execute(
            text("SELECT name, use_case, team_id FROM channels WHERE id = :id"),
            {"id": channel_id},
        )
        ch_row = ch_result.fetchone()
        if not ch_row:
            raise HTTPException(status_code=404, detail="Channel not found")

        # Recent knowledge
        nodes_result = await session.execute(
            text("""
                SELECT id, content, metadata, source_type, importance_score, created_at
                FROM knowledge_nodes
                WHERE channel_id = :channel_id
                  AND created_at > NOW() - MAKE_INTERVAL(days => :days)
                ORDER BY created_at DESC
                LIMIT 20
            """),
            {"channel_id": channel_id, "days": days},
        )
        node_rows = nodes_result.fetchall()

        # Source type breakdown
        sources_result = await session.execute(
            text("""
                SELECT source_type, COUNT(*) as count
                FROM knowledge_nodes
                WHERE channel_id = :channel_id
                  AND created_at > NOW() - MAKE_INTERVAL(days => :days)
                GROUP BY source_type
            """),
            {"channel_id": channel_id, "days": days},
        )
        source_rows = sources_result.fetchall()

    recent_nodes = []
    all_structured = {}
    for row in node_rows:
        meta = row.metadata or {}
        recent_nodes.append({
            "id": str(row.id),
            "content": row.content[:200],
            "source_type": row.source_type,
            "importance": float(row.importance_score),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "topics": meta.get("topics", []),
        })
        for field_name, items in meta.get("structured", {}).items():
            if isinstance(items, list) and items:
                all_structured.setdefault(field_name, []).extend(items)

    return {
        "success": True,
        "result": {
            "channel_id": channel_id,
            "channel_name": ch_row.name,
            "use_case": ch_row.use_case,
            "recent_knowledge": recent_nodes,
            "source_breakdown": {row.source_type: row.count for row in source_rows},
            "structured_extractions": all_structured,
        },
    }


# =============================================================================
# Observation & Correction Endpoints
# =============================================================================


@app.post("/api/v1/observe")
async def record_observation(request: ObservationRequest):
    """Record an agent observation about knowledge quality."""
    from agents.observations import AgentObservation, ObservationCollector
    from core.types import ObservationType

    logger.info("observation", team_id=request.team_id, observation_type=request.observation_type)

    collector = ObservationCollector(request.team_id)

    try:
        obs_type = ObservationType(request.observation_type)
    except ValueError:
        obs_type = ObservationType.QUERY_SUCCESS

    await collector.record(
        AgentObservation(
            observation_type=obs_type,
            query=request.query,
            node_ids=[request.node_id] if request.node_id else [],
            success_score=request.scores.get("success", 0.5),
            relevance_score=request.scores.get("relevance", 0.5),
            completeness_score=request.scores.get("completeness", 0.5),
        )
    )

    return {"success": True, "result": {"status": "recorded"}}


@app.post("/api/v1/detect-correction")
async def detect_correction(request: CorrectionDetectRequest):
    """Classify if a follow-up message is a correction to the bot's response."""
    from core import llm
    from intelligence.prompts import correction_detection_prompt

    system, user = correction_detection_prompt(
        request.original_message,
        request.follow_up_message,
        "\n".join(request.thread_context),
    )

    try:
        result = await llm.completion_json(user, system=system, team_id=request.team_id)
    except Exception as e:
        logger.warning(f"Correction detection failed: {e}")
        return {
            "success": True,
            "result": {"is_correction": False, "confidence": 0.0, "correction_text": None},
        }

    is_correction = result.get("is_correction", False)
    confidence = float(result.get("confidence", 0.0))

    if is_correction and confidence > 0.7:
        from agents.teaching import TeachingInterface

        teacher = TeachingInterface(team_id=request.team_id)
        await teacher.teach_from_correction(
            request.original_message,
            result.get("correction_text", request.follow_up_message),
        )

        await _record_event(request.team_id, "correction_received", {
            "confidence": confidence,
        })

    return {
        "success": True,
        "result": {
            "is_correction": is_correction,
            "confidence": confidence,
            "correction_text": result.get("correction_text"),
            "correction_type": result.get("correction_type"),
        },
    }


# =============================================================================
# Report Endpoints
# =============================================================================


@app.get("/api/v1/report/weekly")
async def weekly_report(team_id: str):
    """Generate weekly learning report."""
    from core.db import async_session_factory
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT
                    COUNT(*) FILTER (WHERE event_type = 'question_answered') as questions,
                    COUNT(*) FILTER (WHERE event_type = 'knowledge_created') as knowledge_created,
                    COUNT(*) FILTER (WHERE event_type = 'correction_received') as corrections,
                    COUNT(*) FILTER (WHERE event_type = 'escalated') as escalations,
                    COUNT(*) FILTER (WHERE event_type = 'teaching_approved') as approved,
                    COUNT(*) FILTER (WHERE event_type = 'teaching_rejected') as rejected
                FROM usage_events
                WHERE team_id = :team_id
                  AND created_at > NOW() - INTERVAL '7 days'
            """),
            {"team_id": team_id},
        )
        row = result.fetchone()

    return {
        "success": True,
        "result": {
            "questions_answered": row.questions if row else 0,
            "knowledge_created": row.knowledge_created if row else 0,
            "corrections_received": row.corrections if row else 0,
            "escalations": row.escalations if row else 0,
            "teachings_approved": row.approved if row else 0,
            "teachings_rejected": row.rejected if row else 0,
        },
    }


# =============================================================================
# Helpers
# =============================================================================


async def _record_event(team_id: str, event_type: str, metadata: dict = None):
    """Record a usage event (analytics from day 1)."""
    import json as _json

    try:
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO usage_events (id, team_id, event_type, metadata, created_at)
                    VALUES (:id, :team_id, :event_type, CAST(:metadata AS jsonb), NOW())
                """),
                {
                    "id": str(uuid.uuid4()),
                    "team_id": team_id,
                    "event_type": event_type,
                    "metadata": _json.dumps(metadata or {}),
                },
            )
            await session.commit()
    except Exception as e:
        logger.warning("usage_event_error", error=str(e))


# =============================================================================
# Proactive Features API
# =============================================================================


@app.post("/api/v1/proactive/digest")
async def proactive_digest(request: Request):
    """Generate a daily digest for a team."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)
    days = body.get("days", 1)

    from agents.proactive import generate_daily_digest

    alert = await generate_daily_digest(team_id, days=days)
    return {"success": True, "result": {
        "type": alert.alert_type,
        "title": alert.title,
        "body": alert.body,
        "metadata": alert.metadata,
    }}


@app.post("/api/v1/proactive/stale")
async def proactive_stale(request: Request):
    """Check for stale knowledge."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)
    staleness_days = body.get("staleness_days", 30)

    from agents.proactive import detect_stale_knowledge

    alerts = await detect_stale_knowledge(team_id, staleness_days=staleness_days)
    return {"success": True, "result": [{
        "type": a.alert_type,
        "title": a.title,
        "body": a.body,
        "metadata": a.metadata,
    } for a in alerts]}


@app.post("/api/v1/proactive/contradictions")
async def proactive_contradictions(request: Request):
    """Check if new content contradicts existing knowledge."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)
    content = body.get("content", "")
    use_case = body.get("use_case", "helpdesk")

    if not content:
        return {"success": False, "error": "content is required"}

    from agents.proactive import check_for_contradictions

    alert = await check_for_contradictions(team_id, content, use_case=use_case)
    if not alert:
        return {"success": True, "result": None, "message": "No contradictions found"}

    return {"success": True, "result": {
        "type": alert.alert_type,
        "title": alert.title,
        "body": alert.body,
        "priority": alert.priority,
        "metadata": alert.metadata,
    }}


@app.post("/api/v1/proactive/followups")
async def proactive_followups(request: Request):
    """Check for overdue action items and follow-ups."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)

    from agents.proactive import check_overdue_followups

    alerts = await check_overdue_followups(team_id)
    return {"success": True, "result": [{
        "type": a.alert_type,
        "title": a.title,
        "body": a.body,
        "metadata": a.metadata,
    } for a in alerts]}


@app.post("/api/v1/proactive/context")
async def proactive_context(request: Request):
    """Check if a message relates to existing knowledge (context surfacing)."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)
    message = body.get("message", "")
    channel_id = body.get("channel_id")
    threshold = body.get("threshold", 0.5)

    if not message:
        return {"success": False, "error": "message is required"}

    from agents.proactive import surface_relevant_context

    alert = await surface_relevant_context(
        team_id, message, channel_id=channel_id, threshold=threshold
    )
    if not alert:
        return {"success": True, "result": None, "message": "No relevant context found"}

    return {"success": True, "result": {
        "type": alert.alert_type,
        "title": alert.title,
        "body": alert.body,
        "priority": alert.priority,
        "metadata": alert.metadata,
    }}


@app.post("/api/v1/proactive/run")
async def proactive_run_all(request: Request):
    """Run all proactive checks for a team (digest + stale + followups)."""
    body = await request.json()
    team_id = body.get("team_id", DEFAULT_TEAM_ID)
    use_case = body.get("use_case", "helpdesk")
    staleness_days = body.get("staleness_days", 30)

    from agents.proactive import run_proactive_cycle

    alerts = await run_proactive_cycle(
        team_id=team_id,
        use_case=use_case,
        staleness_days=staleness_days,
    )

    return {"success": True, "result": [{
        "type": a.alert_type,
        "title": a.title,
        "body": a.body,
        "priority": a.priority,
        "metadata": a.metadata,
    } for a in alerts]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8002")))
