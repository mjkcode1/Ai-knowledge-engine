# Config Service

Control plane for the self-learning agents platform. Manages organizations, teams, channels, tokens, knowledge CRUD, and analytics.

## How to run

```bash
# With docker compose (from repo root)
make dev  # starts postgres + config-service + learning-engine + agent-service

# Standalone (needs postgres running)
cd config-service
uv sync
uv run uvicorn src.api.main:app --host 0.0.0.0 --port 8001 --reload
```

## Key files

| File | Purpose |
|------|---------|
| `src/api/main.py` | FastAPI app with all routers mounted |
| `src/db/models.py` | All SQLAlchemy models (Organization, Team, Channel, BuddyChannel, TeamToken, SlackInstallation, KnowledgeNode, KnowledgeEdge, Observation, PendingTeaching, PipelineRun, MeetingData, Integration, UsageEvent) |
| `src/db/database.py` | Async SQLAlchemy engine + session factory |
| `src/core/settings.py` | Pydantic settings from env vars |
| `src/core/hierarchical_config.py` | Deep merge for org→team→channel config inheritance |
| `src/core/use_cases.py` | Use case definitions with full prompt templates |
| `src/middleware/auth.py` | Bearer token + X-Team-ID header auth |
| `src/api/routes/channels.py` | Channel + buddy channel CRUD (most complex route) |
| `src/api/routes/knowledge.py` | Knowledge node CRUD + search |
| `src/api/routes/teaching.py` | Pending teaching review queue |
| `src/api/routes/analytics.py` | UsageEvent recording + summary queries |
| `src/api/routes/tokens.py` | API token create/revoke |
| `src/api/routes/config.py` | Team config with effective (merged) view |
| `src/api/routes/installations.py` | Slack OAuth installation storage |
| `alembic/env.py` | Async Alembic migration config |

## Database

PostgreSQL with pgvector. Models use async SQLAlchemy 2.0 mapped_column style. All UUIDs, all timestamps with timezone. The `knowledge_nodes` table has a `Vector(1536)` column for embeddings.

## Auth model

Two auth mechanisms:
1. **Bearer token**: External API clients. Token hash stored in `team_tokens` table. `Authorization: Bearer sla_...`
2. **X-Team-ID header**: Internal service-to-service. Trusted, no token required.

## Patterns

- All routes return `{"success": bool, "result": ..., "error": "..."}`.
- Every user-facing action records a `UsageEvent`. See `src/api/routes/analytics.py`.
- Config hierarchy: org config → team config → channel config. Deep merge with dicts merging recursively and lists replacing entirely.
- Use case definitions in `use_cases.py` drive ALL LLM prompts in the system.

## What needs work

- Alembic initial migration never generated
- Routes need better error handling and input validation
- No request ID middleware yet
- No config caching (every request hits DB)
- Port richer patterns from IncidentFox `config_service/` (see CURSOR_PORTING_PROMPT.md)
