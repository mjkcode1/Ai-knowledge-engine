import base64
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, Optional

import httpx

from connectors.base import BaseConnector, ConnectorDocument
from connectors.errors import (
    CredentialExpiredError,
    CredentialMissingError,
    InsufficientPermissionsError,
    RateLimitError,
)


def _parse_iso8601(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _extract_description(fields: Dict[str, Any]) -> str:
    desc = fields.get("description")
    if desc is None:
        return ""
    if isinstance(desc, dict):
        if desc.get("type") == "doc" and "content" in desc:
            parts = []

            def walk(node: Dict[str, Any]) -> None:
                if node.get("type") == "text" and "text" in node:
                    parts.append(node["text"])
                for child in node.get("content", []):
                    walk(child)

            walk(desc)
            return "".join(parts)
        return str(desc)
    return str(desc)


class JiraConnector(BaseConnector):
    source_type = "jira"

    def _auth_headers(self, email: str, api_token: str) -> Dict[str, str]:
        auth = base64.b64encode(f"{email}:{api_token}".encode()).decode()
        return {"Authorization": f"Basic {auth}", "Accept": "application/json"}

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        url = config.get("url", "")
        email = config.get("email", "")
        api_token = config.get("api_token", "")

        if not all([url, email, api_token]):
            raise CredentialMissingError(
                "Jira URL, email, or api_token missing", "jira"
            )

        headers = self._auth_headers(email, api_token)
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            resp = await client.get(f"{url.rstrip('/')}/rest/api/3/myself")
            if resp.status_code == 401:
                raise CredentialExpiredError("Jira credentials invalid", "jira")
            if resp.status_code == 403:
                raise InsufficientPermissionsError(
                    "Jira permission denied", "jira"
                )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Jira rate limit", retry_after, "jira")

    async def fetch_all(self, config: Dict[str, Any]) -> AsyncGenerator[ConnectorDocument, None]:
        async for doc in self._fetch_issues(config, last_synced=None):
            yield doc

    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        async def _gen() -> AsyncGenerator[ConnectorDocument, None]:
            async for doc in self._fetch_issues(config, last_synced):
                yield doc

        return _gen(), dict(cursor)

    async def _fetch_issues(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
    ) -> AsyncGenerator[ConnectorDocument, None]:
        url = config.get("url", "")
        email = config.get("email", "")
        api_token = config.get("api_token", "")

        if not all([url, email, api_token]):
            return

        if last_synced:
            since_str = last_synced.strftime("%Y-%m-%d %H:%M")
            jql = f'updated >= "{since_str}" ORDER BY updated DESC'
        else:
            jql = "updated >= -14d ORDER BY updated DESC"

        headers = self._auth_headers(email, api_token)
        max_results = 20

        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            resp = await client.post(
                f"{url.rstrip('/')}/rest/api/3/search/jql",
                json={
                    "jql": jql,
                    "maxResults": max_results,
                    "fields": [
                        "summary",
                        "status",
                        "priority",
                        "assignee",
                        "description",
                    ],
                },
            )
            if resp.status_code == 401:
                raise CredentialExpiredError("Jira token expired", "jira")
            if resp.status_code == 403:
                raise InsufficientPermissionsError(
                    "Jira permission denied", "jira"
                )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Jira rate limit", retry_after, "jira")
            if resp.status_code != 200:
                return

            data = resp.json()
            for item in data.get("issues", []):
                fields = item.get("fields", {})
                key = item.get("key", "")
                summary = fields.get("summary", "") or ""
                status = (fields.get("status") or {}).get("name", "")
                priority = (fields.get("priority") or {}).get("name", "")
                assignee = (fields.get("assignee") or {}).get("displayName", "")
                description = _extract_description(fields)
                if len(description) > 2000:
                    description = description[:2000]

                content_parts = [
                    f"Status: {status}",
                    f"Priority: {priority}",
                    f"Assignee: {assignee}",
                    "",
                    description,
                ]
                content = "\n".join(content_parts).strip()

                updated_str = fields.get("updated")
                updated_at = _parse_iso8601(updated_str)
                source_url = f"{url.rstrip('/')}/browse/{key}" if key else None

                yield ConnectorDocument(
                    content=content,
                    title=f"{key} — {summary}" if key else summary,
                    source_type=self.source_type,
                    source_url=source_url,
                    source_id=key or None,
                    updated_at=updated_at,
                )
