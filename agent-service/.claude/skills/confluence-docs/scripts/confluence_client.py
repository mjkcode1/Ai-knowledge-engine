"""Confluence API client using direct token authentication.

Set these environment variables:
  CONFLUENCE_URL — e.g. https://yourcompany.atlassian.net
  CONFLUENCE_EMAIL — Atlassian account email
  CONFLUENCE_API_TOKEN — API token
"""

import base64
import os
from typing import Any

import httpx


def _get_base_url() -> str:
    url = os.getenv("CONFLUENCE_URL")
    if not url:
        raise RuntimeError(
            "CONFLUENCE_URL environment variable is required "
            "(e.g. https://yourcompany.atlassian.net)"
        )
    url = url.rstrip("/")
    if url.endswith("/wiki"):
        url = url[:-5]
    return url


def _get_headers() -> dict[str, str]:
    email = os.getenv("CONFLUENCE_EMAIL")
    api_token = os.getenv("CONFLUENCE_API_TOKEN")

    if not email or not api_token:
        raise RuntimeError(
            "CONFLUENCE_EMAIL and CONFLUENCE_API_TOKEN environment variables are required."
        )

    auth_string = f"{email}:{api_token}"
    encoded = base64.b64encode(auth_string.encode()).decode()

    return {
        "Authorization": f"Basic {encoded}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _api_request(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    json_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Make a request to the Confluence REST API."""
    url = f"{_get_base_url()}{path}"
    headers = _get_headers()

    with httpx.Client(timeout=30.0) as client:
        response = client.request(
            method, url, headers=headers, params=params, json=json_data
        )
        response.raise_for_status()
        return response.json()


def search_content(
    cql: str,
    limit: int = 25,
    expand: str | None = None,
) -> dict[str, Any]:
    """Search Confluence using CQL (Confluence Query Language)."""
    params: dict[str, Any] = {"cql": cql, "limit": limit}
    if expand:
        params["expand"] = expand

    return _api_request("GET", "/wiki/rest/api/content/search", params=params)


def get_page_by_id(
    page_id: str,
    expand: str = "body.storage,version,space",
) -> dict[str, Any]:
    """Get a Confluence page by ID."""
    return _api_request(
        "GET",
        f"/wiki/rest/api/content/{page_id}",
        params={"expand": expand},
    )


def get_page_by_title(
    space: str,
    title: str,
    expand: str = "body.storage,version,space",
) -> dict[str, Any] | None:
    """Get a Confluence page by title. Returns None if not found."""
    data = _api_request(
        "GET",
        "/wiki/rest/api/content",
        params={"spaceKey": space, "title": title, "expand": expand},
    )

    results = data.get("results", [])
    return results[0] if results else None


def format_page_result(result: dict[str, Any]) -> dict[str, Any]:
    """Format a search result for consistent output."""
    content = result.get("content", result)

    return {
        "id": content.get("id"),
        "title": content.get("title"),
        "type": content.get("type"),
        "space": content.get("space", {}).get("key") if content.get("space") else None,
        "url": result.get("url") or content.get("_links", {}).get("webui"),
        "excerpt": result.get("excerpt", ""),
        "updated": result.get("lastModified") or content.get("version", {}).get("when"),
    }
