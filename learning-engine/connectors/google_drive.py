"""
Google Drive / Google Docs connector.

Fetches documents from Google Drive using OAuth access token.
Supports Google Docs (native), PDFs (metadata only), and plain text files.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, Optional

import httpx

from connectors.base import BaseConnector, ConnectorDocument
from connectors.errors import (
    ConnectorError,
    CredentialExpiredError,
    CredentialMissingError,
    InsufficientPermissionsError,
    RateLimitError,
)

DRIVE_API = "https://www.googleapis.com/drive/v3"
DOCS_EXPORT_MIME = "text/plain"

SUPPORTED_MIME_TYPES = [
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.presentation",
    "text/plain",
    "text/markdown",
    "text/html",
]

MAX_CONTENT_SIZE = 50000


def _parse_rfc3339(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


class GoogleDriveConnector(BaseConnector):
    source_type = "google_drive"

    def _headers(self, token: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        token = config.get("access_token", "")
        if not token:
            raise CredentialMissingError("No Google access token configured", "google_drive")

        async with httpx.AsyncClient(timeout=10.0, headers=self._headers(token)) as client:
            resp = await client.get(f"{DRIVE_API}/about", params={"fields": "user"})
            if resp.status_code == 401:
                raise CredentialExpiredError("Google token expired or invalid", "google_drive")
            if resp.status_code == 403:
                raise InsufficientPermissionsError("Google token lacks Drive permissions", "google_drive")
            if resp.status_code == 429:
                raise RateLimitError("Google API rate limit", 60, "google_drive")
            if resp.status_code != 200:
                raise ConnectorError(f"Google Drive validation failed: {resp.status_code}", "google_drive")

    async def fetch_all(self, config: Dict[str, Any]) -> AsyncGenerator[ConnectorDocument, None]:
        async for doc in self._fetch_files(config, last_synced=None):
            yield doc

    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        async def _gen() -> AsyncGenerator[ConnectorDocument, None]:
            async for doc in self._fetch_files(config, last_synced):
                yield doc

        return _gen(), dict(cursor)

    async def _fetch_files(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
    ) -> AsyncGenerator[ConnectorDocument, None]:
        token = config.get("access_token", "")
        if not token:
            return

        headers = self._headers(token)
        mime_filter = " or ".join(f"mimeType='{m}'" for m in SUPPORTED_MIME_TYPES)
        query = f"({mime_filter}) and trashed=false"

        if last_synced:
            ts = last_synced.strftime("%Y-%m-%dT%H:%M:%S")
            query += f" and modifiedTime > '{ts}'"

        page_token = None

        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            while True:
                params: Dict[str, Any] = {
                    "q": query,
                    "fields": "nextPageToken,files(id,name,mimeType,modifiedTime,webViewLink,owners)",
                    "pageSize": 100,
                    "orderBy": "modifiedTime desc",
                }
                if page_token:
                    params["pageToken"] = page_token

                resp = await client.get(f"{DRIVE_API}/files", params=params)

                if resp.status_code == 429:
                    await asyncio.sleep(5)
                    continue
                if resp.status_code == 401:
                    raise CredentialExpiredError("Google token expired during sync", "google_drive")
                if resp.status_code != 200:
                    break

                data = resp.json()

                for file in data.get("files", []):
                    content = await self._fetch_file_content(client, file)
                    if not content or len(content.strip()) < 30:
                        continue

                    owners = file.get("owners", [])
                    author = owners[0].get("displayName", "") if owners else None
                    updated_at = _parse_rfc3339(file.get("modifiedTime"))

                    yield ConnectorDocument(
                        content=content,
                        title=file.get("name", "Untitled"),
                        source_type=self.source_type,
                        source_url=file.get("webViewLink"),
                        source_id=f"gdrive:{file['id']}",
                        author=author,
                        updated_at=updated_at,
                    )

                page_token = data.get("nextPageToken")
                if not page_token:
                    break

    async def _fetch_file_content(
        self, client: httpx.AsyncClient, file: Dict[str, Any]
    ) -> Optional[str]:
        file_id = file["id"]
        mime = file.get("mimeType", "")

        try:
            if mime.startswith("application/vnd.google-apps."):
                resp = await client.get(
                    f"{DRIVE_API}/files/{file_id}/export",
                    params={"mimeType": DOCS_EXPORT_MIME},
                )
            else:
                resp = await client.get(
                    f"{DRIVE_API}/files/{file_id}",
                    params={"alt": "media"},
                )

            if resp.status_code == 429:
                await asyncio.sleep(2)
                return None
            if resp.status_code != 200:
                return None

            content = resp.text
            if len(content) > MAX_CONTENT_SIZE:
                content = content[:MAX_CONTENT_SIZE]
            return content

        except Exception:
            return None
