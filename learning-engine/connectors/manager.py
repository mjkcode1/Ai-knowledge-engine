"""
Connector Manager — orchestrates all pull connectors.

Replaces the monolithic IntegrationSyncer. Loads active integrations
from DB, instantiates the right connector, runs sync with retry,
and updates sync state.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from connectors.base import BaseConnector, ConnectorDocument, retry_async
from connectors.errors import (
    ConnectorError,
    CredentialExpiredError,
    CredentialMissingError,
    InsufficientPermissionsError,
)

logger = logging.getLogger(__name__)

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"

CONNECTOR_REGISTRY: Dict[str, type] = {}


def _load_registry() -> Dict[str, type]:
    """Lazy-load connector classes to avoid circular imports."""
    if CONNECTOR_REGISTRY:
        return CONNECTOR_REGISTRY

    from connectors.notion import NotionConnector
    from connectors.github import GitHubConnector
    from connectors.confluence import ConfluenceConnector
    from connectors.jira import JiraConnector
    from connectors.linear import LinearConnector
    from connectors.google_drive import GoogleDriveConnector
    from connectors.aws import AWSConnector

    CONNECTOR_REGISTRY.update({
        "notion": NotionConnector,
        "github": GitHubConnector,
        "confluence": ConfluenceConnector,
        "jira": JiraConnector,
        "linear": LinearConnector,
        "google_drive": GoogleDriveConnector,
        "aws": AWSConnector,
    })
    return CONNECTOR_REGISTRY


class ConnectorManager:
    """Orchestrates sync for all active integrations."""

    def __init__(self, team_id: str = DEFAULT_TEAM_ID):
        self.team_id = team_id

    async def sync_all(self) -> Dict[str, Any]:
        """Sync every active integration. Called by scheduler."""
        results = {}
        integrations = await self._load_integrations()

        if not integrations:
            logger.info("no_active_integrations")
            return results

        for integration in integrations:
            int_type = integration["type"]
            result = await self._sync_one(integration)
            results[int_type] = result

        return results

    async def sync_one(self, integration_type: str) -> Dict[str, Any]:
        """Sync a single integration by type."""
        integrations = await self._load_integrations()
        match = next((i for i in integrations if i["type"] == integration_type), None)
        if not match:
            return {"status": "error", "error": f"No active {integration_type} integration"}
        return await self._sync_one(match)

    async def _sync_one(self, integration: Dict[str, Any]) -> Dict[str, Any]:
        """Run a single integration sync with retry and status tracking."""
        int_type = integration["type"]
        int_id = integration["id"]
        config = integration["config"]
        cursor = integration["cursor"]
        last_synced = integration["last_synced_at"]

        registry = _load_registry()
        connector_cls = registry.get(int_type)
        if not connector_cls:
            logger.warning(f"no_connector_for_type type={int_type}")
            return {"status": "skipped", "error": f"No connector for {int_type}"}

        connector: BaseConnector = connector_cls()

        try:
            await retry_async(connector.validate_credentials, config)

            docs_ingested = 0
            docs_accepted = 0

            from agents.teaching import TeachingInterface
            teacher = TeachingInterface(
                team_id=self.team_id,
                use_case="engineering",
                auto_approve_threshold=0.4,
            )

            if last_synced:
                gen, new_cursor = await connector.fetch_since(config, last_synced, cursor)
            else:
                gen = connector.fetch_all(config)
                new_cursor = cursor

            async for doc in gen:
                docs_ingested += 1
                try:
                    text = f"Document: {doc.title}\nSource: {doc.source_url or doc.source_type}\n\n{doc.content[:5000]}"
                    result = await teacher.teach(
                        text,
                        source_type=doc.source_type,
                        source=doc.source_url,
                    )
                    if result.status.value in ("accepted", "merged"):
                        docs_accepted += 1
                except Exception as e:
                    logger.warning(f"teach_failed source={doc.source_type} title={doc.title[:50]}: {e}")

            await self._update_sync_status(int_id, new_cursor=new_cursor)

            sync_result = {
                "status": "synced",
                "type": int_type,
                "docs_ingested": docs_ingested,
                "docs_accepted": docs_accepted,
            }
            logger.info(f"sync_complete type={int_type} ingested={docs_ingested} accepted={docs_accepted}")
            return sync_result

        except (CredentialExpiredError, CredentialMissingError, InsufficientPermissionsError) as e:
            error_type = type(e).__name__
            logger.error(f"auth_error type={int_type} error={error_type}: {e}")
            await self._update_sync_status(int_id, status="error", error=str(e))
            return {"status": "error", "type": int_type, "error": error_type}

        except Exception as e:
            logger.error(f"sync_failed type={int_type}: {e}")
            await self._update_sync_status(int_id, error=str(e))
            return {"status": "error", "type": int_type, "error": str(e)}

    async def _load_integrations(self):
        """Load active integrations from DB."""
        from core.db import async_session_factory
        from sqlalchemy import text

        async with async_session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, type, config_enc, status, last_synced_at, sync_cursor
                    FROM integrations
                    WHERE team_id = :team_id AND status = 'active'
                """),
                {"team_id": self.team_id},
            )
            rows = result.fetchall()

        return [
            {
                "id": row.id,
                "type": row.type,
                "config": row.config_enc or {},
                "cursor": row.sync_cursor or {},
                "last_synced_at": row.last_synced_at,
            }
            for row in rows
        ]

    async def _update_sync_status(
        self,
        integration_id,
        *,
        new_cursor: Optional[dict] = None,
        status: Optional[str] = None,
        error: Optional[str] = None,
    ):
        """Update integration sync state in DB."""
        from core.db import async_session_factory
        from sqlalchemy import text
        import json

        now = datetime.now(timezone.utc).isoformat()
        sets = ["updated_at = :now"]
        params: Dict[str, Any] = {"id": str(integration_id), "now": now}

        if error:
            sets.append("error_message = :error")
            sets.append("error_at = :now")
            params["error"] = error
            if status:
                sets.append("status = :status")
                params["status"] = status
        else:
            sets.append("last_synced_at = :now")
            sets.append("error_message = NULL")
            sets.append("error_at = NULL")
            if new_cursor is not None:
                sets.append("sync_cursor = :cursor::jsonb")
                params["cursor"] = json.dumps(new_cursor)

        query = f"UPDATE integrations SET {', '.join(sets)} WHERE id = :id"

        async with async_session_factory() as session:
            await session.execute(text(query), params)
            await session.commit()
