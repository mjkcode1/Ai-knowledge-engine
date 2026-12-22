"""Slack API client using direct token authentication.

Set SLACK_BOT_TOKEN for bot operations (channel history, posting).
Set SLACK_USER_TOKEN for search operations (search.messages requires a user token).
"""

import datetime
import os
from typing import Any

import httpx

SLACK_API_BASE = "https://slack.com/api"


def _get_token(user_token: bool = False) -> str:
    """Get the appropriate Slack token.

    Args:
        user_token: If True, prefer SLACK_USER_TOKEN (needed for search).
    """
    if user_token:
        token = os.getenv("SLACK_USER_TOKEN") or os.getenv("SLACK_BOT_TOKEN")
    else:
        token = os.getenv("SLACK_BOT_TOKEN")

    if not token:
        raise RuntimeError(
            "SLACK_BOT_TOKEN environment variable is required. "
            "For search operations, set SLACK_USER_TOKEN as well."
        )
    return token


def _get_headers(user_token: bool = False) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_get_token(user_token)}",
        "Content-Type": "application/json; charset=utf-8",
    }


def api_request(
    method: str,
    endpoint: str,
    params: dict[str, Any] | None = None,
    json_data: dict[str, Any] | None = None,
    user_token: bool = False,
) -> dict[str, Any]:
    """Make a request to the Slack API.

    Raises:
        RuntimeError: If the request fails or Slack returns ok=false.
    """
    url = f"{SLACK_API_BASE}/{endpoint.lstrip('/')}"
    headers = _get_headers(user_token)

    with httpx.Client(timeout=60.0) as client:
        response = client.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            json=json_data,
        )

        if response.status_code >= 400:
            raise RuntimeError(
                f"Slack API error {response.status_code}: {response.text}"
            )

        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"Slack API error: {data.get('error', 'unknown')}")

        return data


def search_messages(
    query: str,
    count: int = 20,
    sort: str = "timestamp",
    sort_dir: str = "desc",
) -> dict[str, Any]:
    """Search for messages across channels (requires user token)."""
    return api_request(
        "GET",
        "search.messages",
        params={
            "query": query,
            "count": count,
            "sort": sort,
            "sort_dir": sort_dir,
        },
        user_token=True,
    )


def get_channel_history(
    channel_id: str,
    limit: int = 100,
    oldest: str | None = None,
    latest: str | None = None,
) -> dict[str, Any]:
    """Get message history from a channel."""
    params: dict[str, Any] = {"channel": channel_id, "limit": limit}
    if oldest:
        params["oldest"] = oldest
    if latest:
        params["latest"] = latest

    return api_request("GET", "conversations.history", params=params)


def get_thread_replies(
    channel_id: str,
    thread_ts: str,
    limit: int = 100,
) -> dict[str, Any]:
    """Get replies to a thread."""
    return api_request(
        "GET",
        "conversations.replies",
        params={
            "channel": channel_id,
            "ts": thread_ts,
            "limit": limit,
        },
    )


def post_message(
    channel_id: str,
    text: str,
    thread_ts: str | None = None,
) -> dict[str, Any]:
    """Post a message to a channel."""
    data: dict[str, Any] = {"channel": channel_id, "text": text}
    if thread_ts:
        data["thread_ts"] = thread_ts

    return api_request("POST", "chat.postMessage", json_data=data)


def get_user_info(user_id: str) -> dict[str, Any]:
    """Get user profile information."""
    return api_request("GET", "users.info", params={"user": user_id})


def format_message(message: dict[str, Any], include_user: bool = True) -> str:
    """Format a Slack message for display."""
    ts = message.get("ts", "")
    text = message.get("text", "")[:500]
    user = message.get("user", "unknown")

    if ts:
        try:
            dt = datetime.datetime.fromtimestamp(float(ts))
            time_str = dt.strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, OSError):
            time_str = ts
    else:
        time_str = "unknown"

    output = f"[{time_str}]"
    if include_user:
        output += f" <{user}>"
    output += f": {text}"

    if message.get("reply_count"):
        output += f" ({message['reply_count']} replies)"

    return output
