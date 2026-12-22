# Agent Service

The **single public API surface** for the self-learning agents platform. External systems authenticate with Bearer tokens and can create agent runs, query knowledge, teach facts, and ingest documents.

Also serves as the agentic AI layer powered by `claude-agent-sdk` (same SDK as Claude Code).

## How to run

```bash
make dev        # from repo root (docker compose)
# Or standalone:
cd agent-service && uv sync && uv run uvicorn server:app --host 0.0.0.0 --port 8003 --reload
```

## API Documentation

Interactive docs available at:
- **Swagger UI**: http://localhost:8003/docs
- **ReDoc**: http://localhost:8003/redoc

## Architecture

Two layers:
1. **Public API**: Bearer token auth, agent runs, knowledge proxy endpoints
2. **Agent**: `claude-agent-sdk` (`ClaudeSDKClient`) — agentic loop with tool use

The API validates tokens against the `team_tokens` table (shared with config-service), then either runs agent sessions directly or proxies to learning-engine for knowledge operations.

## Key files

| File | Purpose |
|------|---------|
| `server.py` | FastAPI app: runs API, knowledge proxy, legacy chat, OpenAPI docs |
| `runs.py` | Agent run lifecycle: create, execute (fast/agent), stream, cancel |
| `agent.py` | `AgentSession` using `ClaudeSDKClient`, hooks, permissions |
| `events.py` | SSE event protocol (thought/tool_start/tool_end/result/error) |
| `core/auth.py` | Bearer token validation against team_tokens table |
| `core/db.py` | Direct DB connection for agent_runs table |

### Scripts (tools the agent calls via Bash)

| Script | Purpose |
|--------|---------|
| `scripts/query_knowledge.py` | RAG query with confidence + temporal metadata |
| `scripts/search_knowledge.py` | Semantic search over knowledge nodes |
| `scripts/teach_knowledge.py` | Teach the agent new information |
| `scripts/knowledge_stats.py` | Knowledge base health check |
| `scripts/ingest_url.py` | Ingest a URL into the knowledge base |
| `scripts/weekly_report.py` | Weekly learning activity report |

### Skills (auto-discovered from `.claude/skills/`)

Each skill has a `SKILL.md` (frontmatter + methodology) and `scripts/` with Python scripts the agent invokes via Bash.

| Skill | Use Cases | Purpose |
|-------|-----------|---------|
| `knowledge-base` | all | Query, search, teach, manage knowledge base |
| `github-code` | engineering | Code search, file reading, PR review, branch/commit ops |
| `slack-comms` | all | Message search, channel history, posting |
| `jira-tasks` | helpdesk, engineering | Jira issue management (JQL) |
| `linear-tasks` | chief_of_staff, engineering | Linear issue management |
| `notion-docs` | chief_of_staff, engineering_onboarding | Notion page search and reading |
| `confluence-docs` | engineering, engineering_onboarding | Confluence page search (CQL) |
| `document-ingestion` | all | Ingest URLs and documents |
| `team-context` | all | Team structure, processes, decisions |
| `infrastructure-kubernetes` | engineering | K8s debugging: pods, events, logs, resources |
| `aws-troubleshoot` | engineering | AWS troubleshooting: EC2, ECS, Lambda, CloudWatch, RDS |
| `deployment-correlation` | engineering | Correlate incidents with deployments and code changes |
| `observability` | engineering | Log/metric/trace analysis methodology |
| `database-postgresql` | engineering | PostgreSQL inspection, queries, locks, replication |

### Use-Case-Specific Agent Behavior

The agent adapts its persona, skill prioritization, and methodology based on the channel's use case. Configuration lives in `USE_CASE_CONFIGS` in `agent.py`. Supported use cases: `helpdesk`, `engineering`, `engineering_onboarding`, `chief_of_staff`, `custom`.

## Public API Endpoints

### Agent Runs

| Endpoint | Method | Auth Scope | Purpose |
|----------|--------|------------|---------|
| `/api/v1/runs` | POST | `agent:invoke` | Create and execute an agent run (sync or streaming) |
| `/api/v1/runs` | GET | `agent:invoke` | List runs (paginated, filterable) |
| `/api/v1/runs/{run_id}` | GET | `agent:invoke` | Get run status + result |
| `/api/v1/runs/{run_id}/cancel` | POST | `agent:invoke` | Cancel a queued/running run |

### Knowledge

| Endpoint | Method | Auth Scope | Purpose |
|----------|--------|------------|---------|
| `/api/v1/knowledge/query` | POST | `knowledge:read` | RAG query with confidence + sources |
| `/api/v1/knowledge/search` | GET | `knowledge:read` | Semantic search over knowledge base |
| `/api/v1/knowledge/teach` | POST | `knowledge:write` | Teach a new fact |
| `/api/v1/knowledge/ingest` | POST | `knowledge:write` | Ingest document (URL or raw text) |
| `/api/v1/knowledge/stats` | GET | `knowledge:read` | Knowledge base statistics |

### Legacy Chat (internal use)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/v1/chat` | POST | Interactive chat (SSE streaming, used by slack-bot/web-ui) |
| `/api/v1/answer` | POST | Answer an agent question |
| `/api/v1/interrupt/{session_id}` | POST | Interrupt agent execution |
| `/api/v1/detect-correction` | POST | Detect if message is a correction |

## Authentication

Two auth mechanisms:
1. **Bearer token** (external API): `Authorization: Bearer sla_xxx` — validates against `team_tokens` table
2. **X-Team-ID header** (internal): Trusted, for service-to-service calls

### Token Scopes

| Scope | Grants |
|-------|--------|
| `agent:invoke` | Create and manage agent runs |
| `knowledge:read` | Query and search knowledge base |
| `knowledge:write` | Teach, ingest, and modify knowledge |
| `config:read` | Read team configuration |
| `config:write` | Modify team configuration |

## Run Modes

| Mode | Speed | Use Case |
|------|-------|----------|
| `fast` | ~2s | Direct RAG query via learning-engine. Simple factual questions. |
| `agent` | ~30-60s | Full agentic loop with claude-agent-sdk. Complex multi-step tasks. |
| `auto` | varies | Service decides based on query complexity heuristics. |

## Example Usage

```bash
# Create API token
curl -X POST http://localhost:8001/api/v1/tokens/ \
  -H "X-Team-ID: YOUR_TEAM_ID" \
  -H "Content-Type: application/json" \
  -d '{"name": "my-integration"}'

# Run a query (fast mode)
curl -X POST http://localhost:8003/api/v1/runs \
  -H "Authorization: Bearer sla_YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "What is our pricing strategy?", "mode": "fast"}'

# Stream agent execution
curl -N -X POST http://localhost:8003/api/v1/runs \
  -H "Authorization: Bearer sla_YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Analyze our competitive landscape", "mode": "agent", "stream": true}'

# Query knowledge directly
curl -X POST http://localhost:8003/api/v1/knowledge/query \
  -H "Authorization: Bearer sla_YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query": "Who are our competitors?"}'

# Teach a fact
curl -X POST http://localhost:8003/api/v1/knowledge/teach \
  -H "Authorization: Bearer sla_YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"content": "Our pricing is $49/mo for starter, $199/mo for pro", "source": "pricing page"}'
```
