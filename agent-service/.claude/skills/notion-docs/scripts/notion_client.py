"""Notion API client using direct token authentication.

Set NOTION_API_KEY environment variable with a Notion internal integration token.
"""

import os
from typing import Any

import httpx

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _get_headers() -> dict[str, str]:
    api_key = os.getenv("NOTION_API_KEY")
    if not api_key:
        raise RuntimeError("NOTION_API_KEY environment variable is required.")

    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Notion-Version": NOTION_VERSION,
    }


def _api_request(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Make a request to the Notion API."""
    url = f"{NOTION_API_BASE}/{path.lstrip('/')}"

    with httpx.Client(timeout=30.0) as client:
        response = client.request(
            method, url, headers=_get_headers(), params=params, json=json_body
        )
        response.raise_for_status()
        return None if response.status_code == 204 else response.json()


def search_pages(
    query: str,
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Search for pages in Notion.

    Returns a list of page result dicts with id, title, url, last_edited.
    """
    body: dict[str, Any] = {
        "query": query,
        "filter": {"value": "page", "property": "object"},
        "page_size": min(max_results, 100),
    }

    data = _api_request("POST", "search", json_body=body)
    if not data:
        return []

    pages = []
    for result in data.get("results", []):
        title_parts = []
        for prop in result.get("properties", {}).values():
            if prop.get("type") == "title":
                for text_obj in prop.get("title", []):
                    title_parts.append(text_obj.get("plain_text", ""))

        pages.append({
            "id": result.get("id"),
            "title": " ".join(title_parts) or "(Untitled)",
            "url": result.get("url"),
            "last_edited": result.get("last_edited_time"),
            "created": result.get("created_time"),
        })

    return pages


def get_page(page_id: str) -> dict[str, Any]:
    """Get page metadata."""
    data = _api_request("GET", f"pages/{page_id}")
    if not data:
        raise RuntimeError(f"Page {page_id} not found")
    return data


def get_page_content(page_id: str) -> list[dict[str, Any]]:
    """Get all blocks (content) of a page.

    Returns a list of block objects. Text content is in the block type's
    rich_text array.
    """
    data = _api_request("GET", f"blocks/{page_id}/children", params={"page_size": 100})
    if not data:
        return []

    blocks = data.get("results", [])

    extracted = []
    for block in blocks:
        block_type = block.get("type", "")
        block_data = block.get(block_type, {})
        rich_text = block_data.get("rich_text", [])
        text = " ".join(t.get("plain_text", "") for t in rich_text)

        extracted.append({
            "type": block_type,
            "text": text,
            "has_children": block.get("has_children", False),
        })

    return extracted
