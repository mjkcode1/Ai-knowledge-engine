# Meeting Bot

Recall.ai webhook receiver. Processes meeting transcripts and feeds extracted knowledge to the learning engine.

## Status: STUB

Basic FastAPI server with webhook endpoint. No actual transcript processing implemented.

## How to run

```bash
# Part of docker compose with meetings profile
docker compose --profile meetings up meeting-bot
# or standalone:
cd meeting-bot && uv sync && uv run uvicorn server:app --port 8004 --reload
```

## Key files

| File | Status | Purpose |
|------|--------|---------|
| `server.py` | Stub | Recall.ai webhook receiver |

## What needs to be built (Phase 5)

- Recall.ai webhook event handling (transcript.complete, etc.)
- Speaker grouping and topic extraction (use-case-parameterized)
- Knowledge extraction from transcripts → teaching items
- Summary + action items posted to buddy channel
- Store in MeetingData table via config-service
