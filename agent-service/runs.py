"""
Agent Runs — public API for programmatic agent execution.

External systems create runs, poll for results, or stream events.
Supports two modes:
  - fast: Direct RAG query via learning-engine (~2s)
  - agent: Full agentic loop with tools via claude-agent-sdk (~30-60s)
  - auto: Service decides based on query complexity
"""

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator, Optional

import httpx
import structlog
from sqlalchemy import text

from core.auth import AuthContext
from core.db import async_session_factory

logger = structlog.get_logger(__name__)

LEARNING_ENGINE_URL = "http://localhost:8002"


# =============================================================================
# Run CRUD
# =============================================================================


async def create_run(
    auth: AuthContext,
    prompt: str,
    mode: str = "auto",
    use_case: str = "helpdesk",
    metadata: dict | None = None,
) -> dict:
    """Create a new agent run record in the database."""
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    async with async_session_factory() as session:
        await session.execute(
            text("""
                INSERT INTO agent_runs
                    (id, team_id, status, mode, prompt, use_case, metadata, token_id, created_at)
                VALUES
                    (:id, :team_id, 'queued', :mode, :prompt, :use_case,
                     CAST(:metadata AS jsonb), :token_id, :created_at)
            """),
            {
                "id": run_id,
                "team_id": auth.team_id,
                "mode": mode,
                "prompt": prompt,
                "use_case": use_case,
                "metadata": json.dumps(metadata or {}),
                "token_id": auth.token_id if auth.token_id != "internal" else None,
                "created_at": now,
            },
        )
        await session.commit()

    return {"run_id": run_id, "status": "queued", "created_at": now.isoformat()}


async def get_run(auth: AuthContext, run_id: str) -> dict | None:
    """Get a run by ID, scoped to the team."""
    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT id, team_id, status, mode, prompt, use_case,
                       result_answer, result_confidence,
                       result_sources, tools_used, error, metadata,
                       created_at, started_at, completed_at
                FROM agent_runs
                WHERE id = :id AND team_id = :team_id
            """),
            {"id": run_id, "team_id": auth.team_id},
        )
        row = result.fetchone()

    if not row:
        return None

    duration_ms = None
    if row.started_at and row.completed_at:
        duration_ms = int((row.completed_at - row.started_at).total_seconds() * 1000)

    return {
        "run_id": str(row.id),
        "status": row.status,
        "mode": row.mode,
        "prompt": row.prompt,
        "use_case": row.use_case,
        "result": {
            "answer": row.result_answer,
            "confidence": row.result_confidence,
            "sources": row.result_sources or [],
            "tools_used": row.tools_used or [],
        } if row.result_answer else None,
        "error": row.error,
        "metadata": row.metadata or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "duration_ms": duration_ms,
    }


async def list_runs(
    auth: AuthContext,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    """List runs for the team, optionally filtered by status."""
    params: dict = {"team_id": auth.team_id, "limit": limit, "offset": offset}

    status_filter = ""
    if status:
        status_filter = "AND status = :status"
        params["status"] = status

    async with async_session_factory() as session:
        result = await session.execute(
            text(f"""
                SELECT id, status, mode, prompt, use_case,
                       result_confidence, error,
                       created_at, started_at, completed_at
                FROM agent_runs
                WHERE team_id = :team_id {status_filter}
                ORDER BY created_at DESC
                LIMIT :limit OFFSET :offset
            """),
            params,
        )
        rows = result.fetchall()

    runs = []
    for row in rows:
        duration_ms = None
        if row.started_at and row.completed_at:
            duration_ms = int((row.completed_at - row.started_at).total_seconds() * 1000)
        runs.append({
            "run_id": str(row.id),
            "status": row.status,
            "mode": row.mode,
            "prompt": row.prompt[:200],
            "use_case": row.use_case,
            "confidence": row.result_confidence,
            "error": row.error,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "duration_ms": duration_ms,
        })

    return runs


async def cancel_run(auth: AuthContext, run_id: str) -> bool:
    """Cancel a queued or running run."""
    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                UPDATE agent_runs
                SET status = 'cancelled', completed_at = NOW()
                WHERE id = :id AND team_id = :team_id
                  AND status IN ('queued', 'running')
                RETURNING id
            """),
            {"id": run_id, "team_id": auth.team_id},
        )
        await session.commit()
        return result.fetchone() is not None


async def _update_run_status(run_id: str, status: str, **kwargs) -> None:
    """Update run status and optional fields."""
    set_clauses = ["status = :status"]
    params: dict = {"id": run_id, "status": status}

    if "started_at" in kwargs:
        set_clauses.append("started_at = :started_at")
        params["started_at"] = kwargs["started_at"]
    if "completed_at" in kwargs:
        set_clauses.append("completed_at = :completed_at")
        params["completed_at"] = kwargs["completed_at"]
    if "result_answer" in kwargs:
        set_clauses.append("result_answer = :result_answer")
        params["result_answer"] = kwargs["result_answer"]
    if "result_confidence" in kwargs:
        set_clauses.append("result_confidence = :result_confidence")
        params["result_confidence"] = kwargs["result_confidence"]
    if "result_sources" in kwargs:
        set_clauses.append("result_sources = CAST(:result_sources AS jsonb)")
        params["result_sources"] = json.dumps(kwargs["result_sources"])
    if "tools_used" in kwargs:
        set_clauses.append("tools_used = CAST(:tools_used AS jsonb)")
        params["tools_used"] = json.dumps(kwargs["tools_used"])
    if "error" in kwargs:
        set_clauses.append("error = :error")
        params["error"] = kwargs["error"]

    async with async_session_factory() as session:
        await session.execute(
            text(f"UPDATE agent_runs SET {', '.join(set_clauses)} WHERE id = :id"),
            params,
        )
        await session.commit()


# =============================================================================
# Run Execution
# =============================================================================


def _should_use_fast_mode(prompt: str, mode: str) -> bool:
    """Decide whether to use fast RAG or full agent based on query."""
    if mode == "fast":
        return True
    if mode == "agent":
        return False

    # auto mode: use heuristics
    prompt_lower = prompt.lower()
    complex_signals = [
        "compare", "analyze", "summarize across", "create a plan",
        "write", "generate", "build", "step by step",
        "research", "investigate", "deep dive",
    ]
    if any(signal in prompt_lower for signal in complex_signals):
        return False
    if len(prompt) > 500:
        return False
    return True


async def execute_run_fast(run_id: str, team_id: str, prompt: str, use_case: str) -> dict:
    """Execute via fast RAG path (direct learning-engine query, ~2s)."""
    now = datetime.now(timezone.utc)
    await _update_run_status(run_id, "running", started_at=now)

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/query",
                json={
                    "team_id": team_id,
                    "query": prompt,
                    "use_case": use_case,
                    "max_results": 5,
                },
            )
            data = response.json()

        result = data.get("result", {})
        completed = datetime.now(timezone.utc)

        await _update_run_status(
            run_id,
            "completed",
            completed_at=completed,
            result_answer=result.get("answer", ""),
            result_confidence=result.get("confidence", 0.0),
            result_sources=result.get("sources", []),
            tools_used=["rag_query"],
        )

        return {
            "answer": result.get("answer", ""),
            "confidence": result.get("confidence", 0.0),
            "sources": result.get("sources", []),
            "tools_used": ["rag_query"],
        }

    except Exception as e:
        logger.error("fast_run_error", run_id=run_id, error=str(e))
        await _update_run_status(
            run_id, "failed",
            completed_at=datetime.now(timezone.utc),
            error=str(e)[:500],
        )
        raise


async def execute_run_agent(run_id: str, team_id: str, prompt: str, use_case: str) -> dict:
    """Execute via full agent loop (claude-agent-sdk, ~30-60s)."""
    from agent import SessionManager

    now = datetime.now(timezone.utc)
    await _update_run_status(run_id, "running", started_at=now)

    session_manager = SessionManager()
    tools_used = []

    try:
        session = await session_manager.get_or_create(
            session_id=run_id,
            team_id=team_id,
            use_case=use_case,
        )

        result_text = ""
        async for event_str in session.execute(prompt):
            try:
                event_data = json.loads(event_str.split("data: ", 1)[1].split("\n")[0])
                event_type = event_data.get("type", "")
                if event_type == "result":
                    result_text = event_data.get("text", "")
                elif event_type == "tool_start":
                    tools_used.append(event_data.get("tool", ""))
            except (json.JSONDecodeError, IndexError):
                continue

        completed = datetime.now(timezone.utc)
        await _update_run_status(
            run_id,
            "completed",
            completed_at=completed,
            result_answer=result_text,
            result_confidence=0.9 if result_text else 0.0,
            tools_used=tools_used,
        )

        return {
            "answer": result_text,
            "confidence": 0.9 if result_text else 0.0,
            "sources": [],
            "tools_used": tools_used,
        }

    except Exception as e:
        logger.error("agent_run_error", run_id=run_id, error=str(e))
        await _update_run_status(
            run_id, "failed",
            completed_at=datetime.now(timezone.utc),
            error=str(e)[:500],
        )
        raise
    finally:
        await session_manager.remove(run_id)


async def stream_run(
    run_id: str,
    team_id: str,
    prompt: str,
    use_case: str,
    mode: str,
) -> AsyncGenerator[dict, None]:
    """Stream agent run events as SSE."""
    yield {"event": "run_started", "data": json.dumps({"run_id": run_id, "mode": mode})}

    use_fast = _should_use_fast_mode(prompt, mode)

    if use_fast:
        try:
            result = await execute_run_fast(run_id, team_id, prompt, use_case)
            yield {
                "event": "result",
                "data": json.dumps({
                    "answer": result["answer"],
                    "confidence": result["confidence"],
                    "sources": result["sources"],
                }),
            }
        except Exception as e:
            yield {"event": "error", "data": json.dumps({"error": str(e)[:500]})}
    else:
        from agent import SessionManager

        now = datetime.now(timezone.utc)
        await _update_run_status(run_id, "running", started_at=now)

        session_manager = SessionManager()
        tools_used = []
        result_text = ""

        try:
            session = await session_manager.get_or_create(
                session_id=run_id,
                team_id=team_id,
                use_case=use_case,
            )

            async for event_str in session.execute(prompt):
                try:
                    event_data = json.loads(event_str.split("data: ", 1)[1].split("\n")[0])
                    event_type = event_data.pop("type", "thought")

                    if event_type == "tool_start":
                        tools_used.append(event_data.get("tool", ""))
                    if event_type == "result":
                        result_text = event_data.get("text", "")

                    yield {"event": event_type, "data": json.dumps(event_data)}
                except (json.JSONDecodeError, IndexError):
                    continue

            completed = datetime.now(timezone.utc)
            await _update_run_status(
                run_id,
                "completed",
                completed_at=completed,
                result_answer=result_text,
                result_confidence=0.9 if result_text else 0.0,
                tools_used=tools_used,
            )

        except Exception as e:
            logger.error("stream_run_error", run_id=run_id, error=str(e))
            await _update_run_status(
                run_id, "failed",
                completed_at=datetime.now(timezone.utc),
                error=str(e)[:500],
            )
            yield {"event": "error", "data": json.dumps({"error": str(e)[:500]})}
        finally:
            await session_manager.remove(run_id)

    yield {"event": "run_completed", "data": json.dumps({"run_id": run_id})}
