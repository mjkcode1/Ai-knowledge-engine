"""
Installation Store — Token Persistence via Config Service

Stores and retrieves Slack OAuth installation data through
the config-service API instead of a local database.
"""

import structlog
from slack_sdk.oauth.installation_store.async_installation_store import (
    AsyncInstallationStore,
)
from slack_sdk.oauth.installation_store.models.bot import Bot
from slack_sdk.oauth.installation_store.models.installation import Installation

from config_client import ConfigClient

logger = structlog.get_logger(__name__)
config_client = ConfigClient()


class ConfigServiceInstallationStore(AsyncInstallationStore):
    """Slack OAuth installation store backed by config-service."""

    async def async_save(self, installation: Installation):
        """Save an OAuth installation to config-service."""
        try:
            await config_client.save_installation(
                {
                    "team_id": installation.team_id or "",
                    "workspace_id": installation.team_id or "",
                    "workspace_name": installation.team_name or "",
                    "bot_token_enc": installation.bot_token or "",
                    "bot_user_id": installation.bot_user_id or "",
                    "data": {
                        "app_id": installation.app_id,
                        "enterprise_id": installation.enterprise_id,
                        "user_id": installation.user_id,
                        "user_token": installation.user_token,
                    },
                }
            )
            logger.info(
                "installation_saved",
                workspace_id=installation.team_id,
            )
        except Exception as e:
            logger.error("installation_save_failed", error=str(e))
            raise

    async def async_find_bot(
        self,
        *,
        enterprise_id: str | None,
        team_id: str | None,
        is_enterprise_install: bool | None = False,
    ) -> Bot | None:
        """Find a bot installation by workspace ID."""
        if not team_id:
            return None

        try:
            installation = await config_client.get_installation(team_id)
            if not installation:
                return None

            return Bot(
                app_id=installation.get("data", {}).get("app_id", ""),
                enterprise_id=enterprise_id,
                team_id=team_id,
                bot_token=installation.get("bot_token_enc", ""),
                bot_user_id=installation.get("bot_user_id", ""),
            )
        except Exception as e:
            logger.error("bot_find_failed", team_id=team_id, error=str(e))
            return None

    async def async_find_installation(
        self,
        *,
        enterprise_id: str | None,
        team_id: str | None,
        user_id: str | None = None,
        is_enterprise_install: bool | None = False,
    ) -> Installation | None:
        """Find a full installation by workspace ID."""
        if not team_id:
            return None

        try:
            data = await config_client.get_installation(team_id)
            if not data:
                return None

            return Installation(
                app_id=data.get("data", {}).get("app_id", ""),
                enterprise_id=enterprise_id,
                team_id=team_id,
                team_name=data.get("workspace_name", ""),
                bot_token=data.get("bot_token_enc", ""),
                bot_user_id=data.get("bot_user_id", ""),
                user_id=data.get("data", {}).get("user_id"),
                user_token=data.get("data", {}).get("user_token"),
            )
        except Exception as e:
            logger.error("installation_find_failed", team_id=team_id, error=str(e))
            return None
