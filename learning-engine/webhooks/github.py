"""
GitHub webhook handler.

Receives POST requests from GitHub webhooks for events like:
- Pull request merged → extract decisions/changes as knowledge
- Issue closed → extract resolution as knowledge

Setup: In GitHub repo settings → Webhooks → Add webhook
  Payload URL: https://your-domain/api/v1/webhook/github
  Content type: application/json
  Events: Pull requests, Issues
"""

import hashlib
import hmac
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"


def verify_signature(payload_body: bytes, signature: str, secret: str) -> bool:
    """Verify GitHub webhook HMAC-SHA256 signature."""
    if not signature or not secret:
        return True  # no secret configured, skip verification

    expected = "sha256=" + hmac.new(
        secret.encode(), payload_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def handle_github_webhook(
    event_type: str,
    payload: Dict[str, Any],
    *,
    team_id: str = DEFAULT_TEAM_ID,
) -> Dict[str, Any]:
    """Route a GitHub webhook event to the appropriate handler."""
    if event_type == "pull_request":
        return await _handle_pr_event(payload, team_id=team_id)
    elif event_type == "issues":
        return await _handle_issue_event(payload, team_id=team_id)
    else:
        return {"status": "ignored", "reason": f"Unhandled event type: {event_type}"}


async def _handle_pr_event(
    payload: Dict[str, Any],
    *,
    team_id: str,
) -> Dict[str, Any]:
    """Process a pull_request event. Only learns from merged PRs."""
    action = payload.get("action", "")
    pr = payload.get("pull_request", {})

    if action != "closed" or not pr.get("merged"):
        return {"status": "ignored", "reason": f"PR action={action}, merged={pr.get('merged')}"}

    repo = payload.get("repository", {}).get("full_name", "")
    number = pr.get("number", 0)
    title = pr.get("title", "")
    body = pr.get("body", "") or ""
    author = pr.get("user", {}).get("login", "")
    merged_at = pr.get("merged_at", "")
    html_url = pr.get("html_url", "")
    head_ref = pr.get("head", {}).get("ref", "")
    base_ref = pr.get("base", {}).get("ref", "")

    content = (
        f"PR #{number}: {title}\n"
        f"Repo: {repo}\n"
        f"Author: {author} | Merged: {merged_at}\n"
        f"Branch: {head_ref} → {base_ref}\n\n"
        f"{body[:3000]}"
    )

    from agents.teaching import TeachingInterface

    teacher = TeachingInterface(
        team_id=team_id,
        use_case="engineering",
        auto_approve_threshold=0.4,
    )

    try:
        result = await teacher.teach(
            content,
            source_type="github",
            source=html_url,
        )
        accepted = result.status.value in ("accepted", "merged")
    except Exception as e:
        logger.warning(f"github_pr_webhook_teach_failed: {e}")
        accepted = False

    logger.info(f"github_pr_webhook repo={repo} pr=#{number} accepted={accepted}")
    return {
        "status": "processed",
        "event": "pr_merged",
        "repo": repo,
        "pr": number,
        "accepted": accepted,
    }


async def _handle_issue_event(
    payload: Dict[str, Any],
    *,
    team_id: str,
) -> Dict[str, Any]:
    """Process an issues event. Only learns from closed issues with resolution content."""
    action = payload.get("action", "")
    issue = payload.get("issue", {})

    if action != "closed":
        return {"status": "ignored", "reason": f"Issue action={action}"}

    repo = payload.get("repository", {}).get("full_name", "")
    number = issue.get("number", 0)
    title = issue.get("title", "")
    body = issue.get("body", "") or ""
    labels = [l.get("name", "") for l in issue.get("labels", [])]
    assignee = (issue.get("assignee") or {}).get("login", "")
    html_url = issue.get("html_url", "")

    if len(body) < 50:
        return {"status": "ignored", "reason": "Issue body too short to be useful"}

    content = (
        f"Issue #{number}: {title}\n"
        f"Repo: {repo}\n"
        f"Labels: {', '.join(labels)}\n"
        f"Assignee: {assignee}\n"
        f"Status: Closed/Resolved\n\n"
        f"{body[:3000]}"
    )

    from agents.teaching import TeachingInterface

    teacher = TeachingInterface(
        team_id=team_id,
        use_case="engineering",
        auto_approve_threshold=0.3,
    )

    try:
        result = await teacher.teach(
            content,
            source_type="github",
            source=html_url,
        )
        accepted = result.status.value in ("accepted", "merged")
    except Exception as e:
        logger.warning(f"github_issue_webhook_teach_failed: {e}")
        accepted = False

    logger.info(f"github_issue_webhook repo={repo} issue=#{number} accepted={accepted}")
    return {
        "status": "processed",
        "event": "issue_closed",
        "repo": repo,
        "issue": number,
        "accepted": accepted,
    }
