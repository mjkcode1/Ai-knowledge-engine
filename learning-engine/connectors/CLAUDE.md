# Connectors — Ingestion Layer

The modular connector system for pulling data from external services into the self-learning knowledge base. See `INGESTION_DESIGN.md` at the repo root for the full architectural vision.

## How it works

```
External APIs (Notion, GitHub, Slack, etc.)
        │
        ▼
   BaseConnector subclass
   (validate → fetch_all or fetch_since)
        │
        ▼
   ConnectorDocument (normalized output)
        │
        ▼
   ConnectorManager (orchestrator)
   - loads integrations from DB
   - instantiates correct connector
   - feeds docs through TeachingInterface
   - updates sync state (last_synced_at, cursor, errors)
        │
        ▼
   Knowledge Base (pgvector)
```

## Three ingestion patterns

| Pattern | How | Used by | Code location |
|---------|-----|---------|---------------|
| **Pull** (scheduled crawl) | We call their API on a timer | Notion, GitHub, Confluence, Jira, Linear | `connectors/*.py` + `connectors/manager.py` |
| **Push** (webhook) | They POST to our endpoint | Circleback, GitHub events | `webhooks/*.py` + `server.py` webhook routes |
| **On-demand** (real-time) | Agent calls API when answering | All (via agent skills) | `agent-service/.claude/skills/` |

## Key files

| File | Purpose |
|------|---------|
| `connectors/base.py` | `BaseConnector` ABC, `ConnectorDocument` dataclass, `retry_async` helper |
| `connectors/errors.py` | Typed errors: `CredentialExpiredError`, `RateLimitError`, `InsufficientPermissionsError`, `CredentialMissingError` |
| `connectors/manager.py` | `ConnectorManager`: loads integrations from DB, runs connectors, updates sync state |
| `connectors/notion.py` | Notion connector: full pagination, block content extraction, handles child pages/databases |
| `connectors/github.py` | GitHub connector: repo tree → prioritize docs → fetch + merged PRs |
| `connectors/confluence.py` | Confluence connector: CQL search, HTML stripping, pagination |
| `connectors/jira.py` | Jira connector: JQL search, ADF content handling |
| `connectors/linear.py` | Linear connector: GraphQL issues query |
| `webhooks/circleback.py` | Circleback webhook: meeting notes, action items, transcript → knowledge |
| `webhooks/github.py` | GitHub webhook: PR merge and issue events → knowledge |
| `pipeline/integration_sync.py` | Thin backward-compat wrapper → delegates to `ConnectorManager` |

## Adding a new pull connector

1. Create `connectors/your_service.py`
2. Subclass `BaseConnector`:
   - `source_type = "your_service"`
   - `validate_credentials(config)` — lightweight API call, raise typed errors
   - `fetch_all(config)` — async generator yielding `ConnectorDocument`
   - `fetch_since(config, last_synced, cursor)` — incremental, returns `(generator, new_cursor)`
3. Register in `connectors/manager.py` `_load_registry()`
4. Add the type to `IntegrationType` enum in `config-service/src/db/models.py`

## Adding a new webhook

1. Create `webhooks/your_service.py` with a handler function
2. Add endpoint in `server.py`: `@app.post("/api/v1/webhook/your_service")`
3. Document the expected payload format in the handler module docstring

## Config dict keys per connector

| Connector | Required config keys |
|-----------|---------------------|
| Notion | `api_key` (integration token) |
| GitHub | `repo` (owner/repo), `token` (optional for public) |
| Confluence | `url` (base URL), `email`, `api_token` |
| Jira | `url` (base URL), `email`, `api_token` |
| Linear | `api_key` |

## Error handling

All connectors raise typed errors from `connectors/errors.py`:

| Error | Meaning | Manager behavior |
|-------|---------|-----------------|
| `CredentialMissingError` | Required config field absent | Sets `status=error`, no retry |
| `CredentialExpiredError` | Token invalid/expired (401) | Sets `status=error`, no retry |
| `InsufficientPermissionsError` | Token lacks scopes (403) | Sets `status=error`, no retry |
| `RateLimitError` | API rate limit (429) | Retries with backoff |
| `ConnectorError` | Other connector failure | Retries, then records error |

## Gotchas

- **Notion manual sharing**: Notion internal integrations require pages to be explicitly shared. Admin must share top-level pages — children inherit access. See `INGESTION_DESIGN.md`.
- **GitHub rate limits**: Unauthenticated requests are limited to 60/hour. Always use a token for production.
- **Confluence CQL**: The `lastModified` filter uses server time, not UTC. Timestamps may be slightly off.
- **Linear GraphQL**: The `"-P14D"` duration format is ISO 8601 period notation. For `fetch_since`, we use ISO timestamp instead.
