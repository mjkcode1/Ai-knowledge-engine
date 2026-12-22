"""
Chat Handler — Message Handling + Agent Service Routing

Handles:
- @mentions: Always respond
- DMs: Always respond
- Channel messages: LLM classifies if it's a question
- Streams response from agent-service via SSE
- Correction detection in threads
- Buddy escalation when confidence < threshold
- Records UsageEvent + Observation on every interaction
"""

import json
import os
import re
from typing import Optional

import httpx
import structlog
from slack_bolt import App

from config_client import ConfigClient
from message_builder import build_answer_blocks, build_escalation_message
from stream_handler import StreamHandler

logger = structlog.get_logger(__name__)
config_client = ConfigClient()

AGENT_SERVICE_URL = os.environ.get("AGENT_SERVICE_URL", "http://localhost:8003")
LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")

ESCALATION_CONFIDENCE_THRESHOLD = 0.3
MAX_ESCALATIONS_PER_HOUR = 5
_escalation_counts = {}


def register_chat_handlers(app: App):
    """Register message and mention handlers."""

    @app.event("app_mention")
    async def handle_mention(event, client, context, say):
        """Handle @mentions — always respond."""
        channel_id = event.get("channel")
        user_id = event.get("user")
        text = event.get("text", "")
        thread_ts = event.get("thread_ts") or event.get("ts")

        bot_user_id = context.get("bot_user_id", "")
        clean_text = text.replace(f"<@{bot_user_id}>", "").strip()

        if not clean_text:
            await say(
                text="How can I help? Ask me a question about this channel's topics.",
                thread_ts=thread_ts,
            )
            return

        await _handle_question(client, channel_id, user_id, clean_text, thread_ts)

    @app.event("message")
    async def handle_message(event, client, context):
        """Handle DMs, channel messages, and file uploads."""
        subtype = event.get("subtype")

        # Handle file uploads
        if subtype == "file_share" or event.get("files"):
            await _handle_file_upload(client, event)
            return

        if subtype:
            return

        channel_type = event.get("channel_type", "")
        channel_id = event.get("channel")
        user_id = event.get("user")
        text = event.get("text", "")
        thread_ts = event.get("thread_ts") or event.get("ts")

        if channel_type == "im":
            await _handle_question(client, channel_id, user_id, text, thread_ts)
            return

        if event.get("thread_ts"):
            await _check_for_correction(client, channel_id, user_id, text, event)
            return

        # Check for proactive context surfacing on non-question messages
        await _maybe_surface_context(client, channel_id, text)

        is_question = await _detect_question(text, channel_id)
        if is_question:
            await _handle_question(client, channel_id, user_id, text, thread_ts)

    @app.action("feedback_positive")
    async def handle_positive_feedback(ack, body, client):
        """Handle positive feedback button click."""
        await ack()
        await _record_feedback(body, positive=True)

    @app.action("feedback_negative")
    async def handle_negative_feedback(ack, body, client):
        """Handle negative feedback button click."""
        await ack()
        await _record_feedback(body, positive=False)

    @app.action("escalation_correct")
    async def handle_escalation_correct(ack, body, client):
        """Buddy confirms the answer was correct."""
        await ack()
        await client.chat_postMessage(
            channel=body["channel"]["id"],
            thread_ts=body["message"]["ts"],
            text=":white_check_mark: Answer confirmed as correct.",
        )

    @app.action("escalation_correct_teach")
    async def handle_escalation_teach(ack, body, client):
        """Buddy wants to correct and teach."""
        await ack()
        await client.chat_postMessage(
            channel=body["channel"]["id"],
            thread_ts=body["message"]["ts"],
            text="Please reply in this thread with the correct answer. I'll learn from it!",
        )

    @app.action("escalation_wrong")
    async def handle_escalation_wrong(ack, body, client):
        """Buddy marks the answer as wrong."""
        await ack()
        await client.chat_postMessage(
            channel=body["channel"]["id"],
            thread_ts=body["message"]["ts"],
            text=":x: Answer marked as incorrect. Please reply with the correct information so I can learn.",
        )


AGENT_MODE_PATTERNS = [
    r"review\s+(pr|pull\s*request|merge\s*request)",
    r"github\.com/.+/pull/\d+",
    r"check\s+(pods?|deployment|k8s|kubernetes|cluster)",
    r"debug\s+(pod|service|deploy|infra|production)",
    r"what.*(deployed|changed)\s+(recently|today|last)",
    r"(list|describe|get)\s+(pods?|nodes?|services?)",
    r"(slow|long.running)\s+quer",
    r"check\s+(locks?|replication|database)",
    r"create\s+(branch|pr|pull\s*request)",
    r"(investigate|troubleshoot|diagnose)",
    r"cloudwatch|aws\s+(logs?|ecs|ec2|rds)",
    r"rollback|rollout",
]


def _needs_agent_mode(text: str) -> bool:
    """Detect if a message requires agentic mode (real tool use) vs fast RAG."""
    text_lower = text.lower()
    for pattern in AGENT_MODE_PATTERNS:
        if re.search(pattern, text_lower):
            return True
    return False


async def _run_agent_mode(
    client, channel_id: str, msg_ts: str, thread_ts: str,
    team_id: str, use_case: str, text: str,
):
    """Execute an agent run and post the result back to Slack."""
    await client.chat_update(
        channel=channel_id,
        ts=msg_ts,
        text=":robot_face: Working on it... this may take a minute or two.",
    )

    try:
        async with httpx.AsyncClient(timeout=300.0) as http_client:
            run_resp = await http_client.post(
                f"{AGENT_SERVICE_URL}/api/v1/runs",
                json={
                    "prompt": text,
                    "mode": "agent",
                    "use_case": use_case,
                    "stream": False,
                },
                headers={"X-Team-ID": team_id},
            )
            run_data = run_resp.json()

        result = run_data.get("result", {})
        answer = result.get("answer", "")
        status = result.get("status", "unknown")
        tools = result.get("tools_used", [])

        if not answer and status == "failed":
            error = run_data.get("error", "Unknown error")
            answer = f"Agent run failed: {error}"

        if not answer:
            answer = "Agent completed but returned no output."

        tool_summary = f" | Tools: {', '.join(tools[:5])}" if tools else ""

        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": answer[:3000]}},
            {
                "type": "context",
                "elements": [{
                    "type": "mrkdwn",
                    "text": f":robot_face: Agent mode{tool_summary}",
                }],
            },
        ]

        await client.chat_update(
            channel=channel_id,
            ts=msg_ts,
            text=answer[:3000],
            blocks=blocks,
        )
        return answer

    except httpx.TimeoutException:
        await client.chat_update(
            channel=channel_id,
            ts=msg_ts,
            text=":warning: Agent timed out after 5 minutes. The task may still be running — check back shortly.",
        )
        return ""
    except Exception as e:
        logger.error(f"agent_mode_error: {e}")
        await client.chat_update(
            channel=channel_id,
            ts=msg_ts,
            text=f":x: Agent error: {str(e)[:200]}",
        )
        return ""


async def _handle_question(
    client, channel_id: str, user_id: str, text: str, thread_ts: str
):
    """
    Tiered response strategy:
    1. Check if message needs agentic mode (PR review, K8s debug, etc.)
    2. If yes, route to agent-service runs API (full tool use, ~1-5 min)
    3. If no, fast RAG path (~2s) via learning-engine
    """
    channel_config = await config_client.get_channel_by_external_id("slack", channel_id)

    team_id = "00000000-0000-0000-0000-000000000002"
    use_case = "helpdesk"
    internal_channel_id = None

    team_description = ""
    if channel_config:
        team_id = channel_config.get("team_id", team_id)
        use_case = channel_config.get("use_case", "helpdesk")
        internal_channel_id = channel_config.get("id")
        team_description = channel_config.get("use_case_description", "") or ""

    # Get thread context for follow-up questions
    conversation_history = []
    if thread_ts:
        try:
            thread = await client.conversations_replies(
                channel=channel_id, ts=thread_ts, limit=10
            )
            for msg in thread.get("messages", [])[-6:]:
                role = "assistant" if msg.get("bot_id") or msg.get("app_id") else "user"
                conversation_history.append({"role": role, "content": msg.get("text", "")[:500]})
        except Exception:
            pass

    thinking_msg = await client.chat_postMessage(
        channel=channel_id,
        thread_ts=thread_ts,
        text=":hourglass_flowing_sand: Thinking...",
    )
    msg_ts = thinking_msg["ts"]

    # Route to agent mode if the message needs real tool use
    if _needs_agent_mode(text):
        logger.info("routing_to_agent_mode", text=text[:100], use_case=use_case)
        answer = await _run_agent_mode(
            client, channel_id, msg_ts, thread_ts, team_id, use_case, text,
        )
        try:
            await config_client.record_event(
                team_id, "question_answered",
                {"query": text[:200], "confidence": 0.9, "user_id": user_id, "mode": "agent"},
                channel_id=internal_channel_id,
            )
        except Exception:
            pass
        return

    try:
        # Fast RAG path (~2 seconds)
        async with httpx.AsyncClient(timeout=15.0) as http_client:
            rag_resp = await http_client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/query",
                json={
                    "team_id": team_id,
                    "query": text,
                    "use_case": use_case,
                    "max_results": 5,
                },
            )
            rag_data = rag_resp.json()

        rag_result = rag_data.get("result", {})
        confidence = rag_result.get("confidence", 0.0)
        sources = rag_result.get("sources", [])
        relevant_sources = [s for s in sources if s.get("score", 0) > 0.3]

        if relevant_sources and confidence > 0.35:
            context_parts = []
            for i, src in enumerate(relevant_sources[:3], 1):
                src_text = src.get("text", src.get("preview", ""))
                context_parts.append(f"[{i}] {src_text}")
            context = "\n\n".join(context_parts)

            async with httpx.AsyncClient(timeout=30.0) as http_client:
                synth_resp = await http_client.post(
                    f"{AGENT_SERVICE_URL}/api/v1/chat",
                    json={
                        "team_id": team_id,
                        "message": text,
                        "use_case": use_case,
                        "conversation_history": conversation_history,
                        "stream": False,
                    },
                    timeout=60.0,
                )
                synth_data = synth_resp.json()
                answer = synth_data.get("result", {}).get("answer", "")

            if not answer:
                answer_parts = []
                for i, src in enumerate(relevant_sources[:3], 1):
                    src_text = src.get("text", src.get("preview", ""))
                    score = src.get("score", 0)
                    answer_parts.append(f"*[{i}]* _(relevance: {score:.0%})_\n{src_text}")
                answer = "\n\n".join(answer_parts)
        else:
            answer = (
                "I don't have enough knowledge about this topic yet. "
                "You can teach me by saying: `/sla-teach [your knowledge here]`\n"
                "Or share a document link and I'll learn from it!"
            )

        conf_emoji = ":large_green_circle:" if confidence >= 0.5 else ":large_yellow_circle:" if confidence >= 0.3 else ":red_circle:"

        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": answer[:3000]}},
            {
                "type": "context",
                "elements": [{
                    "type": "mrkdwn",
                    "text": f"{conf_emoji} Confidence: {confidence:.0%} | Sources: {len(relevant_sources)}",
                }],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": ":thumbsup: Helpful"},
                        "action_id": "feedback_positive",
                        "value": "positive",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": ":thumbsdown: Not helpful"},
                        "action_id": "feedback_negative",
                        "value": "negative",
                    },
                ],
            },
        ]

        await client.chat_update(
            channel=channel_id,
            ts=msg_ts,
            text=answer[:3000],
            blocks=blocks,
        )

    except Exception as e:
        logger.error(f"chat_error: {e}")
        await client.chat_update(
            channel=channel_id,
            ts=msg_ts,
            text=f"Sorry, I ran into an error: {str(e)[:200]}",
        )
        confidence = 0.0

    try:
        if team_id:
            event_type = "question_answered" if confidence > 0.3 else "question_low_confidence"
            await config_client.record_event(
                team_id,
                event_type,
                {"query": text[:200], "confidence": confidence, "user_id": user_id},
                channel_id=internal_channel_id,
            )

            if confidence < ESCALATION_CONFIDENCE_THRESHOLD:
                await _escalate_to_buddy(
                    client, team_id, internal_channel_id, channel_id,
                    text, answer if 'answer' in dir() else "", confidence, user_id,
                )
    except Exception as e:
        logger.warning(f"post_answer_error: {e}")


async def _handle_file_upload(client, event):
    """Ingest uploaded files into the knowledge base."""
    channel_id = event.get("channel")
    files = event.get("files", [])
    team_id = "00000000-0000-0000-0000-000000000002"

    for file_info in files:
        filename = file_info.get("name", "unknown")
        filetype = file_info.get("filetype", "")
        url_private = file_info.get("url_private", "")

        if filetype not in ("text", "markdown", "csv", "pdf", "plain", "md", "txt"):
            continue

        if not url_private:
            continue

        try:
            bot_token = os.environ.get("SLACK_BOT_TOKEN", "")
            async with httpx.AsyncClient(timeout=30.0) as http_client:
                # Download file content
                file_resp = await http_client.get(
                    url_private,
                    headers={"Authorization": f"Bearer {bot_token}"},
                )
                content = file_resp.text

            if len(content.strip()) < 30:
                continue

            # Ingest via learning-engine
            async with httpx.AsyncClient(timeout=60.0) as http_client:
                resp = await http_client.post(
                    f"{LEARNING_ENGINE_URL}/api/v1/ingest/file",
                    json={
                        "team_id": team_id,
                        "content": content[:5000],
                        "filename": filename,
                    },
                )
                result = resp.json().get("result", {})

            chunks = result.get("chunks", 0)
            accepted = result.get("accepted", 0)

            await client.reactions_add(
                channel=channel_id,
                timestamp=event.get("ts"),
                name="brain",
            )
            await client.chat_postMessage(
                channel=channel_id,
                thread_ts=event.get("ts"),
                text=f":brain: Ingested *{filename}*: {chunks} chunks, {accepted} accepted into knowledge base.",
            )

        except Exception as e:
            logger.warning(f"File upload ingestion failed: {e}")


async def _detect_question(text: str, channel_id: str) -> bool:
    """Use learning-engine to detect if a message is a question."""
    channel_config = await config_client.get_channel_by_external_id("slack", channel_id)
    if not channel_config:
        return False

    team_id = channel_config.get("team_id")
    if not team_id:
        return False

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/query",
                json={
                    "team_id": team_id,
                    "query": text,
                    "max_results": 1,
                },
            )
            data = response.json()
            confidence = data.get("result", {}).get("confidence", 0.0)
            return confidence > 0.3
    except Exception as e:
        logger.warning(f"Question detection failed: {e}")
        return False


async def _check_for_correction(client, channel_id, user_id, text, event):
    """Check if a thread reply is correcting the bot's response."""
    channel_config = await config_client.get_channel_by_external_id("slack", channel_id)
    if not channel_config:
        return

    team_id = channel_config.get("team_id")
    if not team_id:
        return

    thread_ts = event.get("thread_ts")
    try:
        thread_result = await client.conversations_replies(
            channel=channel_id, ts=thread_ts, limit=10
        )
        messages = thread_result.get("messages", [])

        bot_messages = [m for m in messages if m.get("bot_id") or m.get("app_id")]
        if not bot_messages:
            return

        last_bot_message = bot_messages[-1].get("text", "")
        thread_context = [m.get("text", "") for m in messages[-5:]]

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            response = await http_client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/detect-correction",
                json={
                    "team_id": team_id,
                    "original_message": last_bot_message,
                    "follow_up_message": text,
                    "thread_context": thread_context,
                },
            )
            data = response.json()

        result = data.get("result", {})
        if result.get("is_correction") and result.get("confidence", 0) > 0.7:
            await client.reactions_add(
                channel=channel_id,
                timestamp=event.get("ts"),
                name="brain",
            )
            await client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text=":brain: Thanks for the correction! I've learned from this.",
            )

            await config_client.record_event(
                team_id, "correction_received",
                {"correction": text[:200], "confidence": result["confidence"]},
            )

    except Exception as e:
        logger.warning(f"Correction detection error: {e}")


async def _escalate_to_buddy(
    client, team_id, internal_channel_id, slack_channel_id,
    question, answer, confidence, user_id,
):
    """Escalate to buddy channel when confidence is low."""
    import time

    now = int(time.time())
    hour_key = f"{team_id}:{now // 3600}"
    count = _escalation_counts.get(hour_key, 0)

    if count >= MAX_ESCALATIONS_PER_HOUR:
        logger.info("escalation_rate_limited", team_id=team_id)
        return

    _escalation_counts[hour_key] = count + 1

    buddy_config = await config_client.get_buddy_channel(internal_channel_id)
    if not buddy_config:
        return

    buddy_external_id = buddy_config.get("external_id")
    if not buddy_external_id:
        return

    try:
        channel_info = await client.conversations_info(channel=slack_channel_id)
        channel_name = channel_info.get("channel", {}).get("name", "unknown")
    except Exception:
        channel_name = "unknown"

    blocks = build_escalation_message(
        question=question,
        answer=answer,
        confidence=confidence,
        channel_name=channel_name,
        user_id=user_id,
    )

    try:
        await client.chat_postMessage(
            channel=buddy_external_id,
            text=f"Low confidence answer in #{channel_name} — needs review",
            blocks=blocks,
        )

        await config_client.record_event(
            team_id, "escalated",
            {"question": question[:200], "confidence": confidence},
        )
    except Exception as e:
        logger.error(f"Buddy escalation failed: {e}")


async def _maybe_surface_context(client, channel_id: str, text: str):
    """
    Check if a channel message relates to existing knowledge.
    If highly relevant, inject a brief contextual nudge.
    Only fires for substantial messages with high-confidence matches.
    """
    if len(text.strip()) < 30:
        return

    channel_config = await config_client.get_channel_by_external_id("slack", channel_id)
    if not channel_config:
        return

    team_id = channel_config.get("team_id")
    if not team_id:
        return

    try:
        async with httpx.AsyncClient(timeout=15.0) as http_client:
            resp = await http_client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/proactive/context",
                json={
                    "team_id": team_id,
                    "message": text,
                    "channel_id": channel_config.get("id"),
                    "threshold": 0.6,
                },
            )
            data = resp.json()

        result = data.get("result")
        if not result:
            return

        if result.get("priority", 0) < 0.6:
            return

        await client.chat_postMessage(
            channel=channel_id,
            text=result["body"],
            unfurl_links=False,
        )

        await config_client.record_event(
            team_id, "context_surfaced",
            {"message_preview": text[:100], "priority": result.get("priority", 0)},
        )

    except Exception as e:
        logger.debug(f"context_surfacing_skipped: {e}")


async def _record_feedback(body: dict, positive: bool):
    """Record user feedback on an answer."""
    channel_config = await config_client.get_channel_by_external_id(
        "slack", body.get("channel", {}).get("id", "")
    )
    if not channel_config:
        return

    team_id = channel_config.get("team_id")
    if not team_id:
        return

    obs_type = "query_success" if positive else "query_failure"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(
                f"{LEARNING_ENGINE_URL}/api/v1/observe",
                json={
                    "team_id": team_id,
                    "query": body.get("message", {}).get("text", "")[:200],
                    "observation_type": obs_type,
                    "scores": {"success": 1.0 if positive else 0.0},
                },
            )
    except Exception as e:
        logger.warning(f"Feedback recording failed: {e}")
