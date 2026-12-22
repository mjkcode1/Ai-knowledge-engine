"""
Setup Handler — Use Case + Buddy Selection Modals

Triggered when bot joins a channel (member_joined_channel).
Two-step modal flow:
1. Use case selection (helpdesk/engineering/onboarding/custom)
2. Buddy selection (3-5 recommended, multi-select from channel members)

On completion:
- Save channel config to config-service
- Create private buddy channel with selected buddies
- Post progress message and trigger onboarding pipeline
"""

import httpx
import structlog
from slack_bolt import App

from config_client import ConfigClient

logger = structlog.get_logger(__name__)
config_client = ConfigClient()

# Use case options for the dropdown
USE_CASE_OPTIONS = [
    {"text": {"type": "plain_text", "text": "Chief of Staff / Strategy"}, "value": "chief_of_staff"},
    {"text": {"type": "plain_text", "text": "Engineering"}, "value": "engineering"},
    {"text": {"type": "plain_text", "text": "Help Desk / Support"}, "value": "helpdesk"},
    {
        "text": {"type": "plain_text", "text": "Engineering Onboarding"},
        "value": "engineering_onboarding",
    },
    {"text": {"type": "plain_text", "text": "Custom (describe your team)"}, "value": "custom"},
]


def register_setup_handlers(app: App):
    """Register all setup-related event handlers and modal handlers."""

    @app.event("member_joined_channel")
    async def handle_bot_joined(event, client, context):
        """When bot joins a channel, prompt setup if not already configured."""
        user_id = event.get("user")
        channel_id = event.get("channel")

        # Check if this is the bot itself joining
        bot_user_id = context.get("bot_user_id")
        if user_id != bot_user_id:
            return

        # Check if channel is already configured
        existing = await config_client.get_channel_by_external_id("slack", channel_id)
        if existing:
            logger.info("channel_already_configured", channel_id=channel_id)
            return

        # Post ephemeral setup prompt to the user who invited the bot
        inviter = event.get("inviter", user_id)
        await client.chat_postEphemeral(
            channel=channel_id,
            user=inviter,
            text="Let's set me up! Click the button to configure this channel.",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            "Hi! I'm ready to start learning from this channel. "
                            "Let's get set up — it only takes a minute."
                        ),
                    },
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Configure Channel"},
                            "action_id": "setup_channel_start",
                            "style": "primary",
                            "value": channel_id,
                        }
                    ],
                },
            ],
        )

    @app.action("setup_channel_start")
    async def handle_setup_start(ack, body, client):
        """Open the use case selection modal."""
        await ack()
        channel_id = body["actions"][0]["value"]

        await client.views_open(
            trigger_id=body["trigger_id"],
            view={
                "type": "modal",
                "callback_id": "setup_use_case",
                "private_metadata": channel_id,
                "title": {"type": "plain_text", "text": "Channel Setup"},
                "submit": {"type": "plain_text", "text": "Next"},
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": "*Step 1 of 2: What does this channel do?*",
                        },
                    },
                    {
                        "type": "input",
                        "block_id": "use_case_block",
                        "element": {
                            "type": "static_select",
                            "action_id": "use_case_select",
                            "placeholder": {
                                "type": "plain_text",
                                "text": "Select a use case",
                            },
                            "options": USE_CASE_OPTIONS,
                        },
                        "label": {"type": "plain_text", "text": "Use Case"},
                    },
                    {
                        "type": "input",
                        "block_id": "custom_description_block",
                        "optional": True,
                        "element": {
                            "type": "plain_text_input",
                            "action_id": "custom_description",
                            "multiline": True,
                            "placeholder": {
                                "type": "plain_text",
                                "text": "Only needed for 'Custom' — describe what your team does in 1-2 sentences",
                            },
                        },
                        "label": {"type": "plain_text", "text": "Team Description (Custom only)"},
                    },
                ],
            },
        )

    @app.view("setup_use_case")
    async def handle_use_case_submit(ack, body, client, view):
        """Process use case selection, open buddy selection modal."""
        channel_id = view["private_metadata"]
        values = view["state"]["values"]

        use_case = values["use_case_block"]["use_case_select"]["selected_option"]["value"]
        custom_desc = (
            values["custom_description_block"]["custom_description"]["value"] or ""
        )

        if use_case == "custom" and not custom_desc.strip():
            await ack(
                response_action="errors",
                errors={
                    "custom_description_block": "Please describe your team when using Custom."
                },
            )
            return

        await ack()

        # Fetch channel members for buddy selection
        members_resp = await client.conversations_members(channel=channel_id, limit=100)
        member_ids = members_resp.get("members", [])

        # Filter out bots (basic heuristic)
        bot_info = await client.auth_test()
        bot_id = bot_info["user_id"]
        member_ids = [m for m in member_ids if m != bot_id]

        member_options = []
        for mid in member_ids[:50]:  # Limit to 50 for UI performance
            member_options.append(
                {
                    "text": {"type": "plain_text", "text": f"<@{mid}>"},
                    "value": mid,
                }
            )

        # Store use case choice in metadata for the next step
        import json

        metadata = json.dumps(
            {
                "channel_id": channel_id,
                "use_case": use_case,
                "custom_description": custom_desc,
            }
        )

        warning_text = ""
        if len(member_ids) > 10:
            warning_text = (
                "\n\n_We recommend 3-5 buddies. Large groups tend to "
                "diffuse responsibility._"
            )

        await client.views_open(
            trigger_id=body["trigger_id"],
            view={
                "type": "modal",
                "callback_id": "setup_buddies",
                "private_metadata": metadata,
                "title": {"type": "plain_text", "text": "Channel Setup"},
                "submit": {"type": "plain_text", "text": "Complete Setup"},
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                "*Step 2 of 2: Select buddies*\n\n"
                                "Buddies are people I'll ask when I'm not sure about "
                                "an answer. They'll also review what I learn."
                                f"{warning_text}"
                            ),
                        },
                    },
                    {
                        "type": "input",
                        "block_id": "buddies_block",
                        "element": {
                            "type": "multi_static_select",
                            "action_id": "buddy_select",
                            "placeholder": {
                                "type": "plain_text",
                                "text": "Select 3-5 buddies",
                            },
                            "options": member_options,
                        },
                        "label": {"type": "plain_text", "text": "Buddies"},
                    },
                ],
            },
        )

    @app.view("setup_buddies")
    async def handle_buddies_submit(ack, body, client, view):
        """Process buddy selection. Create channel config, buddy channel, trigger onboarding."""
        await ack()

        import json

        metadata = json.loads(view["private_metadata"])
        channel_id = metadata["channel_id"]
        use_case = metadata["use_case"]
        custom_desc = metadata["custom_description"]

        values = view["state"]["values"]
        buddy_ids = [
            opt["value"]
            for opt in values["buddies_block"]["buddy_select"]["selected_options"]
        ]

        user_id = body["user"]["id"]

        # Warn if too many buddies selected (>10)
        if len(buddy_ids) > 10:
            logger.warning(
                "many_buddies_selected",
                channel_id=channel_id,
                count=len(buddy_ids),
            )

        try:
            # Get team ID — use default for single-workspace mode
            team_id = "00000000-0000-0000-0000-000000000002"
            try:
                auth = await client.auth_test()
                workspace_id = auth["team_id"]
                installation = await config_client.get_installation(workspace_id)
                if installation:
                    team_id = installation["team_id"]
            except Exception:
                pass

            # 1. Create channel in config-service (or get existing)
            channel_info = await client.conversations_info(channel=channel_id)
            channel_name = channel_info["channel"]["name"]

            existing = await config_client.get_channel_by_external_id("slack", channel_id)
            if existing:
                internal_channel_id = existing["id"]
                logger.info("channel_already_exists", channel_id=channel_id)
            else:
                channel_result = await config_client.create_channel(
                    team_id,
                    {
                        "platform": "slack",
                        "external_id": channel_id,
                        "name": channel_name,
                        "use_case": use_case,
                        "use_case_description": custom_desc if custom_desc.strip() else None,
                    },
                )
                internal_channel_id = channel_result["id"]

            # 2. Create private buddy channel
            buddy_channel_name = f"sla-buddies-{channel_name}"[:80]
            buddy_channel = await client.conversations_create(
                name=buddy_channel_name,
                is_private=True,
            )
            buddy_channel_id = buddy_channel["channel"]["id"]

            # Invite buddies to the buddy channel
            if buddy_ids:
                await client.conversations_invite(
                    channel=buddy_channel_id,
                    users=",".join(buddy_ids),
                )

            # 3. Save buddy channel to config-service
            await config_client.create_buddy_channel(
                team_id,
                internal_channel_id,
                {
                    "external_id": buddy_channel_id,
                    "buddy_user_ids": buddy_ids,
                },
            )

            # 4. Record analytics
            await config_client.record_event(
                team_id,
                "onboarding_started",
                {
                    "use_case": use_case,
                    "buddy_count": len(buddy_ids),
                    "configured_by": user_id,
                },
                channel_id=internal_channel_id,
            )

            # 5. Post progress message in main channel (R1)
            await client.chat_postMessage(
                channel=channel_id,
                text=f"I'm set up! Now scanning this channel's history to learn...",
                blocks=[
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                f"*Setup complete!* Use case: *{use_case}*\n"
                                f"Buddies: {', '.join(f'<@{b}>' for b in buddy_ids)}\n\n"
                                "Now scanning this channel's history to learn..."
                            ),
                        },
                    },
                    {
                        "type": "context",
                        "elements": [
                            {
                                "type": "mrkdwn",
                                "text": "Extracting topics... :hourglass_flowing_sand:",
                            }
                        ],
                    },
                ],
            )

            # 6. Post intro in buddy channel
            await client.chat_postMessage(
                channel=buddy_channel_id,
                text=(
                    f"Hi team! I've been set up in <#{channel_id}> "
                    f"as a *{use_case}* assistant.\n\n"
                    "I'll post here when:\n"
                    "- I'm not sure about an answer and need help\n"
                    "- I've learned new things for you to review\n"
                    "- Weekly learning reports are ready"
                ),
            )

            # 7. Trigger onboarding pipeline
            import os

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
                logger.warning(f"onboarding_trigger_failed: {e}")

            logger.info(
                "setup_complete",
                channel_id=channel_id,
                use_case=use_case,
                buddy_count=len(buddy_ids),
            )

        except Exception as e:
            logger.error("setup_failed", channel_id=channel_id, error=str(e))
            # Try to notify the user
            try:
                await client.chat_postEphemeral(
                    channel=channel_id,
                    user=user_id,
                    text=f"Setup failed: {str(e)}. Please try again or contact support.",
                )
            except Exception:
                pass
