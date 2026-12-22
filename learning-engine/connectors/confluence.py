import base64
import re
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


def _strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).strip()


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


class ConfluenceConnector(BaseConnector):
    source_type = "confluence"

    def _auth_headers(self, email: str, api_token: str) -> Dict[str, str]:
        auth = base64.b64encode(f"{email}:{api_token}".encode()).decode()
        return {"Authorization": f"Basic {auth}", "Accept": "application/json"}

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        url = config.get("url", "")
        email = config.get("email", "")
        api_token = config.get("api_token", "")

        if not all([url, email, api_token]):
            raise CredentialMissingError(
                "Confluence URL, email, or api_token missing", "confluence"
            )

        headers = self._auth_headers(email, api_token)
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            resp = await client.get(
                f"{url.rstrip('/')}/wiki/rest/api/space",
                params={"limit": 1},
            )
            if resp.status_code == 401:
                raise CredentialExpiredError(
                    "Confluence credentials invalid", "confluence"
                )
            if resp.status_code == 403:
                raise InsufficientPermissionsError(
                    "Confluence permission denied", "confluence"
                )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Confluence rate limit", retry_after, "confluence")

    async def fetch_all(self, config: Dict[str, Any]) -> AsyncGenerator[ConnectorDocument, None]:
        async for doc in self._fetch_pages(config, last_synced=None):
            yield doc

    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        async def _gen() -> AsyncGenerator[ConnectorDocument, None]:
            async for doc in self._fetch_pages(config, last_synced):
                yield doc

        return _gen(), dict(cursor)

    async def _fetch_pages(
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
            since_str = last_synced.strftime("%Y-%m-%d")
            cql = f"type = page AND lastModified >= '{since_str}' ORDER BY lastModified DESC"
        else:
            cql = "type = page AND lastModified >= now('-30d') ORDER BY lastModified DESC"

        headers = self._auth_headers(email, api_token)
        limit = 25
        start = 0

        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            while True:
                resp = await client.get(
                    f"{url.rstrip('/')}/wiki/rest/api/content/search",
                    params={
                        "cql": cql,
                        "limit": limit,
                        "start": start,
                        "expand": "body.storage",
                    },
                )
                if resp.status_code == 429:
                    retry_after = int(resp.headers.get("Retry-After", "60"))
                    raise RateLimitError(
                        "Confluence rate limit", retry_after, "confluence"
                    )
                if resp.status_code != 200:
                    break

                data = resp.json()
                results = data.get("results", [])
                if not results:
                    break

                for item in results:
                    body_html = item.get("body", {}).get("storage", {}).get("value", "")
                    text = _strip_html(body_html)
                    page_id = item.get("id", "")
                    webui = item.get("_links", {}).get("webui", "")
                    source_url = f"{url.rstrip('/')}/wiki{webui}" if webui else None
                    version = item.get("version", {})
                    updated_str = version.get("when")
                    updated_at = _parse_iso8601(updated_str)
                    history = item.get("history", {})
                    last_updated = history.get("lastUpdated", {})
                    author_info = last_updated.get("by", {})
                    author = author_info.get("displayName") or author_info.get("username")

                    yield ConnectorDocument(
                        content=text,
                        title=item.get("title", ""),
                        source_type=self.source_type,
                        source_url=source_url,
                        source_id=page_id or None,
                        author=author,
                        updated_at=updated_at,
                    )

                if len(results) < limit:
                    break
                start += limit
