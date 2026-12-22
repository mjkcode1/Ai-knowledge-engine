"""
SSE stream consumer from agent-service.

Consumes Server-Sent Events from the agent-service chat endpoint
and updates Slack messages in real-time as the response streams in.

Ported from IncidentFox stream_handler.py.
"""

import json
import logging
import time

import httpx

logger = logging.getLogger(__name__)

AGENT_SERVICE_URL = "http://localhost:8003"


class StreamHandler:
    """
    Consumes SSE stream from agent-service and updates Slack messages.

    Usage:
        handler = StreamHandler(client=slack_client, channel="C123", thread_ts="123.456")
        result = await handler.stream_chat(team_id, message, use_case)
    """

    def __init__(
        self,
        *,
        client,
        channel: str,
        thread_ts: str = None,
        agent_service_url: str = AGENT_SERVICE_URL,
    ):
        self.client = client
        self.channel = channel
        self.thread_ts = thread_ts
        self.agent_service_url = agent_service_url
        self._message_ts = None
        self._full_text = ""
        self._last_update = 0
        self._update_interval = 0.5  # seconds between Slack message updates

    async def stream_chat(
        self,
        team_id: str,
        message: str,
        use_case: str = "helpdesk",
        conversation_history: list = None,
    ) -> dict:
        """
        Stream a chat response from agent-service, updating Slack in real-time.

        Returns the final result dict with answer, confidence, sources.
        """
        thinking_msg = await self.client.chat_postMessage(
            channel=self.channel,
            thread_ts=self.thread_ts,
            text=":hourglass_flowing_sand: Thinking...",
        )
        self._message_ts = thinking_msg["ts"]

        result = {
            "answer": "",
            "confidence": 0.0,
            "sources": [],
        }

        try:
            async with httpx.AsyncClient(timeout=120.0) as http_client:
                async with http_client.stream(
                    "POST",
                    f"{self.agent_service_url}/api/v1/chat",
                    json={
                        "team_id": team_id,
                        "message": message,
                        "use_case": use_case,
                        "conversation_history": conversation_history or [],
                        "stream": True,
                    },
                ) as response:
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue

                        if line.startswith("event:"):
                            event_type = line[6:].strip()
                            continue

                        if line.startswith("data:"):
                            data_str = line[5:].strip()
                            try:
                                data = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            if "content" in data:
                                self._full_text += data["content"]
                                await self._maybe_update_message()

                            if "confidence" in data:
                                result["confidence"] = data["confidence"]
                                result["sources"] = data.get("sources", [])

            result["answer"] = self._full_text

            await self._final_update(result)

        except Exception as e:
            logger.error(f"Stream error: {e}")
            await self.client.chat_update(
                channel=self.channel,
                ts=self._message_ts,
                text=f"Sorry, I encountered an error: {str(e)[:200]}",
            )
            result["answer"] = f"Error: {e}"

        return result

    async def _maybe_update_message(self):
        """Throttled Slack message updates during streaming."""
        now = time.time()
        if now - self._last_update < self._update_interval:
            return

        self._last_update = now
        try:
            display_text = self._full_text
            if len(display_text) > 3000:
                display_text = display_text[:3000] + "..."

            await self.client.chat_update(
                channel=self.channel,
                ts=self._message_ts,
                text=display_text + " :writing_hand:",
            )
        except Exception as e:
            logger.warning(f"Message update failed: {e}")

    async def _final_update(self, result: dict):
        """Final message update with sources and confidence."""
        from message_builder import build_answer_blocks

        blocks = build_answer_blocks(
            answer=result["answer"],
            confidence=result["confidence"],
            sources=result.get("sources", []),
        )

        try:
            await self.client.chat_update(
                channel=self.channel,
                ts=self._message_ts,
                text=result["answer"],
                blocks=blocks,
            )
        except Exception as e:
            logger.warning(f"Final update failed, using plain text: {e}")
            await self.client.chat_update(
                channel=self.channel,
                ts=self._message_ts,
                text=result["answer"],
            )
