"""
Circleback webhook handler.

Receives POST requests from Circleback automations containing
meeting notes, action items, and transcripts. Feeds them into
the teaching pipeline as knowledge.

Circleback webhook payload includes:
- meeting: { id, name, date, duration, url }
- recording_url: (24h expiry)
- notes: markdown string
- action_items: [{ text, assignee, status }]
- transcript: [{ speaker, text, start, end }]
- attendees: [{ name, email }]
- tags: [string]
"""

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"


async def handle_circleback_webhook(
    payload: Dict[str, Any],
    *,
    team_id: str = DEFAULT_TEAM_ID,
    use_case: str = "engineering",
) -> Dict[str, Any]:
    """Process a Circleback webhook payload into knowledge."""
    meeting = payload.get("meeting", {})
    meeting_name = meeting.get("name", "Untitled Meeting")
    meeting_date = meeting.get("date", "")
    meeting_url = meeting.get("url", "")
    attendees = payload.get("attendees", [])
    notes = payload.get("notes", "")
    action_items = payload.get("action_items", [])
    transcript = payload.get("transcript", [])

    attendee_names = [a.get("name", a.get("email", "")) for a in attendees]
    attendee_str = ", ".join(attendee_names) if attendee_names else "Unknown"

    sections = []

    sections.append(f"Meeting: {meeting_name}")
    sections.append(f"Date: {meeting_date}")
    sections.append(f"Attendees: {attendee_str}")
    if meeting_url:
        sections.append(f"Source: {meeting_url}")
    sections.append("")

    if notes:
        sections.append("## Notes")
        sections.append(notes)
        sections.append("")

    if action_items:
        sections.append("## Action Items")
        for item in action_items:
            assignee = item.get("assignee", {})
            assignee_name = assignee.get("name", "") if isinstance(assignee, dict) else str(assignee)
            status = item.get("status", "")
            text = item.get("text", "")
            line = f"- [{status}] {text}"
            if assignee_name:
                line += f" (assigned: {assignee_name})"
            sections.append(line)
        sections.append("")

    if transcript:
        sections.append("## Key Transcript Excerpts")
        condensed = _condense_transcript(transcript)
        sections.append(condensed)

    content = "\n".join(sections)

    if len(content.strip()) < 50:
        return {"status": "skipped", "reason": "No meaningful content in webhook"}

    from agents.teaching import TeachingInterface

    teacher = TeachingInterface(
        team_id=team_id,
        use_case=use_case,
        auto_approve_threshold=0.5,
    )

    items_taught = 0
    items_accepted = 0

    chunks = _chunk_meeting_content(content)
    for chunk in chunks:
        try:
            result = await teacher.teach(
                chunk,
                source_type="circleback",
                source=meeting_url or f"meeting:{meeting.get('id', '')}",
            )
            items_taught += 1
            if result.status.value in ("accepted", "merged"):
                items_accepted += 1
        except Exception as e:
            logger.warning(f"circleback_teach_failed: {e}")

    logger.info(
        f"circleback_webhook_processed meeting={meeting_name} "
        f"taught={items_taught} accepted={items_accepted}"
    )

    return {
        "status": "processed",
        "meeting": meeting_name,
        "items_taught": items_taught,
        "items_accepted": items_accepted,
    }


def _condense_transcript(
    transcript: List[Dict[str, Any]], max_chars: int = 3000
) -> str:
    """Condense transcript into key speaker turns, staying under max_chars."""
    lines = []
    total = 0
    prev_speaker = None

    for entry in transcript:
        speaker = entry.get("speaker", "Unknown")
        text = entry.get("text", "").strip()
        if not text:
            continue

        if speaker == prev_speaker and lines:
            lines[-1] += f" {text}"
            total += len(text) + 1
        else:
            line = f"**{speaker}**: {text}"
            lines.append(line)
            total += len(line)
            prev_speaker = speaker

        if total > max_chars:
            break

    return "\n".join(lines)


def _chunk_meeting_content(content: str, max_tokens: int = 800) -> List[str]:
    """Split meeting content into chunks by section headers."""
    sections = content.split("\n## ")

    if len(sections) <= 1:
        if len(content) > max_tokens * 4:
            mid = len(content) // 2
            return [content[:mid], content[mid:]]
        return [content]

    chunks = []
    header = sections[0]

    for section in sections[1:]:
        chunk = f"{header}\n\n## {section}"
        if len(chunk) > max_tokens * 4:
            chunk = chunk[: max_tokens * 4]
        chunks.append(chunk)

    if not chunks:
        chunks = [content]

    return chunks
