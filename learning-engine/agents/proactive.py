"""
Proactive agent behaviors — generic capabilities for any use case.

These run on a schedule or in response to new messages. They make the
agent feel like an active team member, not just a reactive Q&A bot.

1. Scheduled digest — daily summary of learning activity
2. Stale knowledge alerts — flag knowledge past its use-case TTL
3. Contradiction detection — catch when new messages contradict existing knowledge
4. Follow-up tracking — remind about open action items past due
5. Context surfacing — inject relevant context when discussions match existing knowledge
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from core import llm
from core.db import async_session_factory

logger = logging.getLogger(__name__)


@dataclass
class ProactiveAlert:
    """A proactive message the agent wants to surface."""
    alert_type: str  # digest, stale, contradiction, followup, context
    team_id: str
    channel_id: Optional[str] = None
    title: str = ""
    body: str = ""
    priority: float = 0.5  # 0-1, higher = more urgent
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# =============================================================================
# 1. Scheduled Digest
# =============================================================================

async def generate_daily_digest(team_id: str, days: int = 1) -> ProactiveAlert:
    """
    Generate a daily learning digest for a team.

    Summarizes: new knowledge learned, questions answered, corrections,
    escalations, and integration sync activity.
    """
    from sqlalchemy import text

    since = datetime.now(timezone.utc) - timedelta(days=days)

    async with async_session_factory() as session:
        events = await session.execute(
            text("""
                SELECT event_type, COUNT(*) as cnt
                FROM usage_events
                WHERE team_id = :team_id AND created_at > :since
                GROUP BY event_type
                ORDER BY cnt DESC
            """),
            {"team_id": team_id, "since": since},
        )
        event_counts = {row.event_type: row.cnt for row in events.fetchall()}

        new_knowledge = await session.execute(
            text("""
                SELECT kn.content, kn.source_type, kn.importance_score,
                       ch.name as channel_name
                FROM knowledge_nodes kn
                LEFT JOIN channels ch ON kn.channel_id = ch.id
                WHERE kn.team_id = :team_id AND kn.created_at > :since
                ORDER BY kn.importance_score DESC
                LIMIT 10
            """),
            {"team_id": team_id, "since": since},
        )
        new_nodes = new_knowledge.fetchall()

        total_nodes = await session.execute(
            text("SELECT COUNT(*) FROM knowledge_nodes WHERE team_id = :team_id"),
            {"team_id": team_id},
        )
        total = total_nodes.scalar() or 0

    questions = event_counts.get("question_answered", 0)
    low_conf = event_counts.get("question_low_confidence", 0)
    corrections = event_counts.get("correction_received", 0)
    escalations = event_counts.get("escalated", 0)
    new_count = len(new_nodes)

    # Build digest
    lines = []
    lines.append(f"*Daily Learning Digest* — {since.strftime('%b %d')}")
    lines.append("")

    if questions or low_conf:
        lines.append(f":speech_balloon: *Questions*: {questions} answered" +
                     (f", {low_conf} low-confidence" if low_conf else ""))
    if new_count:
        lines.append(f":brain: *New knowledge*: {new_count} items learned")
    if corrections:
        lines.append(f":pencil2: *Corrections*: {corrections} received and applied")
    if escalations:
        lines.append(f":sos: *Escalations*: {escalations}")

    lines.append(f":bar_chart: *Total knowledge base*: {total} nodes")

    if new_nodes:
        lines.append("")
        lines.append("*Top new knowledge:*")
        by_source = {}
        for node in new_nodes[:5]:
            src = node.channel_name or node.source_type or "unknown"
            by_source.setdefault(src, []).append(node.content[:80])

        for source, items in by_source.items():
            lines.append(f"  _#{source}_:")
            for item in items[:2]:
                lines.append(f"  • {item}...")

    if not any([questions, new_count, corrections, escalations]):
        lines.append("_No activity in the last 24 hours._")

    return ProactiveAlert(
        alert_type="digest",
        team_id=team_id,
        title="Daily Learning Digest",
        body="\n".join(lines),
        priority=0.3,
        metadata={"event_counts": event_counts, "new_nodes": new_count},
    )


# =============================================================================
# 2. Stale Knowledge Alerts
# =============================================================================

async def detect_stale_knowledge(
    team_id: str, staleness_days: int = 30, limit: int = 20
) -> List[ProactiveAlert]:
    """
    Find knowledge nodes that exceed the use case's staleness threshold.
    Returns alerts for nodes that should be reviewed or refreshed.
    """
    from sqlalchemy import text

    cutoff = datetime.now(timezone.utc) - timedelta(days=staleness_days)

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT kn.id, kn.content, kn.updated_at, kn.importance_score,
                       kn.source_type, ch.name as channel_name
                FROM knowledge_nodes kn
                LEFT JOIN channels ch ON kn.channel_id = ch.id
                WHERE kn.team_id = :team_id
                  AND kn.updated_at < :cutoff
                  AND kn.node_type = 'leaf'
                  AND kn.importance_score > 0.3
                ORDER BY kn.importance_score DESC, kn.updated_at ASC
                LIMIT :limit
            """),
            {"team_id": team_id, "cutoff": cutoff, "limit": limit},
        )
        rows = result.fetchall()

    if not rows:
        return []

    lines = [f":warning: *Stale Knowledge Alert* — {len(rows)} items older than {staleness_days} days"]
    lines.append("")

    for row in rows[:10]:
        age_days = (datetime.now(timezone.utc) - row.updated_at.replace(tzinfo=timezone.utc)).days
        src = row.channel_name or row.source_type or "unknown"
        lines.append(f"• _{row.content[:60]}..._ ({age_days}d old, from #{src})")

    if len(rows) > 10:
        lines.append(f"_...and {len(rows) - 10} more._")

    lines.append("")
    lines.append("_These may be outdated. Verify or re-teach to keep the knowledge base fresh._")

    return [ProactiveAlert(
        alert_type="stale",
        team_id=team_id,
        title=f"{len(rows)} stale knowledge items",
        body="\n".join(lines),
        priority=0.5,
        metadata={"stale_count": len(rows), "staleness_days": staleness_days},
    )]


# =============================================================================
# 3. Contradiction Detection (on new messages)
# =============================================================================

async def check_for_contradictions(
    team_id: str, new_content: str, use_case: str = "helpdesk"
) -> Optional[ProactiveAlert]:
    """
    Check if new content contradicts existing high-importance knowledge.
    Called during message processing to catch contradictions in real-time.
    """
    from retrieval.retriever import UnifiedRetriever, RetrievalMode

    retriever = UnifiedRetriever(team_id=team_id)
    result = await retriever.retrieve(
        new_content, top_k=3, mode=RetrievalMode.FAST
    )

    if not result.chunks:
        return None

    high_sim = [c for c in result.chunks if c.score > 0.3 and c.importance > 0.4]
    if not high_sim:
        return None

    existing_context = "\n\n".join(
        f"[Existing knowledge (importance: {c.importance:.0%})]:\n{c.text[:300]}"
        for c in high_sim[:3]
    )

    try:
        analysis = await llm.completion(
            f"Compare this NEW message with EXISTING knowledge and determine if there's a contradiction.\n\n"
            f"NEW MESSAGE:\n{new_content[:500]}\n\n"
            f"EXISTING KNOWLEDGE:\n{existing_context}\n\n"
            "Respond with EXACTLY one of:\n"
            "- NO_CONTRADICTION: The new message is consistent with existing knowledge\n"
            "- CONTRADICTION: <brief description of what contradicts what>\n"
            "- UPDATE: The new message updates/supersedes existing knowledge: <what changed>",
            system="You detect contradictions between new information and existing knowledge. Be precise.",
            max_tokens=200,
            temperature=0.1,
            team_id=team_id,
        )
    except Exception as e:
        logger.warning(f"contradiction_check_failed: {e}")
        return None

    response = analysis.strip()

    if response.startswith("NO_CONTRADICTION"):
        return None

    alert_type_label = "contradiction" if response.startswith("CONTRADICTION") else "update"
    description = response.split(":", 1)[1].strip() if ":" in response else response

    return ProactiveAlert(
        alert_type="contradiction",
        team_id=team_id,
        title=f"Knowledge {alert_type_label} detected",
        body=(
            f":warning: *Knowledge {alert_type_label.title()} Detected*\n\n"
            f"*New information:*\n>{new_content[:200]}\n\n"
            f"*Conflicts with:*\n>{high_sim[0].text[:200]}\n\n"
            f"*Analysis:* {description}"
        ),
        priority=0.8 if alert_type_label == "contradiction" else 0.5,
        metadata={
            "new_content": new_content[:300],
            "existing_node_id": high_sim[0].node_id,
            "analysis": description,
        },
    )


# =============================================================================
# 4. Follow-up Tracking (Action Item Reminders)
# =============================================================================

async def check_overdue_followups(team_id: str) -> List[ProactiveAlert]:
    """
    Find open action items, decisions with pending follow-ups, and blockers.
    Uses the structured extraction metadata on knowledge nodes.
    """
    from sqlalchemy import text

    async with async_session_factory() as session:
        result = await session.execute(
            text("""
                SELECT kn.id, kn.content, kn.metadata, kn.created_at,
                       ch.name as channel_name
                FROM knowledge_nodes kn
                LEFT JOIN channels ch ON kn.channel_id = ch.id
                WHERE kn.team_id = :team_id
                  AND kn.metadata::text LIKE '%"action_items"%'
                  AND kn.node_type = 'leaf'
                ORDER BY kn.created_at DESC
                LIMIT 100
            """),
            {"team_id": team_id},
        )
        rows = result.fetchall()

    open_items = []
    for row in rows:
        meta = row.metadata or {}
        structured = meta.get("structured", {})
        action_items = structured.get("action_items", [])
        if isinstance(action_items, dict):
            action_items = [action_items]

        for item in action_items:
            if not isinstance(item, dict):
                continue
            if item.get("status", "open") != "open":
                continue

            age_days = (datetime.now(timezone.utc) - row.created_at.replace(tzinfo=timezone.utc)).days
            open_items.append({
                "task": item.get("task", "Unknown task"),
                "assignee": item.get("assignee", "Unassigned"),
                "deadline": item.get("deadline"),
                "age_days": age_days,
                "channel": row.channel_name or "unknown",
                "node_id": str(row.id),
            })

    if not open_items:
        return []

    # Sort by age (oldest first)
    open_items.sort(key=lambda x: x["age_days"], reverse=True)

    overdue = [i for i in open_items if i["age_days"] > 3]
    recent = [i for i in open_items if i["age_days"] <= 3]

    lines = [f":clipboard: *Open Action Items* — {len(open_items)} total"]
    lines.append("")

    if overdue:
        lines.append(f"*Overdue ({len(overdue)}):*")
        for item in overdue[:5]:
            assignee = item["assignee"] if item["assignee"] != "Unassigned" else "unassigned"
            lines.append(f"  :red_circle: {item['task'][:80]} — _{assignee}_ ({item['age_days']}d ago, #{item['channel']})")

    if recent:
        lines.append(f"\n*Recent ({len(recent)}):*")
        for item in recent[:5]:
            assignee = item["assignee"] if item["assignee"] != "Unassigned" else "unassigned"
            lines.append(f"  :large_yellow_circle: {item['task'][:80]} — _{assignee}_ ({item['age_days']}d ago)")

    if len(open_items) > 10:
        lines.append(f"\n_...and {len(open_items) - 10} more items._")

    return [ProactiveAlert(
        alert_type="followup",
        team_id=team_id,
        title=f"{len(open_items)} open action items",
        body="\n".join(lines),
        priority=0.6 if overdue else 0.3,
        metadata={
            "total_open": len(open_items),
            "overdue_count": len(overdue),
            "items": open_items[:10],
        },
    )]


# =============================================================================
# 5. Context Surfacing (Relevant Knowledge for Active Discussions)
# =============================================================================

async def surface_relevant_context(
    team_id: str, message: str, channel_id: Optional[str] = None, threshold: float = 0.5
) -> Optional[ProactiveAlert]:
    """
    Check if a channel message relates to existing high-importance knowledge.
    If so, generate a contextual nudge the bot can post.

    This is the "FYI, you discussed this before" feature.
    Only surfaces for high-confidence, high-importance matches to avoid noise.
    """
    if len(message.strip()) < 20:
        return None

    from retrieval.retriever import UnifiedRetriever, RetrievalMode

    retriever = UnifiedRetriever(team_id=team_id)
    result = await retriever.retrieve(
        message, top_k=3, mode=RetrievalMode.FAST
    )

    relevant = [
        c for c in result.chunks
        if c.score > threshold and c.importance > 0.4
    ]

    if not relevant:
        return None

    top = relevant[0]
    meta = top.metadata or {}
    source_info = []
    if meta.get("channel_name"):
        source_info.append(f"#{meta['channel_name']}")
    if meta.get("source_type"):
        source_info.append(meta["source_type"])
    if meta.get("created_at"):
        try:
            dt = datetime.fromisoformat(meta["created_at"])
            source_info.append(dt.strftime("%b %d"))
        except (ValueError, TypeError):
            pass

    source_str = " | ".join(source_info) if source_info else "knowledge base"

    # Use LLM to generate a concise, helpful contextual nudge
    try:
        nudge = await llm.completion(
            f"A team member just wrote this message in a channel:\n\n"
            f"\"{message[:300]}\"\n\n"
            f"You found this relevant knowledge from your knowledge base:\n\n"
            f"{top.text[:400]}\n\n"
            f"Generate a brief, helpful contextual nudge (1-3 sentences) that connects the current "
            f"discussion to the existing knowledge. Be conversational, not robotic. "
            f"Start with 'FYI' or 'Related context' or similar. Don't repeat the message back.",
            system=(
                "You provide brief, relevant context from the team's knowledge base. "
                "Be helpful but concise. Only surface information that adds genuine value."
            ),
            max_tokens=150,
            temperature=0.3,
            team_id=team_id,
        )
    except Exception as e:
        logger.warning(f"context_surfacing_llm_failed: {e}")
        nudge = f"Related: {top.text[:150]}..."

    return ProactiveAlert(
        alert_type="context",
        team_id=team_id,
        channel_id=channel_id,
        title="Relevant context found",
        body=f":bulb: {nudge.strip()}\n_Source: {source_str} (confidence: {top.score:.0%})_",
        priority=min(0.9, top.score),
        metadata={
            "matched_node_id": top.node_id,
            "similarity": top.score,
            "source": source_str,
        },
    )


# =============================================================================
# Orchestrator — runs all scheduled proactive checks
# =============================================================================

async def run_proactive_cycle(
    team_id: str, use_case: str = "helpdesk", staleness_days: int = 30
) -> List[ProactiveAlert]:
    """
    Run all scheduled proactive checks for a team.
    Called by the scheduler (daily or custom interval).
    Returns all alerts to be posted.
    """
    alerts = []

    try:
        digest = await generate_daily_digest(team_id)
        alerts.append(digest)
    except Exception as e:
        logger.error(f"proactive_digest_failed: {e}")

    try:
        stale = await detect_stale_knowledge(team_id, staleness_days=staleness_days)
        alerts.extend(stale)
    except Exception as e:
        logger.error(f"proactive_stale_failed: {e}")

    try:
        followups = await check_overdue_followups(team_id)
        alerts.extend(followups)
    except Exception as e:
        logger.error(f"proactive_followup_failed: {e}")

    logger.info(f"proactive_cycle_complete team={team_id} alerts={len(alerts)}")
    return alerts
