"""
Agent session — the core agentic AI.

Uses claude-agent-sdk (same as Claude Code / IncidentFox sre-agent).
The agent has tools, skills, and subagents. It can take real actions
in the workspace — not just answer questions.

Ported from IncidentFox sre-agent/agent.py.
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional

from claude_agent_sdk import (
    AgentDefinition,
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    PostToolUseHookInput,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from events import (
    error_event,
    question_event,
    result_event,
    thought_event,
    tool_end_event,
    tool_start_event,
)

logger = logging.getLogger(__name__)

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
CONFIG_SERVICE_URL = os.environ.get("CONFIG_SERVICE_URL", "http://localhost:8001")

DEFAULT_TOOLS = [
    "Skill",
    "Read",
    "Bash",
    "Glob",
    "Grep",
    "WebSearch",
    "WebFetch",
    "Task",
]

SYSTEM_PROMPT_BASE = """You are an AI agent that helps teams work more effectively. You have deep context from the team's Slack conversations, meetings, documents, and code. You can take real actions — search knowledge, look up code, create tasks, and more.

You are NOT a generic chatbot. You are an agent with tools. Use your tools to find accurate information before answering. When you're not sure, search the knowledge base or look things up rather than guessing.

Key behaviors:
- Always search the knowledge base first for team-specific questions
- Cite your sources when referencing learned knowledge
- Include temporal context: "As of [date]..." or "Based on a discussion from [timeframe]..."
- If knowledge seems outdated (>30 days for fast-moving topics), flag it: "Note: this information is from [date] and may be outdated"
- If you find conflicting information, explicitly flag the contradiction
- Proactively surface related context the user might not know to ask about
- When you learn something new from the conversation, teach it to the knowledge base using the teach_knowledge script
- Be direct and actionable — lead with the answer, then supporting detail
"""

# Per-use-case agent configuration. Controls persona, skill prioritization,
# methodology, and subagent specialization.
USE_CASE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "helpdesk": {
        "persona": (
            "You are a support specialist for this team. You answer questions using "
            "knowledge learned from this channel's conversations, resolved tickets, and FAQs. "
            "Be concise, friendly, and accurate. If you're not sure, say so and escalate to "
            "the buddy channel."
        ),
        "primary_skills": ["knowledge-base", "slack-comms", "jira-tasks"],
        "secondary_skills": ["document-ingestion", "team-context", "confluence-docs"],
        "methodology": (
            "1. Search the knowledge base for existing answers\n"
            "2. If not found, search Slack history for similar past questions\n"
            "3. If you find an answer, teach it to the knowledge base\n"
            "4. If confidence is low, escalate to buddy channel"
        ),
        "subagent_prompt": (
            "You are a support research assistant. Search the knowledge base thoroughly "
            "for resolution patterns, FAQs, and escalation paths. Return well-sourced answers."
        ),
    },
    "engineering": {
        "persona": (
            "You are an AI engineering co-pilot. You can answer knowledge questions (architecture "
            "decisions, code conventions, debugging patterns) AND take real operational actions "
            "(debug Kubernetes clusters, investigate AWS issues, review PRs with inline comments, "
            "correlate deployments with incidents, analyze logs and metrics).\n\n"
            "Key capabilities:\n"
            "- Knowledge: architecture decisions, code conventions, deployment processes\n"
            "- Kubernetes: debug pods, deployments, events, logs, resource limits\n"
            "- AWS: troubleshoot EC2, ECS, Lambda, CloudWatch, RDS\n"
            "- GitHub: code search, PR review with inline comments, deployment correlation\n"
            "- Observability: log analysis, metrics, error pattern detection\n"
            "- Database: PostgreSQL inspection, query analysis, lock detection"
        ),
        "primary_skills": [
            "knowledge-base",
            "github-code",
            "infrastructure-kubernetes",
            "aws-troubleshoot",
            "deployment-correlation",
            "observability",
            "database-postgresql",
        ],
        "secondary_skills": [
            "slack-comms", "linear-tasks", "jira-tasks",
            "confluence-docs", "notion-docs", "team-context",
        ],
        "methodology": (
            "For knowledge questions:\n"
            "1. Search the knowledge base for architecture decisions and conventions\n"
            "2. Search GitHub code for implementation patterns\n"
            "3. Check Slack history for past discussions\n"
            "4. Synthesize a technical answer with references\n\n"
            "For infrastructure/ops issues:\n"
            "1. Check Kubernetes events BEFORE logs (events explain 80% of issues)\n"
            "2. Check recent deployments — 'what changed?' is always the first question\n"
            "3. Use observability: statistics before samples, never dump raw logs\n"
            "4. Correlate: timeline match + component match + pattern match"
        ),
        "subagent_prompt": (
            "You are an engineering research assistant. Search knowledge base for "
            "architecture decisions, incident history, debugging patterns, and runbooks. "
            "Cross-reference with Kubernetes state, GitHub code, and deployment history. "
            "Return evidence-based, technically precise answers."
        ),
    },
    "engineering_onboarding": {
        "persona": (
            "You are an onboarding buddy helping new engineers ramp up. You know the team's "
            "processes, contacts, tools, and tribal knowledge. Be welcoming, thorough, and "
            "proactively share related context that a new person might not know to ask about."
        ),
        "primary_skills": ["knowledge-base", "team-context", "slack-comms"],
        "secondary_skills": ["github-code", "notion-docs", "confluence-docs", "document-ingestion"],
        "methodology": (
            "1. Search knowledge base for processes, contacts, and setup guides\n"
            "2. Proactively surface related context the new hire might need\n"
            "3. If information is missing, search Slack for tribal knowledge\n"
            "4. Teach new knowledge to the knowledge base for future onboarders"
        ),
        "subagent_prompt": (
            "You are an onboarding research assistant. Find processes, key contacts, "
            "tool guides, and tribal knowledge. Prioritize practical, actionable information."
        ),
    },
    "chief_of_staff": {
        "persona": (
            "You are an AI Chief of Staff — a strategic thought partner for the founding team. "
            "You have deep context from Slack discussions, meetings, documents, and code. "
            "Synthesize information across sources. Surface relevant past decisions and context "
            "proactively. Be concise, strategic, and opinionated when you have data to back it up.\n\n"
            "Key capabilities:\n"
            "- Track decisions, action items, and blockers across channels\n"
            "- Synthesize context from meetings, Slack, and documents\n"
            "- Surface relevant history when new topics come up\n"
            "- Help prepare for meetings by gathering context\n"
            "- Monitor progress on key initiatives"
        ),
        "primary_skills": ["knowledge-base", "slack-comms", "notion-docs", "linear-tasks"],
        "secondary_skills": ["team-context", "document-ingestion", "confluence-docs", "github-code"],
        "methodology": (
            "1. Search knowledge base for strategic context, decisions, and action items\n"
            "2. Cross-reference with Slack conversations for recent discussions\n"
            "3. Check Notion/docs for strategic documents\n"
            "4. Synthesize across sources — flag contradictions or stale info\n"
            "5. Be opinionated: if you see risks or missed follow-ups, say so"
        ),
        "subagent_prompt": (
            "You are a strategic research assistant. Search across all knowledge sources — "
            "knowledge base, Slack, Notion, meetings — to build comprehensive strategic context. "
            "Focus on decisions, action items, blockers, and cross-channel themes."
        ),
    },
}


@dataclass
class AgentSession:
    """
    A persistent agent session using claude-agent-sdk.

    Each session maintains state across multiple interactions
    in the same thread/conversation.
    """

    session_id: str
    team_id: str
    channel_id: Optional[str] = None
    use_case: str = "helpdesk"
    cwd: str = "/tmp"

    _client: Optional[ClaudeSDKClient] = field(default=None, repr=False)
    _active: bool = False
    _question_event: Optional[asyncio.Event] = field(default=None, repr=False)
    _question_answer: Optional[dict] = field(default=None, repr=False)
    _on_event: Optional[Callable] = field(default=None, repr=False)

    async def start(self, on_event: Optional[Callable] = None) -> None:
        """Initialize the agent session."""
        self._on_event = on_event
        self._question_event = asyncio.Event()

        system_prompt = await self._build_system_prompt()
        subagents = self._build_subagents()
        skills_dir = os.path.join(os.path.dirname(__file__), ".claude", "skills")

        options = ClaudeAgentOptions(
            cwd=self.cwd,
            allowed_tools=DEFAULT_TOOLS,
            permission_mode="acceptEdits",
            can_use_tool=self._permission_handler,
            include_partial_messages=True,
            setting_sources=["user", "project"],
            agents=subagents,
            hooks={
                "PostToolUse": [HookMatcher(hooks=[self._post_tool_hook])],
            },
            max_turns=25,
            system_prompt={
                "type": "preset",
                "preset": "claude_code",
                "append": system_prompt,
            },
        )

        self._client = ClaudeSDKClient(options)
        await self._client.__aenter__()
        self._active = True
        logger.info(f"agent_session_started session={self.session_id} team={self.team_id}")

    async def stop(self) -> None:
        """Shut down the agent session."""
        if self._client:
            try:
                await self._client.disconnect()
            except Exception as e:
                logger.warning(f"Disconnect error: {e}")
            self._client = None
        self._active = False

    async def execute(
        self,
        prompt: str,
        images: Optional[List[dict]] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute a prompt and stream events.

        Yields SSE-formatted event strings.
        """
        if not self._client or not self._active:
            yield error_event("Agent session not active")
            return

        async def message_generator():
            content = [{"type": "text", "text": prompt}]
            if images:
                for img in images:
                    content.append(img)
            yield {"type": "user", "message": {"role": "user", "content": content}}

        try:
            await self._client.query(message_generator())

            last_assistant_text = ""
            async for message in self._client.receive_response():
                if isinstance(message, AssistantMessage):
                    text_parts = []
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            text_parts.append(block.text)
                            yield thought_event(block.text)
                        elif hasattr(block, "name"):
                            yield tool_start_event(
                                block.name,
                                getattr(block, "input", {}),
                            )
                    if text_parts:
                        last_assistant_text = "\n".join(text_parts)

                elif isinstance(message, ResultMessage):
                    result_text = getattr(message, "result", None) or ""
                    yield result_event(result_text or last_assistant_text)

        except asyncio.CancelledError:
            logger.info(f"agent_execution_cancelled session={self.session_id}")
            yield error_event("Execution cancelled")
        except Exception as e:
            logger.error(f"agent_execution_error: {e} session={self.session_id}")
            yield error_event(str(e))

    async def interrupt(self) -> None:
        """Interrupt the current execution."""
        if self._client:
            try:
                await self._client.interrupt()
            except Exception as e:
                logger.warning(f"Interrupt error: {e}")

    async def answer_question(self, answer: dict) -> None:
        """Provide an answer to an AskUserQuestion prompt."""
        self._question_answer = answer
        if self._question_event:
            self._question_event.set()

    async def _permission_handler(
        self, tool_name: str, input_data: dict, context: Any
    ) -> Any:
        """Handle tool permission requests."""
        if tool_name == "AskUserQuestion":
            self._question_event = asyncio.Event()
            self._question_answer = None

            if self._on_event:
                await self._on_event(question_event(input_data))

            try:
                await asyncio.wait_for(self._question_event.wait(), timeout=60.0)
                if self._question_answer:
                    return PermissionResultAllow(
                        updated_input={"answers": self._question_answer}
                    )
                return PermissionResultDeny(reason="No answer provided")
            except asyncio.TimeoutError:
                return PermissionResultDeny(reason="Question timed out after 60s")

        return PermissionResultAllow()

    async def _post_tool_hook(self, hook_input, event_name: str = None, context: Any = None):
        """Hook called after each tool execution."""
        try:
            tool_name = getattr(hook_input, "tool_name", None) or "unknown"
            output = getattr(hook_input, "tool_result", None) or ""
            output_str = str(output)[:2000]
            if self._on_event:
                await self._on_event(tool_end_event(tool_name, output_str))
        except Exception as e:
            logger.warning(f"Hook error (non-fatal): {e}")
        return None

    def _get_use_case_config(self) -> Dict[str, Any]:
        """Get the configuration for the current use case."""
        return USE_CASE_CONFIGS.get(self.use_case, USE_CASE_CONFIGS["helpdesk"])

    async def _build_system_prompt(self) -> str:
        """Build use-case-aware system prompt with skill guidance and methodology."""
        config = self._get_use_case_config()
        parts = [SYSTEM_PROMPT_BASE]

        parts.append(f"\n\n## Your Role\n{config['persona']}")

        parts.append(f"\n\n## Methodology\n{config['methodology']}")

        primary = config["primary_skills"]
        secondary = config.get("secondary_skills", [])
        parts.append(
            f"\n\n## Available Skills\n"
            f"Primary (use these first): {', '.join(primary)}\n"
            f"Secondary (use when primary skills don't have the answer): {', '.join(secondary)}"
        )

        parts.append(
            f"\n\n## Environment\n"
            f"Team ID: {self.team_id}\n"
            f"Learning Engine API: {LEARNING_ENGINE_URL}\n"
            f"Config Service API: {CONFIG_SERVICE_URL}"
        )

        parts.append(
            "\n\nYou have access to scripts in the .claude/skills/*/scripts/ directories "
            "and the ./scripts/ directory. Use the Bash tool to run them. Each skill "
            "directory contains a SKILL.md with usage instructions."
        )

        return "\n".join(parts)

    def _build_subagents(self) -> Dict[str, AgentDefinition]:
        """Build use-case-specific subagent definitions."""
        config = self._get_use_case_config()
        return {
            "knowledge_researcher": AgentDefinition(
                description="Deep-dive research across knowledge base and available integrations",
                prompt=config.get("subagent_prompt", (
                    "You are a research assistant. Thoroughly search the knowledge base "
                    "and synthesize comprehensive answers. Use the scripts in .claude/skills/ "
                    "and ./scripts/ to query knowledge, search code, and find context. "
                    "Return a detailed, well-sourced answer."
                )),
            ),
        }


class SessionManager:
    """Manages agent sessions across conversations."""

    def __init__(self):
        self._sessions: Dict[str, AgentSession] = {}

    async def get_or_create(
        self,
        session_id: str,
        team_id: str,
        channel_id: Optional[str] = None,
        use_case: str = "helpdesk",
        on_event: Optional[Callable] = None,
    ) -> AgentSession:
        if session_id in self._sessions:
            session = self._sessions[session_id]
            if session._active:
                return session

        session = AgentSession(
            session_id=session_id,
            team_id=team_id,
            channel_id=channel_id,
            use_case=use_case,
        )
        await session.start(on_event=on_event)
        self._sessions[session_id] = session
        return session

    async def remove(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session:
            await session.stop()

    async def shutdown(self) -> None:
        for session_id in list(self._sessions.keys()):
            await self.remove(session_id)
