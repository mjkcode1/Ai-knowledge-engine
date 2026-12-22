"""
SSE event protocol for agent-to-client streaming.

Defines structured events for the agent's thinking, tool usage,
results, and errors. Clients consume these as Server-Sent Events.

Ported from IncidentFox sre-agent/events.py.
"""

import json
from typing import Any, Dict, Optional


def _sse(event_type: str, data: Dict[str, Any]) -> str:
    """Format as SSE event string."""
    return f"data: {json.dumps({'type': event_type, **data})}\n\n"


def thought_event(text: str) -> str:
    """Agent is thinking/reasoning."""
    return _sse("thought", {"text": text})


def tool_start_event(tool_name: str, input_data: Any = None) -> str:
    """Agent is starting to use a tool."""
    return _sse("tool_start", {
        "tool": tool_name,
        "input": str(input_data)[:500] if input_data else "",
    })


def tool_end_event(tool_name: str, output: str = "") -> str:
    """Tool execution completed."""
    return _sse("tool_end", {
        "tool": tool_name,
        "output": output[:2000],
    })


def result_event(text: str) -> str:
    """Final result from the agent."""
    return _sse("result", {"text": text})


def error_event(error: str) -> str:
    """Error during execution."""
    return _sse("error", {"error": error})


def question_event(question_data: dict) -> str:
    """Agent is asking the user a question (AskUserQuestion)."""
    return _sse("question", {"question": question_data})


def question_timeout_event() -> str:
    """Question timed out waiting for user response."""
    return _sse("question_timeout", {})
