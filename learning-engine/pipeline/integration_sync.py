"""
Integration sync pipeline.

Thin wrapper around ConnectorManager for backward compatibility.
The scheduler and server.py call IntegrationSyncer.sync_all() —
this delegates to ConnectorManager which uses the modular connectors.
"""

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"


class IntegrationSyncer:
    """Backward-compatible wrapper around ConnectorManager."""

    def __init__(self, team_id: str = DEFAULT_TEAM_ID):
        self.team_id = team_id

    async def sync_all(self) -> Dict[str, Any]:
        """Sync all configured integrations. Called by the daily scheduler."""
        from connectors.manager import ConnectorManager

        manager = ConnectorManager(team_id=self.team_id)
        return await manager.sync_all()
