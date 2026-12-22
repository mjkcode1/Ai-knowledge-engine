"""
Rich message formatting for Slack.

Builds Block Kit messages for answers, onboarding progress,
escalation requests, and learning digests.

Ported from IncidentFox message_builder.py — simplified.
"""

from typing import Any, Dict, List, Optional


def build_answer_blocks(
    answer: str,
    confidence: float = 0.0,
    sources: List[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Build Block Kit blocks for an answer message."""
    blocks = []

    blocks.append({
        "type": "section",
        "text": {"type": "mrkdwn", "text": answer[:3000]},
    })

    if confidence > 0:
        conf_emoji = _confidence_emoji(confidence)
        conf_text = f"{conf_emoji} Confidence: {confidence:.0%}"

        if sources:
            source_text = " | ".join(
                f"<{s.get('url', '#')}|Source {i+1}>"
                if s.get("url")
                else f"[{i+1}]"
                for i, s in enumerate(sources[:3])
            )
            conf_text += f" | Sources: {source_text}"

        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": conf_text}],
        })

    if confidence > 0 and confidence < 0.3:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": ":warning: _I'm not very confident in this answer. Consider asking a teammate._",
            },
        })

    blocks.append({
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
    })

    return blocks


def build_onboarding_progress(
    channel_name: str,
    stage: str,
    stats: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Build Block Kit blocks for onboarding progress updates."""
    stage_emojis = {
        "scanning": ":mag:",
        "extracting": ":brain:",
        "building": ":building_construction:",
        "complete": ":white_check_mark:",
    }

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{stage_emojis.get(stage, ':gear:')} Learning from #{channel_name}",
            },
        },
    ]

    if stage == "scanning":
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"Scanning channel history... {stats.get('messages_scanned', 0)} messages found.",
            },
        })
    elif stage == "extracting":
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"Extracting knowledge from {stats.get('threads_found', 0)} conversations...\n"
                    f"Found {stats.get('knowledge_extracted', 0)} knowledge items so far."
                ),
            },
        })
    elif stage == "building":
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "Building knowledge tree and connecting concepts...",
            },
        })
    elif stage == "complete":
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f":tada: *Onboarding complete!*\n"
                    f"• {stats.get('messages_scanned', 0)} messages scanned\n"
                    f"• {stats.get('knowledge_extracted', 0)} knowledge items extracted\n"
                    f"• {stats.get('nodes_created', 0)} knowledge nodes created"
                ),
            },
        })

        questions = stats.get("suggested_questions", [])
        if questions:
            q_text = "\n".join(f"• _{q}_" for q in questions[:5])
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Try asking me:*\n{q_text}",
                },
            })

    return blocks


def build_escalation_message(
    question: str,
    answer: str,
    confidence: float,
    channel_name: str,
    user_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Build Block Kit blocks for buddy channel escalation."""
    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": ":sos: Low Confidence — Need Help"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Channel:* #{channel_name}\n"
                    f"*Asked by:* {'<@' + user_id + '>' if user_id else 'Unknown'}\n"
                    f"*Confidence:* {confidence:.0%}"
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Question:*\n> {question}"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*My best answer:*\n{answer[:500]}"},
        },
        {"type": "divider"},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": ":white_check_mark: Correct"},
                    "style": "primary",
                    "action_id": "escalation_correct",
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": ":pencil: Correct & Teach"},
                    "action_id": "escalation_correct_teach",
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": ":x: Wrong"},
                    "style": "danger",
                    "action_id": "escalation_wrong",
                },
            ],
        },
    ]
    return blocks


def build_learning_digest(
    stats: Dict[str, Any],
    period: str = "daily",
) -> List[Dict[str, Any]]:
    """Build Block Kit blocks for daily/weekly learning digest."""
    emoji = ":clipboard:" if period == "daily" else ":bar_chart:"
    title = f"{'Daily' if period == 'daily' else 'Weekly'} Learning Report"

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{emoji} {title}"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"• *Questions answered:* {stats.get('questions_answered', 0)}\n"
                    f"• *Knowledge created:* {stats.get('knowledge_created', 0)}\n"
                    f"• *Corrections received:* {stats.get('corrections_received', 0)}\n"
                    f"• *Escalations:* {stats.get('escalations', 0)}"
                ),
            },
        },
    ]

    if stats.get("teachings_approved", 0) + stats.get("teachings_rejected", 0) > 0:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Teaching reviews:* {stats.get('teachings_approved', 0)} approved, "
                    f"{stats.get('teachings_rejected', 0)} rejected"
                ),
            },
        })

    return blocks


def _confidence_emoji(confidence: float) -> str:
    if confidence >= 0.8:
        return ":large_green_circle:"
    elif confidence >= 0.5:
        return ":large_yellow_circle:"
    elif confidence >= 0.3:
        return ":large_orange_circle:"
    return ":red_circle:"
