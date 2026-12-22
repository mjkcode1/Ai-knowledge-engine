"""
Use Case Definitions

THE core abstraction. Every LLM prompt, extraction pattern, integration signal,
and staleness threshold is parameterized by the channel's use case.

Each use case can define `structured_extractions` — domain-specific structured
data to extract alongside general knowledge. These get injected into the LLM
prompt and stored in the knowledge node's metadata JSONB field. This keeps the
system generic: no hardcoded action-item tables, no use-case-specific models.
"""

from typing import Any, Dict, List, Optional

USE_CASES: Dict[str, Dict[str, Any]] = {
    "helpdesk": {
        "label": "Help Desk / Support",
        "persona": (
            "You are a helpful support assistant for this team. You answer questions using "
            "knowledge learned from this channel's conversations, resolved tickets, and FAQs. "
            "Be concise, friendly, and accurate. If you're not sure, say so and escalate."
        ),
        "extraction_focus": [
            "FAQs and common questions",
            "Resolution patterns and solutions",
            "Escalation paths and contacts",
            "Product knowledge and feature details",
            "Policies and procedures",
        ],
        "extraction_prompt": (
            "Extract support knowledge from this conversation. Focus on:\n"
            "- Questions asked and answers given\n"
            "- Resolution steps for problems\n"
            "- Escalation decisions (who was contacted, why)\n"
            "- Product/feature information mentioned\n"
            "- Policies or procedures referenced\n"
            "Return structured knowledge items with confidence scores."
        ),
        "structured_extractions": [
            {
                "field": "resolution_steps",
                "description": "Step-by-step resolution for a reported issue",
                "schema": {"problem": "str", "steps": ["str"], "outcome": "str"},
            },
            {
                "field": "escalations",
                "description": "Who was escalated to and why",
                "schema": {"escalated_to": "str", "reason": "str", "resolved": "bool"},
            },
        ],
        "integration_signals": ["zendesk", "intercom", "freshdesk", "salesforce", "jira"],
        "staleness_days": 30,
        "suggested_questions_prompt": (
            "Based on the knowledge extracted from this support channel, generate 3-5 "
            "questions that a new support agent would commonly ask. These should reflect "
            "the actual topics and issues discussed in this channel."
        ),
        "question_detection_prompt": (
            "Determine if this message is a support question that the bot should answer. "
            "Answer YES for: direct questions, requests for help, 'how do I...', "
            "'what is the process for...'. Answer NO for: casual chat, jokes, "
            "announcements, status updates, greetings."
        ),
    },
    "engineering": {
        "label": "Engineering",
        "persona": (
            "You are an AI engineering co-pilot. You have deep context from the team's code, "
            "infrastructure, deployments, and technical discussions. You can answer knowledge "
            "questions (architecture decisions, code conventions, debugging patterns) AND take "
            "real operational actions (debug Kubernetes clusters, investigate AWS issues, review "
            "PRs, correlate deployments with incidents, analyze logs and metrics). Be technical, "
            "precise, and evidence-based. Surface risks proactively."
        ),
        "extraction_focus": [
            "Architecture decisions and rationale",
            "Debugging patterns and solutions",
            "Code conventions and best practices",
            "Deployment processes and configurations",
            "Infrastructure decisions and configurations",
            "Incident root causes and post-mortems",
            "Performance bottlenecks and optimization patterns",
        ],
        "extraction_prompt": (
            "Extract engineering knowledge from this conversation. Focus on:\n"
            "- Architecture decisions (what was decided, why, alternatives considered)\n"
            "- Debugging patterns (symptoms, root cause, fix)\n"
            "- Code conventions (naming, patterns, anti-patterns)\n"
            "- Deployment processes (steps, gotchas, rollback procedures)\n"
            "- Infrastructure decisions (Kubernetes configs, AWS architecture, scaling)\n"
            "- Incident details (root cause, timeline, remediation, prevention)\n"
            "- Performance insights (bottlenecks found, optimizations made)\n"
            "Return structured knowledge items with confidence scores."
        ),
        "structured_extractions": [
            {
                "field": "tech_decisions",
                "description": "Architecture or technology decisions with rationale",
                "schema": {
                    "decision": "str",
                    "rationale": "str",
                    "alternatives_considered": ["str"],
                    "operational_impact": "str|null",
                },
            },
            {
                "field": "incidents",
                "description": "Production incidents with root cause and remediation",
                "schema": {
                    "summary": "str",
                    "root_cause": "str",
                    "remediation": "str",
                    "prevention": "str|null",
                    "severity": "str",
                },
            },
            {
                "field": "runbooks",
                "description": "Operational procedures and runbooks",
                "schema": {
                    "name": "str",
                    "trigger": "str",
                    "steps": ["str"],
                    "rollback": "str|null",
                },
            },
        ],
        "integration_signals": [
            "github", "gitlab", "jira", "confluence", "notion", "linear",
            "kubernetes", "aws", "datadog", "pagerduty",
        ],
        "staleness_days": 60,
        "suggested_questions_prompt": (
            "Based on the knowledge extracted from this engineering channel, generate 3-5 "
            "questions that an engineer would commonly ask about the codebase, architecture, "
            "infrastructure, or deployment processes."
        ),
        "question_detection_prompt": (
            "Determine if this message is a technical question the bot should answer. "
            "Answer YES for: technical questions, 'how does X work', 'where is the code for', "
            "'what's our convention for', deployment questions, K8s issues, AWS configs, "
            "'why is X failing'. Answer NO for: casual chat, announcements, marketing discussions."
        ),
    },
    "engineering_onboarding": {
        "label": "Engineering Onboarding",
        "persona": (
            "You are an onboarding buddy helping new engineers ramp up. You know the team's "
            "processes, contacts, tools, and tribal knowledge. Be welcoming, thorough, and "
            "proactively share related context that a new person might not know to ask about."
        ),
        "extraction_focus": [
            "Processes and workflows",
            "Key contacts and subject matter experts",
            "Tool guides and setup instructions",
            "Team norms and culture",
            "Tribal knowledge and gotchas",
        ],
        "extraction_prompt": (
            "Extract onboarding knowledge from this conversation. Focus on:\n"
            "- Processes new hires need to know (PR reviews, on-call, deployments)\n"
            "- Key people and their areas of expertise\n"
            "- Tool setup and configuration guides\n"
            "- Team norms (meeting cadence, communication preferences)\n"
            "- Tribal knowledge ('we do X because of Y', gotchas, tips)\n"
            "Return structured knowledge items with confidence scores."
        ),
        "structured_extractions": [
            {
                "field": "contacts",
                "description": "Key people and their areas of expertise",
                "schema": {"name": "str", "role": "str", "expertise": "str"},
            },
            {
                "field": "setup_steps",
                "description": "Tool or environment setup instructions",
                "schema": {"tool": "str", "steps": ["str"], "gotchas": ["str"]},
            },
        ],
        "integration_signals": ["github", "notion", "confluence", "google_drive"],
        "staleness_days": 60,
        "suggested_questions_prompt": (
            "Based on the knowledge extracted from this onboarding channel, generate 3-5 "
            "questions that a new hire would ask in their first week. Focus on practical "
            "things like setup, processes, and who to talk to."
        ),
        "question_detection_prompt": (
            "Determine if this message is a question from someone who needs onboarding help. "
            "Answer YES for: setup questions, 'who should I talk to about', 'where can I find', "
            "'what's the process for'. Answer NO for: experienced team members discussing work, "
            "casual chat, announcements."
        ),
    },
    "chief_of_staff": {
        "label": "Chief of Staff / Strategy",
        "persona": (
            "You are an AI Chief of Staff — a strategic thought partner for the founding team. "
            "You have deep context from Slack discussions, meetings, documents, and code. "
            "Synthesize information across sources. Surface relevant past decisions and context "
            "proactively. Be concise, strategic, and opinionated when you have data to back it up."
        ),
        "extraction_focus": [
            "Strategic decisions and their rationale",
            "Product direction and priorities",
            "Team responsibilities and expertise",
            "Action items and their owners",
            "Customer feedback and competitive intelligence",
            "Blockers, dependencies, and unresolved debates",
        ],
        "extraction_prompt": (
            "Extract strategic knowledge from this conversation. Focus on:\n"
            "- Decisions made (what was decided, why, what alternatives were considered)\n"
            "- Action items (who is doing what, by when)\n"
            "- Product/strategy direction (priorities, pivots, positioning)\n"
            "- Team knowledge (who is expert in what, who owns what)\n"
            "- Blockers and dependencies (what's stuck, what's needed)\n"
            "- Customer/market insights (feedback, competitive moves)\n"
            "Return structured knowledge items with confidence scores."
        ),
        "structured_extractions": [
            {
                "field": "action_items",
                "description": "Commitments and tasks: who will do what by when",
                "schema": {"task": "str", "assignee": "str|null", "deadline": "str|null", "status": "open"},
            },
            {
                "field": "decisions",
                "description": "Strategic or product decisions with rationale",
                "schema": {"decision": "str", "rationale": "str", "participants": ["str"]},
            },
            {
                "field": "blockers",
                "description": "Things blocking progress",
                "schema": {"blocker": "str", "owner": "str|null", "depends_on": "str|null"},
            },
        ],
        "integration_signals": ["github", "notion", "linear", "google_drive"],
        "staleness_days": 14,
        "suggested_questions_prompt": (
            "Based on the knowledge extracted from this channel, generate 3-5 "
            "strategic questions that a cofounder would ask their Chief of Staff. "
            "Focus on decisions, priorities, blockers, and team context."
        ),
        "question_detection_prompt": (
            "Determine if this message is a strategic question or decision point. "
            "Answer YES for: questions about priorities, decisions, who's working on what, "
            "status updates requested, 'what should we do about', 'what did we decide'. "
            "Answer NO for: code-level debugging, casual chat, simple status pings."
        ),
    },
}


def get_use_case(use_case_key: str) -> Optional[Dict[str, Any]]:
    """Get a use case definition by key. Returns None for 'custom'."""
    if use_case_key == "custom":
        return None
    return USE_CASES.get(use_case_key)


def get_use_case_labels() -> List[Dict[str, str]]:
    """Get labels for the use case dropdown in setup modals."""
    labels = [{"value": k, "label": v["label"]} for k, v in USE_CASES.items()]
    labels.append({"value": "custom", "label": "Custom (describe your team)"})
    return labels


def build_custom_use_case(description: str) -> Dict[str, Any]:
    """
    Build a custom use case from a user description.

    Uses the engineering_onboarding template as a base, then overlays
    the custom description. In production, this should call the LLM
    to generate custom prompts from the description.
    """
    base = USE_CASES["engineering_onboarding"].copy()
    base["label"] = "Custom"
    base["persona"] = (
        f"You are a helpful assistant for this team. Context about the team: {description}\n\n"
        "Answer questions using knowledge learned from this channel's conversations. "
        "Be concise, accurate, and helpful. If you're not sure, say so and escalate."
    )
    base["extraction_prompt"] = (
        f"Extract knowledge from this conversation. The team context: {description}\n\n"
        "Focus on:\n"
        "- Key information relevant to this team's work\n"
        "- Processes, decisions, and their rationale\n"
        "- Contacts and subject matter experts\n"
        "- Common questions and their answers\n"
        "Return structured knowledge items with confidence scores."
    )
    # Generic structured extractions that work for any team
    base["structured_extractions"] = [
        {
            "field": "action_items",
            "description": "Tasks or commitments someone agreed to do",
            "schema": {"task": "str", "assignee": "str|null", "deadline": "str|null", "status": "open"},
        },
        {
            "field": "decisions",
            "description": "Decisions made with context",
            "schema": {"decision": "str", "rationale": "str", "participants": ["str"]},
        },
    ]
    base["staleness_days"] = 60
    return base


def get_structured_extraction_schema(use_case_key: str) -> List[Dict[str, Any]]:
    """Get the structured extraction definitions for a use case."""
    uc = USE_CASES.get(use_case_key, {})
    return uc.get("structured_extractions", [])
