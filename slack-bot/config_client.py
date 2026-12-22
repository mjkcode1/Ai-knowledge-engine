"""
Config Service Client

Async HTTP client for the config-service API.
Used by slack-bot to manage channels, installations, and analytics.
"""

import os
from typing import Any, Dict, Optional

import httpx
import structlog

logger = structlog.get_logger(__name__)

CONFIG_SERVICE_URL = os.environ.get("CONFIG_SERVICE_URL", "http://localhost:8001")


class ConfigClient:
    """Async client for config-service."""

    def __init__(self, base_url: str = CONFIG_SERVICE_URL):
        self.base_url = base_url.rstrip("/")

    def _client(self, team_id: Optional[str] = None) -> httpx.AsyncClient:
        headers = {}
        if team_id:
            headers["X-Team-ID"] = team_id
        return httpx.AsyncClient(base_url=self.base_url, headers=headers, timeout=30.0)

    # -------------------------------------------------------------------------
    # Installations
    # -------------------------------------------------------------------------

    async def get_installation(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        """Get Slack installation by workspace ID."""
        async with self._client() as client:
            resp = await client.get(f"/api/v1/installations/slack/{workspace_id}")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json().get("result")

    async def save_installation(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Save or update a Slack installation."""
        async with self._client() as client:
            resp = await client.post("/api/v1/installations/slack", json=data)
            resp.raise_for_status()
            return resp.json().get("result")

    # -------------------------------------------------------------------------
    # Channels
    # -------------------------------------------------------------------------

    async def get_channel_by_external_id(
        self, platform: str, external_id: str
    ) -> Optional[Dict[str, Any]]:
        """Look up a channel by platform + external ID."""
        async with self._client() as client:
            resp = await client.get(
                f"/api/v1/channels/by-external/{platform}/{external_id}"
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json().get("result")

    async def create_channel(
        self, team_id: str, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Register a new channel."""
        async with self._client(team_id) as client:
            resp = await client.post("/api/v1/channels/", json=data)
            resp.raise_for_status()
            return resp.json().get("result")

    async def create_buddy_channel(
        self, team_id: str, channel_id: str, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create the buddy channel for a configured channel."""
        async with self._client(team_id) as client:
            resp = await client.post(f"/api/v1/channels/{channel_id}/buddy", json=data)
            resp.raise_for_status()
            return resp.json().get("result")

    async def update_onboarding_status(
        self, team_id: str, channel_id: str, status: str
    ) -> None:
        """Update channel onboarding status."""
        async with self._client(team_id) as client:
            resp = await client.patch(
                f"/api/v1/channels/{channel_id}/onboarding-status",
                params={"status": status},
            )
            resp.raise_for_status()

    # -------------------------------------------------------------------------
    # Analytics
    # -------------------------------------------------------------------------

    async def record_event(
        self,
        team_id: str,
        event_type: str,
        metadata: Dict[str, Any] = {},
        channel_id: Optional[str] = None,
    ) -> None:
        """Record a usage event."""
        async with self._client(team_id) as client:
            resp = await client.post(
                "/api/v1/analytics/record",
                params={
                    "event_type": event_type,
                    "channel_id": channel_id,
                },
                json=metadata,
            )
            if resp.status_code != 200:
                logger.warning(
                    "failed_to_record_event",
                    event_type=event_type,
                    status=resp.status_code,
                )

    # -------------------------------------------------------------------------
    # Buddy Channels
    # -------------------------------------------------------------------------

    async def get_buddy_channel(
        self, channel_id: str
    ) -> Optional[Dict[str, Any]]:
        """Get the buddy channel for a configured channel."""
        async with self._client() as client:
            resp = await client.get(f"/api/v1/channels/{channel_id}/buddy")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json().get("result")

    # -------------------------------------------------------------------------
    # Teams
    # -------------------------------------------------------------------------

    async def get_team(self, team_id: str) -> Optional[Dict[str, Any]]:
        """Get team by ID."""
        async with self._client() as client:
            resp = await client.get(f"/api/v1/teams/{team_id}")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json().get("result")

    async def get_team_channels(self, team_id: str) -> list:
        """Get all channels for a team."""
        async with self._client(team_id) as client:
            resp = await client.get("/api/v1/channels/")
            resp.raise_for_status()
            return resp.json().get("result", [])

    # -------------------------------------------------------------------------
    # Knowledge Stats
    # -------------------------------------------------------------------------

    async def get_knowledge_stats(
        self, team_id: str, learning_engine_url: str = "http://localhost:8002"
    ) -> Dict[str, Any]:
        """Get knowledge base stats from learning engine."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{learning_engine_url}/api/v1/knowledge/stats",
                params={"team_id": team_id},
            )
            if resp.status_code != 200:
                return {"total_nodes": 0}
            return resp.json().get("result", {})

    async def get_weekly_report(
        self, team_id: str, learning_engine_url: str = "http://localhost:8002"
    ) -> Dict[str, Any]:
        """Get weekly learning report from learning engine."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{learning_engine_url}/api/v1/report/weekly",
                params={"team_id": team_id},
            )
            if resp.status_code != 200:
                return {}
            return resp.json().get("result", {})
