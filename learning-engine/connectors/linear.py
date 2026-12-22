from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, Optional

import httpx

from connectors.base import BaseConnector, ConnectorDocument
from connectors.errors import (
    CredentialExpiredError,
    CredentialMissingError,
    ConnectorError,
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


class LinearConnector(BaseConnector):
    source_type = "linear"

    def _headers(self, api_key: str) -> Dict[str, str]:
        return {"Authorization": api_key, "Content-Type": "application/json"}

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        api_key = config.get("api_key", "")
        if not api_key:
            raise CredentialMissingError(
                "No Linear API key configured", "linear"
            )

        headers = self._headers(api_key)
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            resp = await client.post(
                "https://api.linear.app/graphql",
                json={"query": "{ viewer { id } }"},
            )
            if resp.status_code == 401:
                raise CredentialExpiredError(
                    "Linear API key invalid", "linear"
                )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Linear rate limit", retry_after, "linear")
            if resp.status_code != 200:
                raise ConnectorError(
                    f"Linear validation failed: {resp.status_code}", "linear"
                )
            data = resp.json()
            if data.get("errors"):
                raise CredentialExpiredError(
                    "Linear API key invalid", "linear"
                )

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
        api_key = config.get("api_key", "")
        if not api_key:
            return

        if last_synced:
            since_str = last_synced.isoformat()
            filter_clause = f'filter: {{ updatedAt: {{ gte: "{since_str}" }} }}'
        else:
            filter_clause = 'filter: { updatedAt: { gte: "-P14D" } }'

        query = f"""
        query {{
            issues(first: 20, orderBy: updatedAt, {filter_clause}) {{
                nodes {{
                    identifier
                    title
                    state {{ name }}
                    priority
                    assignee {{ name }}
                    description
                    url
                    updatedAt
                }}
            }}
        }}
        """

        headers = self._headers(api_key)

        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            resp = await client.post(
                "https://api.linear.app/graphql",
                json={"query": query},
            )
            if resp.status_code == 401:
                raise CredentialExpiredError("Linear API key expired", "linear")
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Linear rate limit", retry_after, "linear")
            if resp.status_code != 200:
                return

            data = resp.json()
            if data.get("errors"):
                return

            nodes = data.get("data", {}).get("issues", {}).get("nodes", [])
            for node in nodes:
                identifier = node.get("identifier", "")
                title = node.get("title", "")
                state = (node.get("state") or {}).get("name", "")
                priority = str(node.get("priority", ""))
                assignee = (node.get("assignee") or {}).get("name", "")
                description = node.get("description", "") or ""
                if len(description) > 2000:
                    description = description[:2000]
                url = node.get("url", "")
                updated_str = node.get("updatedAt")
                updated_at = _parse_iso8601(updated_str)

                content_parts = [
                    f"Status: {state}",
                    f"Priority: {priority}",
                    f"Assignee: {assignee}",
                    "",
                    description,
                ]
                content = "\n".join(content_parts).strip()

                doc_title = f"{identifier} — {title}" if identifier else title

                yield ConnectorDocument(
                    content=content,
                    title=doc_title,
                    source_type=self.source_type,
                    source_url=url or None,
                    source_id=identifier or None,
                    updated_at=updated_at,
                )
