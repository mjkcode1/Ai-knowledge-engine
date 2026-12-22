"""
Slack Bot — Main Application

Slack Bolt app with:
- Multi-workspace OAuth
- Socket Mode (dev) + HTTP (production)
- Event routing to setup_handler and chat_handler
- App Home tab
- Settings slash command (R6)
"""

import os

import structlog
from slack_bolt.app.async_app import AsyncApp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.oauth.async_oauth_settings import AsyncOAuthSettings
from slack_sdk.web.async_client import AsyncWebClient

from config_client import ConfigClient
from installation_store import ConfigServiceInstallationStore

logger = structlog.get_logger(__name__)

# Environment
SLACK_CLIENT_ID = os.environ.get("SLACK_CLIENT_ID", "")
SLACK_CLIENT_SECRET = os.environ.get("SLACK_CLIENT_SECRET", "")
SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET", "")
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "")

config_client = ConfigClient()


def create_app() -> AsyncApp:
    """Create the Slack Bolt async app."""

    if SLACK_BOT_TOKEN and not SLACK_CLIENT_ID:
        # Single-workspace dev mode (Socket Mode)
        logger.info("creating_app", mode="single_workspace")

        # For Socket Mode with a single workspace, we need an explicit authorize
        # that returns the bot token. Without this, Bolt tries to look up installations.
        from slack_bolt.authorization import AuthorizeResult
        from slack_sdk.web.async_client import AsyncWebClient as _AsyncWebClient

        _auth_test_cache = {}

        async def _authorize(enterprise_id=None, team_id=None, **kwargs):
            if not _auth_test_cache:
                _client = _AsyncWebClient(token=SLACK_BOT_TOKEN)
                resp = await _client.auth_test()
                _auth_test_cache.update(resp.data)
            return AuthorizeResult.from_auth_test_response(
                auth_test_response=_auth_test_cache,
                bot_token=SLACK_BOT_TOKEN,
            )

        app = AsyncApp(
            signing_secret=SLACK_SIGNING_SECRET or "not-used-in-socket-mode",
            authorize=_authorize,
        )
    elif SLACK_CLIENT_ID and SLACK_CLIENT_SECRET:
        # Multi-workspace OAuth mode (production)
        logger.info("creating_app", mode="oauth")
        app = AsyncApp(
            signing_secret=SLACK_SIGNING_SECRET,
            oauth_settings=AsyncOAuthSettings(
                client_id=SLACK_CLIENT_ID,
                client_secret=SLACK_CLIENT_SECRET,
                scopes=[
                    "app_mentions:read",
                    "channels:history",
                    "channels:read",
                    "chat:write",
                    "commands",
                    "groups:read",
                    "groups:write",
                    "groups:history",
                    "im:history",
                    "im:read",
                    "im:write",
                    "users:read",
                ],
                installation_store=ConfigServiceInstallationStore(),
            ),
        )
    else:
        raise ValueError(
            "Either SLACK_BOT_TOKEN (dev mode) or SLACK_CLIENT_ID+SLACK_CLIENT_SECRET "
            "(OAuth mode) must be set"
        )

    # Register handlers from sub-modules
    from setup_handler import register_setup_handlers
    from chat_handler import register_chat_handlers

    register_setup_handlers(app)
    register_chat_handlers(app)

    # App Home tab
    @app.event("app_home_opened")
    async def handle_app_home(client, event):
        """Show configured channels and stats in App Home."""
        user_id = event["user"]

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": ":brain: Self-Learning Agent"},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "I learn from your team's Slack conversations, meetings, documents, "
                        "and code — then help answer questions and surface context.\n\n"
                        "*Add me to a channel to get started!*"
                    ),
                },
            },
            {"type": "divider"},
        ]

        import os
        import httpx

        learning_engine_url = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
        try:
            async with httpx.AsyncClient(timeout=5.0) as http_client:
                stats_resp = await http_client.get(
                    f"{learning_engine_url}/api/v1/knowledge/stats",
                    params={"team_id": "00000000-0000-0000-0000-000000000002"},
                )
                stats = stats_resp.json().get("result", {})

                report_resp = await http_client.get(
                    f"{learning_engine_url}/api/v1/report/weekly",
                    params={"team_id": "00000000-0000-0000-0000-000000000002"},
                )
                report = report_resp.json().get("result", {})

            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*:bar_chart: Knowledge Base*\n"
                        f"• Knowledge nodes: *{stats.get('total_nodes', 0)}*\n"
                        f"• Avg importance: *{stats.get('avg_importance', 0):.2f}*\n"
                        f"• Last updated: {stats.get('last_updated', 'never')[:10] if stats.get('last_updated') else 'never'}"
                    ),
                },
            })

            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*:clipboard: This Week*\n"
                        f"• Questions answered: *{report.get('questions_answered', 0)}*\n"
                        f"• Knowledge created: *{report.get('knowledge_created', 0)}*\n"
                        f"• Corrections received: *{report.get('corrections_received', 0)}*"
                    ),
                },
            })
        except Exception:
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "_Loading stats..._",
                },
            })

        blocks.extend([
            {"type": "divider"},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*:gear: Commands*\n"
                        "• `/sla-teach [fact]` — Teach me something new\n"
                        "• `/sla-rescan` — Re-scan channel history\n"
                        "• `/sla-settings` — Reconfigure channel settings\n"
                        "• `@mention` me with a question to get an answer"
                    ),
                },
            },
        ])

        await client.views_publish(
            user_id=user_id,
            view={"type": "home", "blocks": blocks},
        )

    # Rescan command — re-trigger onboarding pipeline
    @app.command("/sla-rescan")
    async def handle_rescan(ack, body, client):
        """Re-trigger channel history scan."""
        await ack()
        channel_id = body.get("channel_id")
        import os
        import httpx

        team_id = "00000000-0000-0000-0000-000000000002"
        channel_config = await config_client.get_channel_by_external_id("slack", channel_id)
        internal_channel_id = None
        if channel_config:
            team_id = channel_config.get("team_id", team_id)
            internal_channel_id = channel_config.get("id")

        await client.chat_postMessage(
            channel=channel_id,
            text=":mag: Re-scanning channel history... This may take a few minutes.",
        )

        learning_engine_url = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
        try:
            async with httpx.AsyncClient(timeout=10.0) as http_client:
                await http_client.post(
                    f"{learning_engine_url}/api/v1/pipeline/run",
                    json={
                        "team_id": team_id,
                        "channel_id": internal_channel_id,
                        "pipeline_type": "onboarding",
                    },
                )
        except Exception as e:
            await client.chat_postMessage(
                channel=channel_id,
                text=f":warning: Rescan failed: {str(e)[:200]}",
            )

    # Teach command — teach the bot new knowledge directly
    @app.command("/sla-teach")
    async def handle_teach(ack, body, client):
        """Teach the bot new knowledge via slash command."""
        await ack()
        text = body.get("text", "").strip()
        channel_id = body.get("channel_id")
        user_id = body.get("user_id")

        if not text:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="Usage: `/sla-teach Our deploy process uses GitHub Actions and takes about 8 minutes`",
            )
            return

        import os
        import httpx

        team_id = "00000000-0000-0000-0000-000000000002"
        learning_engine_url = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")

        try:
            async with httpx.AsyncClient(timeout=30.0) as http_client:
                resp = await http_client.post(
                    f"{learning_engine_url}/api/v1/teach",
                    json={
                        "team_id": team_id,
                        "content": text,
                        "source_type": "manual",
                        "source": f"slack_teach_by_{user_id}",
                    },
                )
                data = resp.json()

            result = data.get("result", {})
            status = result.get("status", "unknown")
            confidence = result.get("confidence", 0)

            if status in ("accepted", "merged"):
                emoji = ":brain:"
                msg = f"Got it! I've learned this (confidence: {confidence:.0%})"
            elif status == "duplicate":
                emoji = ":white_check_mark:"
                msg = "I already know this!"
            elif status == "queued":
                emoji = ":hourglass:"
                msg = "Noted — I've queued this for buddy review since I'm not fully confident."
            else:
                emoji = ":thinking_face:"
                msg = f"Processed (status: {status})"

            await client.chat_postMessage(
                channel=channel_id,
                text=f"{emoji} {msg}",
            )

        except Exception as e:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text=f":warning: Failed to teach: {str(e)[:200]}",
            )

    # Settings slash command (R6)
    @app.command("/sla-settings")
    async def handle_settings(ack, body, client):
        """Open settings modal for reconfiguration."""
        await ack()
        channel_id = body.get("channel_id")

        # Check if channel is configured
        channel_config = await config_client.get_channel_by_external_id("slack", channel_id)

        if not channel_config:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=body["user_id"],
                text="This channel isn't configured yet. Add me to the channel first!",
            )
            return

        # TODO: Open settings modal with current values pre-filled
        await client.chat_postEphemeral(
            channel=channel_id,
            user=body["user_id"],
            text=(
                f"Current config: *{channel_config.get('use_case', 'unknown')}*\n"
                "Settings reconfiguration coming soon!"
            ),
        )

    return app


async def main():
    """Entry point — run in Socket Mode for local dev."""
    app = create_app()

    if SLACK_APP_TOKEN:
        handler = AsyncSocketModeHandler(app, SLACK_APP_TOKEN)
        logger.info("starting_socket_mode")
        await handler.start_async()
    else:
        logger.info("starting_http_mode", port=3001)
        from slack_bolt.adapter.starlette.async_handler import AsyncSlackRequestHandler
        from starlette.applications import Starlette
        from starlette.routing import Route
        import uvicorn

        handler = AsyncSlackRequestHandler(app)

        async def slack_events(request):
            return await handler.handle(request)

        starlette_app = Starlette(
            routes=[Route("/slack/events", endpoint=slack_events, methods=["POST"])]
        )
        config = uvicorn.Config(starlette_app, host="0.0.0.0", port=3001)
        server = uvicorn.Server(config)
        await server.serve()


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
