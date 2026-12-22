import asyncio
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


class NotionConnector(BaseConnector):
    source_type = "notion"

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        api_key = config.get("api_key", "")
        if not api_key:
            raise CredentialMissingError("No Notion API key configured", "notion")

        headers = self._headers(api_key)
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            resp = await client.post(
                "https://api.notion.com/v1/search",
                json={"page_size": 1},
            )
            if resp.status_code == 401:
                raise CredentialExpiredError("Notion token is invalid or expired", "notion")
            if resp.status_code == 403:
                raise InsufficientPermissionsError("Notion token lacks permissions", "notion")
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60"))
                raise RateLimitError("Notion rate limit", retry_after, "notion")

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

        return _gen(), cursor

    async def _fetch_pages(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
    ) -> AsyncGenerator[ConnectorDocument, None]:
        api_key = config.get("api_key", "")
        if not api_key:
            return

        headers = self._headers(api_key)
        has_more = True
        start_cursor = None

        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            while has_more:
                body: Dict[str, Any] = {
                    "sort": {"direction": "descending", "timestamp": "last_edited_time"},
                    "page_size": 100,
                }
                if start_cursor:
                    body["start_cursor"] = start_cursor

                resp = await client.post(
                    "https://api.notion.com/v1/search",
                    json=body,
                )
                if resp.status_code == 429:
                    retry_after = int(resp.headers.get("Retry-After", "5"))
                    await asyncio.sleep(retry_after)
                    continue
                if resp.status_code != 200:
                    break

                data = resp.json()
                has_more = data.get("has_more", False)
                start_cursor = data.get("next_cursor")

                for item in data.get("results", []):
                    if item.get("object") != "page":
                        continue

                    edited_time = item.get("last_edited_time", "")
                    if last_synced and edited_time:
                        edited_dt = datetime.fromisoformat(
                            edited_time.replace("Z", "+00:00")
                        )
                        if edited_dt.tzinfo is None:
                            edited_dt = edited_dt.replace(tzinfo=timezone.utc)
                        if edited_dt <= last_synced:
                            has_more = False
                            return

                    title = self._extract_title(item)
                    content = await self._fetch_block_content(client, item["id"])
                    url = item.get("url", "")
                    page_id = item.get("id", "")

                    updated_at = None
                    if edited_time:
                        updated_at = datetime.fromisoformat(
                            edited_time.replace("Z", "+00:00")
                        )
                        if updated_at.tzinfo is None:
                            updated_at = updated_at.replace(tzinfo=timezone.utc)

                    yield ConnectorDocument(
                        content=content,
                        title=title,
                        source_type=self.source_type,
                        source_url=url or None,
                        source_id=page_id or None,
                        updated_at=updated_at,
                    )

    def _headers(self, api_key: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        }

    def _extract_title(self, page: Dict[str, Any]) -> str:
        props = page.get("properties", {})
        for prop in props.values():
            if prop.get("type") == "title" and prop.get("title"):
                parts = [t.get("plain_text", "") for t in prop["title"]]
                return " ".join(parts).strip()
        return "Untitled"

    async def _fetch_block_content(
        self, client: httpx.AsyncClient, page_id: str
    ) -> str:
        text_parts = []
        has_more = True
        start_cursor = None

        while has_more:
            params: Dict[str, Any] = {"page_size": 100}
            if start_cursor:
                params["start_cursor"] = start_cursor

            resp = await client.get(
                f"https://api.notion.com/v1/blocks/{page_id}/children",
                params=params,
            )
            if resp.status_code == 429:
                await asyncio.sleep(int(resp.headers.get("Retry-After", "2")))
                continue
            if resp.status_code != 200:
                break

            data = resp.json()
            has_more = data.get("has_more", False)
            start_cursor = data.get("next_cursor")

            for block in data.get("results", []):
                block_type = block.get("type", "")
                block_data = block.get(block_type, {})

                if "rich_text" in block_data:
                    for rt in block_data["rich_text"]:
                        text_parts.append(rt.get("plain_text", ""))

                if block_type == "child_page":
                    child_title = block_data.get("title", "")
                    if child_title:
                        text_parts.append(f"\n[Child page: {child_title}]")

                if block_type == "child_database":
                    db_title = block_data.get("title", "")
                    if db_title:
                        text_parts.append(f"\n[Database: {db_title}]")

        return "\n".join(text_parts)
