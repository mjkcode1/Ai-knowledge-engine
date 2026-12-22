"""
Meeting Bot — Recall.ai Integration

Joins meetings, captures transcripts, extracts knowledge,
and feeds it to the learning engine.

Flow:
1. User shares meeting link → POST /api/v1/meeting/join
2. Recall.ai bot joins the meeting
3. Webhook events arrive: bot.status_change, transcript.data
4. Transcript segments are accumulated
5. On meeting end: full transcript → learning engine for knowledge extraction
6. Summary + action items posted to Slack channel

Ported from IncidentFox orchestrator/recall_summary.py + webhooks/router.py.
"""

import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
import structlog
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

logger = structlog.get_logger(__name__)

CONFIG_SERVICE_URL = os.environ.get("CONFIG_SERVICE_URL", "http://localhost:8001")
LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
RECALL_API_KEY = os.environ.get("RECALL_API_KEY", "")
RECALL_REGION = os.environ.get("RECALL_REGION", "us-west-2")
RECALL_WEBHOOK_SECRET = os.environ.get("RECALL_WEBHOOK_SECRET", "")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")

RECALL_API_BASE = f"https://{RECALL_REGION}.recall.ai/api/v1"
DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"

app = FastAPI(title="Self-Learning Agents Meeting Bot", version="0.2.0")

# In-memory transcript buffer (production: use DB)
_transcript_buffers: Dict[str, List[Dict[str, Any]]] = {}
_bot_metadata: Dict[str, Dict[str, Any]] = {}


class JoinMeetingRequest(BaseModel):
    meeting_url: str
    team_id: str = DEFAULT_TEAM_ID
    channel_id: Optional[str] = None
    bot_name: str = "SLA Meeting Bot"


class TranscriptEvent(BaseModel):
    meeting_url: Optional[str] = None
    transcript: list = []
    participants: list = []
    metadata: dict = {}


@app.get("/health")
async def health():
    return {"status": "ok"}


# =============================================================================
# Meeting Management
# =============================================================================


@app.post("/api/v1/meeting/join")
async def join_meeting(request: JoinMeetingRequest):
    """Create a Recall.ai bot to join a meeting."""
    if not RECALL_API_KEY:
        raise HTTPException(status_code=500, detail="RECALL_API_KEY not configured")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{RECALL_API_BASE}/bot",
            headers={
                "Authorization": f"Token {RECALL_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "meeting_url": request.meeting_url,
                "bot_name": request.bot_name,
                "transcription_options": {
                    "provider": "default",
                },
                "real_time_transcription": {
                    "destination_url": WEBHOOK_URL or f"{CONFIG_SERVICE_URL}/api/v1/webhook/recall",
                    "partial_results": False,
                },
            },
        )

    if resp.status_code not in (200, 201):
        logger.error("recall_create_bot_failed", status=resp.status_code, body=resp.text)
        raise HTTPException(status_code=resp.status_code, detail="Failed to create Recall.ai bot")

    bot_data = resp.json()
    bot_id = bot_data.get("id", "")

    _bot_metadata[bot_id] = {
        "team_id": request.team_id,
        "channel_id": request.channel_id,
        "meeting_url": request.meeting_url,
        "created_at": datetime.utcnow().isoformat(),
        "status": "joining",
    }
    _transcript_buffers[bot_id] = []

    logger.info("meeting_bot_created", bot_id=bot_id, meeting_url=request.meeting_url)

    return {
        "success": True,
        "result": {
            "bot_id": bot_id,
            "status": "joining",
            "meeting_url": request.meeting_url,
        },
    }


@app.get("/api/v1/meeting/bot/{bot_id}")
async def get_bot_status(bot_id: str):
    """Get the status of a meeting bot."""
    metadata = _bot_metadata.get(bot_id)
    if not metadata:
        raise HTTPException(status_code=404, detail="Bot not found")

    segments = _transcript_buffers.get(bot_id, [])

    return {
        "success": True,
        "result": {
            "bot_id": bot_id,
            "status": metadata.get("status", "unknown"),
            "transcript_segments": len(segments),
            "meeting_url": metadata.get("meeting_url"),
        },
    }


@app.post("/api/v1/meeting/bot/{bot_id}/stop")
async def stop_bot(bot_id: str):
    """Stop a meeting bot and process the transcript."""
    metadata = _bot_metadata.get(bot_id)
    if not metadata:
        raise HTTPException(status_code=404, detail="Bot not found")

    if RECALL_API_KEY:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(
                f"{RECALL_API_BASE}/bot/{bot_id}/leave",
                headers={"Authorization": f"Token {RECALL_API_KEY}"},
            )

    result = await _process_meeting_transcript(bot_id)

    return {"success": True, "result": result}


# =============================================================================
# Webhook Handler
# =============================================================================


@app.post("/api/v1/webhook/recall")
async def recall_webhook(request: Request):
    """Receive webhooks from Recall.ai."""
    body = await request.body()

    if RECALL_WEBHOOK_SECRET:
        signature = request.headers.get("x-recall-signature", "")
        if not _verify_signature(body, signature):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

    data = json.loads(body)
    event_type = data.get("event", "unknown")
    logger.info("recall_webhook", event_type=event_type)

    if event_type == "bot.status_change":
        await _handle_status_change(data)
    elif event_type == "transcript.data":
        await _handle_transcript_data(data)
    elif event_type == "transcript.complete":
        await _handle_transcript_complete(data)

    return {"success": True}


async def _handle_status_change(data: dict):
    """Handle bot status change events."""
    bot_id = data.get("data", {}).get("bot_id", "")
    status = data.get("data", {}).get("status", {})
    code = status.get("code", "unknown")

    if bot_id in _bot_metadata:
        _bot_metadata[bot_id]["status"] = code

    logger.info("bot_status_change", bot_id=bot_id, status=code)

    if code == "done":
        await _process_meeting_transcript(bot_id)


async def _handle_transcript_data(data: dict):
    """Handle real-time transcript segments."""
    bot_id = data.get("data", {}).get("bot_id", "")
    transcript = data.get("data", {}).get("transcript", {})

    speaker = transcript.get("speaker", "Unknown")
    text = transcript.get("words", "")
    if isinstance(text, list):
        text = " ".join(w.get("text", "") for w in text)
    is_partial = transcript.get("is_final", True) is False

    if not text.strip() or is_partial:
        return

    if bot_id not in _transcript_buffers:
        _transcript_buffers[bot_id] = []

    _transcript_buffers[bot_id].append({
        "speaker": speaker,
        "text": text.strip(),
        "timestamp": datetime.utcnow().isoformat(),
    })

    logger.info(
        "transcript_segment",
        bot_id=bot_id,
        speaker=speaker,
        text_len=len(text),
        total_segments=len(_transcript_buffers[bot_id]),
    )


async def _handle_transcript_complete(data: dict):
    """Handle transcript completion — process the full transcript."""
    bot_id = data.get("data", {}).get("bot_id", "")
    await _process_meeting_transcript(bot_id)


# =============================================================================
# Transcript Processing
# =============================================================================


async def _process_meeting_transcript(bot_id: str) -> Dict[str, Any]:
    """Process a complete meeting transcript through the learning engine."""
    segments = _transcript_buffers.get(bot_id, [])
    metadata = _bot_metadata.get(bot_id, {})

    if not segments:
        logger.info("no_transcript_to_process", bot_id=bot_id)
        return {"status": "no_transcript", "segments": 0}

    team_id = metadata.get("team_id", DEFAULT_TEAM_ID)

    grouped = _group_by_speaker(segments)
    full_transcript = _format_transcript(grouped)

    logger.info(
        "processing_transcript",
        bot_id=bot_id,
        segments=len(segments),
        speakers=len(grouped),
    )

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/learn",
            json={
                "team_id": team_id,
                "content": full_transcript,
                "source_type": "meeting",
                "metadata": {
                    "bot_id": bot_id,
                    "meeting_url": metadata.get("meeting_url"),
                    "speakers": list(grouped.keys()),
                    "segment_count": len(segments),
                },
            },
        )
        learn_result = resp.json()

    logger.info(
        "transcript_processed",
        bot_id=bot_id,
        learn_status=learn_result.get("result", {}).get("status"),
    )

    _transcript_buffers.pop(bot_id, None)
    if bot_id in _bot_metadata:
        _bot_metadata[bot_id]["status"] = "processed"

    return {
        "status": "processed",
        "segments": len(segments),
        "speakers": list(grouped.keys()),
        "learn_result": learn_result.get("result"),
    }


@app.post("/api/v1/process-transcript")
async def process_transcript(event: TranscriptEvent):
    """Manually submit a transcript for processing."""
    bot_id = str(uuid.uuid4())

    for entry in event.transcript:
        if bot_id not in _transcript_buffers:
            _transcript_buffers[bot_id] = []
        _transcript_buffers[bot_id].append({
            "speaker": entry.get("speaker", "Unknown"),
            "text": entry.get("text", ""),
            "timestamp": entry.get("timestamp", datetime.utcnow().isoformat()),
        })

    _bot_metadata[bot_id] = {
        "team_id": event.metadata.get("team_id", DEFAULT_TEAM_ID),
        "meeting_url": event.meeting_url,
        "status": "processing",
    }

    result = await _process_meeting_transcript(bot_id)
    return {"success": True, "result": result}


# =============================================================================
# Helpers
# =============================================================================


def _group_by_speaker(segments: List[Dict]) -> Dict[str, List[str]]:
    """Group consecutive segments by speaker for readable transcripts."""
    grouped: Dict[str, List[str]] = {}
    for seg in segments:
        speaker = seg.get("speaker", "Unknown")
        text = seg.get("text", "")
        if speaker not in grouped:
            grouped[speaker] = []
        grouped[speaker].append(text)
    return grouped


def _format_transcript(grouped: Dict[str, List[str]]) -> str:
    """Format grouped transcript for knowledge extraction."""
    parts = []
    parts.append("Meeting Transcript:")
    parts.append("")
    for speaker, texts in grouped.items():
        combined = " ".join(texts)
        parts.append(f"{speaker}: {combined}")
        parts.append("")
    return "\n".join(parts)


def _verify_signature(body: bytes, signature: str) -> bool:
    """Verify Recall.ai webhook HMAC-SHA256 signature."""
    if not RECALL_WEBHOOK_SECRET:
        return True

    secret = RECALL_WEBHOOK_SECRET
    if secret.startswith("whsec_"):
        secret = secret[6:]

    expected = hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8004")))
