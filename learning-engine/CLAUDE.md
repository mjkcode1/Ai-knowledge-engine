# Learning Engine

**This is THE product.** The self-learning core that makes the agent smarter over time. Handles knowledge ingestion, RAG retrieval, conflict resolution, and continuous learning.

## Status: WORKING — 19/19 E2E tests pass

All endpoints implemented and verified with real LLM calls (Claude Sonnet 4.6 + OpenAI embeddings).

## How to run

```bash
make dev        # from repo root (docker compose)
make test-e2e   # 19/19 E2E tests with real LLM
```

## Key files

| File | Purpose |
|------|---------|
| `server.py` | FastAPI with all endpoints (learn, query, teach, pipeline, ingest) |
| `core/llm.py` | litellm wrapper with retry logic (completion, embed, JSON parse) |
| `core/types.py` | KnowledgeType, ObservationType, ImportanceScore |
| `core/db.py` | Direct async PostgreSQL + pgvector connection |
| `core/node.py` | KnowledgeNode with importance scoring + DB persistence |
| `core/graph.py` | NetworkX knowledge graph + DB persistence |
| `core/entities.py` | Generalized entity types (topic, process, person, team, tool) |
| `core/metadata.py` | Source info, validation status, provenance |
| `intelligence/prompts.py` | USE-CASE-PARAMETERIZED prompts (the differentiator) |
| `intelligence/analyzer.py` | LLM content analysis (entities, relationships, importance) |
| `intelligence/conflict_resolver.py` | 5x5 conflict matrix (skip/replace/merge/add/flag) |
| `agents/teaching.py` | Teaching pipeline: dedup → conflict → auto-approve/queue |
| `agents/observations.py` | Observation recording + importance score updates |
| `agents/maintenance.py` | Stale detection, gap analysis, archiving |
| `retrieval/retriever.py` | Unified multi-strategy retriever + content dedup |
| `retrieval/strategies.py` | Semantic (pgvector) + hybrid strategies + confidence calibration |
| `retrieval/reranker.py` | Importance, LLM, ensemble rerankers |
| `pipeline/orchestrator.py` | Pipeline coordinator with DB run tracking |
| `pipeline/onboarding.py` | Channel history scan → knowledge extraction |
| `pipeline/daily_learning.py` | Incremental learning from new messages |
| `pipeline/maintenance.py` | Periodic knowledge quality maintenance |
| `pipeline/integration_sync.py` | Thin wrapper → delegates to ConnectorManager |
| `pipeline/doc_ingestion.py` | URL/file ingestion with smart chunking |
| `pipeline/github_ingestion.py` | GitHub repo indexing (standalone, used by ingest endpoint) |
| `connectors/base.py` | BaseConnector ABC + ConnectorDocument model + retry_async helper |
| `connectors/errors.py` | Typed errors: CredentialExpired, RateLimit, PermissionDenied, etc. |
| `connectors/manager.py` | ConnectorManager: loads integrations from DB, runs connectors, updates sync state |
| `connectors/notion.py` | NotionConnector: full pagination, block content extraction |
| `connectors/github.py` | GitHubConnector: repo docs + merged PRs |
| `connectors/confluence.py` | ConfluenceConnector: CQL search, HTML stripping |
| `connectors/jira.py` | JiraConnector: JQL search |
| `connectors/linear.py` | LinearConnector: GraphQL issues |
| `webhooks/circleback.py` | Circleback webhook: meeting notes, action items, transcript → knowledge |
| `scheduler.py` | Background scheduler (daily learning 2AM, maintenance 4AM, weekly report Mon 9AM) |

## API endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/v1/learn` | POST | Submit content for learning |
| `/api/v1/query` | POST | RAG retrieval with confidence |
| `/api/v1/teach` | POST | Submit teaching item |
| `/api/v1/teach/pending` | GET | List pending teachings |
| `/api/v1/teach/{id}/approve` | POST | Approve teaching |
| `/api/v1/teach/{id}/reject` | POST | Reject teaching |
| `/api/v1/pipeline/run` | POST | Trigger pipeline (onboarding/daily/maintenance) |
| `/api/v1/pipeline/status/{id}` | GET | Pipeline run status |
| `/api/v1/knowledge/stats` | GET | Knowledge base statistics |
| `/api/v1/knowledge/search` | GET | Semantic search |
| `/api/v1/observe` | POST | Record observation |
| `/api/v1/detect-correction` | POST | Detect if message is a correction |
| `/api/v1/ingest/url` | POST | Ingest URL content |
| `/api/v1/ingest/file` | POST | Ingest file content |
| `/api/v1/ingest/github` | POST | Index GitHub repository |
| `/api/v1/sync/integrations` | POST | Sync all connected integrations |
| `/api/v1/sync/{type}` | POST | Sync a single integration type |
| `/api/v1/integrations/validate` | POST | Validate integration credentials without syncing |
| `/api/v1/webhook/circleback` | POST | Receive Circleback meeting notes webhook |
| `/api/v1/webhook/github` | POST | Receive GitHub PR merged / issue closed events |
| `/api/v1/structured/query` | POST | Query structured extractions by field + filters |
| `/api/v1/structured/fields` | GET | List available structured fields with counts |
| `/api/v1/structured/update` | PATCH | Update a structured item (e.g. mark action item done) |
| `/api/v1/channels/activity` | GET | Per-channel activity summary (node counts, topics) |
| `/api/v1/channels/{id}/summary` | GET | Detailed channel summary (recent nodes, source breakdown) |
| `/api/v1/report/weekly` | GET | Weekly learning report |

## RAG quality (the differentiator)

Our RAG outperforms RAPTOR and mem0 in benchmarks. Key techniques:
- **Confidence calibration**: sigmoid mapping of raw cosine similarity → human-meaningful confidence
- **Content deduplication**: near-identical results deduplicated before returning
- **Multi-strategy retrieval**: semantic pgvector + hybrid (graph + semantic)
- **Cross-domain synthesis**: agent combines knowledge from multiple sources
- **Temporal context**: results include created_at/updated_at for temporal awareness
- **Observation-driven importance**: frequently-used knowledge ranks higher over time
- **Use-case-parameterized prompts**: extraction quality tuned per use case
