"""Linear GraphQL API client using direct token authentication.

Set LINEAR_API_KEY environment variable with a Linear API key.
"""

import os
from typing import Any

import httpx

LINEAR_API_URL = "https://api.linear.app/graphql"


def _get_headers() -> dict[str, str]:
    api_key = os.getenv("LINEAR_API_KEY")
    if not api_key:
        raise RuntimeError("LINEAR_API_KEY environment variable is required.")

    return {
        "Authorization": api_key,
        "Content-Type": "application/json",
    }


def graphql_request(
    query: str, variables: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Execute a GraphQL query against the Linear API."""
    body: dict[str, Any] = {"query": query}
    if variables:
        body["variables"] = variables

    with httpx.Client(timeout=30.0) as client:
        response = client.post(LINEAR_API_URL, headers=_get_headers(), json=body)
        response.raise_for_status()
        data = response.json()

        if "errors" in data:
            raise RuntimeError(f"GraphQL errors: {data['errors']}")

        return data.get("data", {})


def create_issue(
    title: str,
    description: str = "",
    team_id: str | None = None,
    priority: int = 0,
    assignee_id: str | None = None,
    label_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new Linear issue."""
    mutation = """
    mutation CreateIssue($input: IssueCreateInput!) {
        issueCreate(input: $input) {
            success
            issue { id identifier title url }
        }
    }
    """
    input_data: dict[str, Any] = {
        "title": title,
        "description": description,
        "priority": priority,
    }
    if team_id:
        input_data["teamId"] = team_id
    if assignee_id:
        input_data["assigneeId"] = assignee_id
    if label_ids:
        input_data["labelIds"] = label_ids

    data = graphql_request(mutation, {"input": input_data})
    return data["issueCreate"]["issue"]


def search_issues(query: str, max_results: int = 50) -> list[dict[str, Any]]:
    """Search for issues by text query."""
    gql = """
    query SearchIssues($query: String!, $first: Int!) {
        issueSearch(query: $query, first: $first) {
            nodes {
                id identifier title
                state { name }
                assignee { name }
                priority createdAt url
            }
        }
    }
    """
    data = graphql_request(gql, {"query": query, "first": max_results})
    return data.get("issueSearch", {}).get("nodes", [])


def get_issue(issue_id: str) -> dict[str, Any]:
    """Get issue details by identifier (e.g., TEAM-123)."""
    gql = """
    query GetIssue($id: String!) {
        issue(id: $id) {
            id identifier title description
            state { name }
            assignee { name email }
            priority createdAt updatedAt url
            labels { nodes { name } }
        }
    }
    """
    data = graphql_request(gql, {"id": issue_id})
    return data.get("issue", {})
