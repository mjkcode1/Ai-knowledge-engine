"""Jira REST API v3 client using direct token authentication.

Set these environment variables:
  JIRA_URL — e.g. https://yourcompany.atlassian.net
  JIRA_EMAIL — Atlassian account email
  JIRA_API_TOKEN — API token
"""

import base64
import os
from typing import Any

import httpx


def _get_base_url() -> str:
    jira_url = os.getenv("JIRA_URL")
    if not jira_url:
        raise RuntimeError("JIRA_URL environment variable is required.")
    return f"{jira_url.rstrip('/')}/rest/api/3"


def _get_headers() -> dict[str, str]:
    email = os.getenv("JIRA_EMAIL")
    api_token = os.getenv("JIRA_API_TOKEN")

    if not email or not api_token:
        raise RuntimeError(
            "JIRA_EMAIL and JIRA_API_TOKEN environment variables are required."
        )

    credentials = base64.b64encode(f"{email}:{api_token}".encode()).decode()
    return {
        "Authorization": f"Basic {credentials}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _get_browse_url() -> str:
    jira_url = os.getenv("JIRA_URL", "")
    return jira_url.rstrip("/") if jira_url else ""


def jira_request(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any] | list | None:
    """Make a request to the Jira REST API."""
    url = f"{_get_base_url()}/{path.lstrip('/')}"

    with httpx.Client(timeout=30.0) as client:
        response = client.request(
            method, url, headers=_get_headers(), params=params, json=json_body
        )
        response.raise_for_status()
        if response.status_code == 204:
            return None
        return response.json()


def make_adf_text(text: str) -> dict[str, Any]:
    """Create Atlassian Document Format (ADF) for a text block."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": text}]}
        ],
    }


def extract_adf_text(adf: Any) -> str:
    """Extract plain text from Atlassian Document Format."""
    if isinstance(adf, str):
        return adf
    if not isinstance(adf, dict):
        return ""
    parts = []
    for block in adf.get("content", []):
        for inline in block.get("content", []):
            if inline.get("type") == "text":
                parts.append(inline.get("text", ""))
        parts.append("\n")
    return "\n".join(parts).strip()


# ---- High-level functions ----


def search_issues(
    jql: str, max_results: int = 50
) -> dict[str, Any]:
    """Search issues using JQL (uses the new /search/jql POST endpoint)."""
    return jira_request(
        "POST",
        "search/jql",
        json_body={
            "jql": jql,
            "maxResults": max_results,
            "fields": ["summary", "status", "issuetype", "priority", "assignee", "reporter", "created", "updated", "labels", "description"],
        },
    )


def get_issue(issue_key: str) -> dict[str, Any]:
    """Get issue details by key (e.g., PROJ-123)."""
    return jira_request("GET", f"issue/{issue_key}")


def create_issue(
    project: str,
    summary: str,
    description: str = "",
    issue_type: str = "Task",
    priority: str | None = None,
    labels: list[str] | None = None,
    assignee_id: str | None = None,
) -> dict[str, Any]:
    """Create a new Jira issue."""
    fields: dict[str, Any] = {
        "project": {"key": project},
        "summary": summary,
        "issuetype": {"name": issue_type},
    }
    if description:
        fields["description"] = make_adf_text(description)
    if priority:
        fields["priority"] = {"name": priority}
    if labels:
        fields["labels"] = labels
    if assignee_id:
        fields["assignee"] = {"accountId": assignee_id}

    return jira_request("POST", "issue", json_body={"fields": fields})


def update_issue(
    issue_key: str,
    summary: str | None = None,
    description: str | None = None,
    priority: str | None = None,
    labels: list[str] | None = None,
) -> None:
    """Update fields on an existing issue."""
    fields: dict[str, Any] = {}
    if summary:
        fields["summary"] = summary
    if description:
        fields["description"] = make_adf_text(description)
    if priority:
        fields["priority"] = {"name": priority}
    if labels is not None:
        fields["labels"] = labels

    jira_request("PUT", f"issue/{issue_key}", json_body={"fields": fields})


def add_comment(issue_key: str, comment: str) -> dict[str, Any]:
    """Add a comment to an issue."""
    return jira_request(
        "POST",
        f"issue/{issue_key}/comment",
        json_body={"body": make_adf_text(comment)},
    )
