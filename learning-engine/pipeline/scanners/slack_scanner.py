"""
Slack channel scanner.

Scans Slack channel history for messages and threads.
Uses the config-service API to get bot tokens, then
calls Slack API directly.

Generalized from IncidentFox's incident-channel-specific scanner
to work with any channel type.
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

from .base import BaseScanner, ScanResult, ScannedMessage

logger = logging.getLogger(__name__)

CONFIG_SERVICE_URL = "http://localhost:8001"


class SlackScanner(BaseScanner):
    """
    Scans a Slack channel for messages and threads.

    Requires a bot token (retrieved from config-service).
    """

    source_type = "slack"

    def __init__(
        self,
        *,
        channel_external_id: str,
        bot_token: str,
        team_id: str,
        channel_id: Optional[str] = None,
    ):
        self.channel_external_id = channel_external_id
        self.bot_token = bot_token
        self.team_id = team_id
        self.channel_id = channel_id

    async def scan_history(
        self,
        *,
        limit: Optional[int] = None,
        since: Optional[datetime] = None,
        cursor: Optional[str] = None,
    ) -> ScanResult:
        """Scan channel history using conversations.history API."""
        messages = []
        errors = []
        total_scanned = 0
        next_cursor = None

        params: Dict[str, Any] = {
            "channel": self.channel_external_id,
            "limit": min(limit or 200, 200),
        }
        if since:
            params["oldest"] = str(since.timestamp())
        if cursor:
            params["cursor"] = cursor

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.get(
                    "https://slack.com/api/conversations.history",
                    headers={"Authorization": f"Bearer {self.bot_token}"},
                    params=params,
                )
                data = response.json()

                if not data.get("ok"):
                    errors.append(f"Slack API error: {data.get('error', 'unknown')}")
                    return ScanResult(
                        messages=[], total_scanned=0,
                        source_type=self.source_type, errors=errors,
                    )

                for msg in data.get("messages", []):
                    total_scanned += 1

                    if msg.get("subtype") in ("channel_join", "channel_leave", "bot_message"):
                        continue

                    text = msg.get("text", "").strip()
                    if not text or len(text) < 10:
                        continue

                    ts = msg.get("ts", "")
                    timestamp = datetime.fromtimestamp(float(ts)) if ts else None

                    scanned = ScannedMessage(
                        content=text,
                        source_type="slack",
                        source_id=ts,
                        author=msg.get("user"),
                        timestamp=timestamp,
                        thread_id=msg.get("thread_ts") if msg.get("thread_ts") != ts else None,
                        metadata={
                            "channel": self.channel_external_id,
                            "reply_count": msg.get("reply_count", 0),
                        },
                    )
                    messages.append(scanned)

                    if msg.get("reply_count", 0) > 0:
                        thread_messages = await self._scan_thread(client, ts)
                        messages.extend(thread_messages)
                        total_scanned += len(thread_messages)

                meta = data.get("response_metadata", {})
                next_cursor = meta.get("next_cursor")
                if not next_cursor:
                    next_cursor = None

            except Exception as e:
                logger.error(f"Slack scan error: {e}")
                errors.append(str(e))

        return ScanResult(
            messages=messages,
            total_scanned=total_scanned,
            cursor=next_cursor,
            source_type=self.source_type,
            errors=errors,
        )

    async def scan_new(self, *, since_cursor: Optional[str] = None) -> ScanResult:
        """Scan for new messages since the last scan cursor (timestamp)."""
        since = None
        if since_cursor:
            try:
                since = datetime.fromtimestamp(float(since_cursor))
            except (ValueError, TypeError):
                pass
        return await self.scan_history(since=since)

    async def _scan_thread(
        self,
        client: httpx.AsyncClient,
        thread_ts: str,
    ) -> List[ScannedMessage]:
        """Scan a thread for replies."""
        messages = []
        try:
            response = await client.get(
                "https://slack.com/api/conversations.replies",
                headers={"Authorization": f"Bearer {self.bot_token}"},
                params={
                    "channel": self.channel_external_id,
                    "ts": thread_ts,
                    "limit": 100,
                },
            )
            data = response.json()
            if not data.get("ok"):
                return []

            for msg in data.get("messages", [])[1:]:  # Skip parent message
                text = msg.get("text", "").strip()
                if not text or len(text) < 10:
                    continue

                ts = msg.get("ts", "")
                timestamp = datetime.fromtimestamp(float(ts)) if ts else None

                messages.append(
                    ScannedMessage(
                        content=text,
                        source_type="slack",
                        source_id=ts,
                        author=msg.get("user"),
                        timestamp=timestamp,
                        thread_id=thread_ts,
                        metadata={"channel": self.channel_external_id},
                    )
                )
        except Exception as e:
            logger.warning(f"Thread scan error for {thread_ts}: {e}")

        return messages

    @classmethod
    async def from_config(
        cls,
        team_id: str,
        channel_id: str,
        config_service_url: str = CONFIG_SERVICE_URL,
    ) -> "SlackScanner":
        """Create a scanner from config-service channel data."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{config_service_url}/api/v1/channels/{channel_id}",
            )
            channel_data = response.json().get("result", {})

            install_response = await client.get(
                f"{config_service_url}/api/v1/teams/{team_id}/slack-installation",
            )
            install_data = install_response.json().get("result", {})

        return cls(
            channel_external_id=channel_data.get("external_id", ""),
            bot_token=install_data.get("bot_token", ""),
            team_id=team_id,
            channel_id=channel_id,
        )
