# Slack Bot

Slack UI layer. Handles OAuth, setup modals, chat routing, buddy escalation, and real-time message streaming.

## How to run

```bash
# With docker compose (from repo root) — needs SLACK_BOT_TOKEN + SLACK_APP_TOKEN in .env
make dev-slack

# Standalone (Socket Mode for local dev)
cd slack-bot
uv sync
SLACK_BOT_TOKEN=xoxb-... SLACK_APP_TOKEN=xapp-... uv run python app.py
```

## Key files

| File | Status | Purpose |
|------|--------|---------|
| `app.py` | Working | Bolt app with OAuth + Socket Mode, App Home, `/sla-settings` command |
| `setup_handler.py` | Working | 2-step setup modal (use case + buddy selection), buddy channel creation |
| `chat_handler.py` | Basic | @mention + DM handling. Missing: SSE streaming, correction detection, buddy escalation |
| `config_client.py` | Basic | Config-service HTTP client. Needs richer version (IncidentFox has 1368-line version) |
| `installation_store.py` | Working | Slack OAuth token storage backed by config-service |

## Files to create (Phase 3)

| File | Port from (IncidentFox) | Purpose |
|------|-------------------------|---------|
| `stream_handler.py` | `slack-bot/stream_handler.py` (765 lines) | SSE stream consumer from agent-service |
| `message_builder.py` | `slack-bot/message_builder.py` (1194 lines) | Rich Block Kit message formatting |

## Setup flow

1. Bot added to channel → `member_joined_channel` event
2. Ephemeral message: "Let's set up!"
3. Modal Step 1: Use case dropdown (helpdesk/engineering/onboarding/custom)
4. Modal Step 2: Buddy selection (multi-select from channel members, recommend 3-5)
5. On submit: create channel in config-service → create private buddy channel → trigger onboarding
6. Progress message updates in-place (R1)
7. Suggested questions on completion (R2)

## What needs work

- `chat_handler.py`: Need SSE streaming from agent-service, correction detection (R4), buddy escalation (R3), question detection for channel messages (R7)
- `config_client.py`: Port richer version from IncidentFox (caching, retry, richer API coverage)
- `setup_handler.py`: Need onboarding progress updates (R1), suggested questions (R2)
- `app.py`: Need real App Home with channel stats, working `/sla-settings` reconfiguration
- Weekly learning report (R8)

## Patterns

- All Slack API calls are async (`await client.chat_postMessage(...)`)
- Config-service lookups via `config_client.py` (never direct DB access)
- Bot token per workspace stored in config-service (multi-tenant)
- Use `structlog` for all logging
