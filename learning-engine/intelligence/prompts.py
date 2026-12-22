"""
USE-CASE-PARAMETERIZED prompts for LLM analysis.

All prompts accept use_case context to generate appropriate
analysis for helpdesk/engineering/onboarding/custom use cases.

This is the core differentiator — every LLM call is shaped by
the channel's use case.
"""

from typing import Any, Dict, Optional


def _get_use_case_context(use_case: str, use_case_config: Optional[Dict[str, Any]] = None) -> str:
    """Build use-case context string for prompt injection."""
    if use_case_config:
        focus = use_case_config.get("extraction_focus", [])
        return (
            f"Use case: {use_case_config.get('label', use_case)}\n"
            f"Focus areas: {', '.join(focus)}\n"
        )

    contexts = {
        "helpdesk": (
            "Use case: Help Desk / Support\n"
            "Focus on: FAQs and their definitive answers, resolution patterns "
            "(symptom → diagnosis → fix), escalation paths (who to contact when), "
            "product knowledge (features, limitations, pricing), policies and procedures "
            "(refund policy, SLA terms, compliance requirements)."
        ),
        "engineering": (
            "Use case: Engineering\n"
            "Focus on: Architecture decisions and their RATIONALE (why we chose X over Y), "
            "debugging patterns (symptom → root cause → fix), code conventions and anti-patterns, "
            "deployment processes (step-by-step, including gotchas), tool configurations, "
            "service dependencies and data flows."
        ),
        "engineering_onboarding": (
            "Use case: Engineering Onboarding\n"
            "Focus on: Step-by-step processes a new hire needs (PR reviews, on-call, deploys), "
            "key contacts and their expertise areas, tool setup guides, "
            "team norms (meeting cadence, communication preferences, code review expectations), "
            "tribal knowledge ('we do X because of Y'), common gotchas and pitfalls."
        ),
        "chief_of_staff": (
            "Use case: Chief of Staff / Strategy\n"
            "Focus on: Strategic decisions and their context, product direction, "
            "team dynamics and responsibilities, competitive landscape, customer feedback, "
            "action items and their owners, blockers and dependencies, "
            "recurring themes and unresolved debates."
        ),
    }
    return contexts.get(use_case, f"Use case: {use_case}")


def _build_structured_extraction_schema(
    use_case_config: Optional[Dict[str, Any]] = None,
    use_case: str = "helpdesk",
) -> str:
    """Build the structured extraction JSON schema fragment from use case config."""
    extractions = []
    if use_case_config:
        extractions = use_case_config.get("structured_extractions", [])

    if not extractions:
        # Fall back to built-in definitions per use case
        builtin = {
            "chief_of_staff": [
                {"field": "action_items", "description": "Commitments: who will do what by when",
                 "schema": {"task": "str", "assignee": "str|null", "deadline": "str|null", "status": "open"}},
                {"field": "decisions", "description": "Strategic decisions with rationale",
                 "schema": {"decision": "str", "rationale": "str", "participants": ["str"]}},
                {"field": "blockers", "description": "Things blocking progress",
                 "schema": {"blocker": "str", "owner": "str|null", "depends_on": "str|null"}},
            ],
            "engineering": [
                {"field": "tech_decisions", "description": "Architecture decisions with rationale",
                 "schema": {"decision": "str", "rationale": "str", "alternatives_considered": ["str"]}},
                {"field": "action_items", "description": "Engineering tasks someone agreed to do",
                 "schema": {"task": "str", "assignee": "str|null", "deadline": "str|null", "status": "open"}},
            ],
            "helpdesk": [
                {"field": "resolution_steps", "description": "Step-by-step resolution for issues",
                 "schema": {"problem": "str", "steps": ["str"], "outcome": "str"}},
            ],
            "engineering_onboarding": [
                {"field": "contacts", "description": "Key people and their expertise",
                 "schema": {"name": "str", "role": "str", "expertise": "str"}},
            ],
        }
        extractions = builtin.get(use_case, [])

    if not extractions:
        return ""

    lines = ['\n  "structured": {']
    for ext in extractions:
        field = ext["field"]
        desc = ext["description"]
        schema = ext["schema"]
        lines.append(f'    "{field}": [  // {desc}')
        lines.append(f"      {schema}")
        lines.append("    ],")
    lines.append("  },")
    return "\n".join(lines)


def content_analysis_prompt(
    content: str,
    use_case: str = "helpdesk",
    use_case_config: Optional[Dict[str, Any]] = None,
) -> tuple[str, str]:
    """
    Combined content analysis prompt — extracts knowledge type,
    entities, relationships, importance, keywords, and use-case-specific
    structured data in one call.

    Returns (system_prompt, user_prompt).
    """
    context = _get_use_case_context(use_case, use_case_config)
    structured_schema = _build_structured_extraction_schema(use_case_config, use_case)

    structured_instruction = ""
    if structured_schema:
        structured_instruction = f"""

STRUCTURED EXTRACTIONS: Also extract domain-specific structured data when present.
Only include items that are explicitly stated — do not invent or assume.
If none are found, return empty arrays.{structured_schema}"""

    system = f"""You are an expert knowledge extraction specialist. Your job is to identify and structure REUSABLE knowledge from team conversations and documents.

{context}

CRITICAL: Not all text contains extractable knowledge. Apply these quality filters:
- HIGH VALUE: Decisions with rationale, how-to procedures, definitive answers to questions, policy statements, expert explanations, architecture decisions
- MEDIUM VALUE: Factual statements, contact information, tool recommendations, status updates with context
- LOW VALUE / SKIP: Casual chat, greetings, reactions, vague opinions without supporting detail, duplicates of common knowledge

For the summary: Write a SELF-CONTAINED knowledge statement that would be useful to someone encountering this topic for the first time. Don't write "The team discussed..." — write the KNOWLEDGE itself as a clear statement.

BAD summary: "The team discussed the refund policy in this conversation."
GOOD summary: "Refund policy: 30-day return window. Customer must provide order number. Contact support@acme.com. Processing takes 5-7 business days after item receipt."

Return valid JSON:
{{
  "knowledge_type": "procedural|factual|relational|temporal|social|policy",
  "summary": "Self-contained knowledge statement (2-4 sentences). Write the KNOWLEDGE, not a description of the conversation.",
  "entities": [
    {{"name": "exact name", "type": "topic|process|person|team|tool|system|document|concept|faq", "description": "one-line description"}}
  ],
  "relationships": [
    {{"source": "entity1", "target": "entity2", "type": "related_to|depends_on|owns|expert_in|documents|uses|resolves|escalates_to"}}
  ],
  "importance": {{
    "relevance": 0.0-1.0,
    "authority": 0.0-1.0,
    "uniqueness": 0.0-1.0,
    "actionability": 0.0-1.0,
    "timeliness": 0.0-1.0,
    "overall": 0.0-1.0
  }},
  "keywords": ["keyword1", "keyword2"],
  "topics": ["topic1", "topic2"],
  "confidence": 0.0-1.0{structured_instruction}
}}

confidence guide:
- 0.9+: Clear, authoritative knowledge statement with specific details
- 0.7-0.9: Solid knowledge, some context might be missing
- 0.5-0.7: Potentially useful but ambiguous or incomplete
- 0.3-0.5: Marginal — might be noise, opinion, or too vague
- <0.3: Not extractable knowledge (casual chat, greetings, etc.)"""

    user = f"Extract reusable knowledge from this content:\n\n{content}"
    return system, user


def conflict_resolution_prompt(
    new_content: str,
    existing_content: str,
    use_case: str = "helpdesk",
) -> tuple[str, str]:
    """
    Conflict resolution prompt — compares new knowledge against existing.

    Returns (system_prompt, user_prompt).
    """
    context = _get_use_case_context(use_case)

    system = f"""You are a knowledge conflict resolution specialist. You maintain a team's knowledge base and must decide how to handle new information relative to existing knowledge.

{context}

Compare the NEW knowledge against the EXISTING knowledge carefully.

Return valid JSON:
{{
  "relationship": "duplicate|supersedes|contradicts|complements|unrelated",
  "recommendation": "skip|replace|merge|add_as_new|flag_review",
  "explanation": "One sentence explaining your reasoning",
  "confidence": 0.0-1.0,
  "merged_content": "If recommendation is 'merge', provide the COMPLETE merged knowledge statement here. This should be a self-contained statement combining the best of both."
}}

Decision matrix:
- duplicate (same information, possibly different wording) → skip
- supersedes (new info is a more recent/complete version of old) → replace
- contradicts (new info directly conflicts with old) → flag_review (humans decide)
- complements (new info adds to old without conflicting) → merge (combine into one comprehensive statement)
- unrelated (different topics entirely) → add_as_new

IMPORTANT for merge: The merged_content must be a COMPLETE, SELF-CONTAINED knowledge statement. Don't just append — synthesize into a coherent whole that's better than either source alone."""

    user = (
        f"EXISTING KNOWLEDGE:\n{existing_content}\n\n"
        f"NEW KNOWLEDGE:\n{new_content}\n\n"
        "Analyze the relationship and recommend an action."
    )
    return system, user


def correction_detection_prompt(
    original_message: str,
    follow_up: str,
    thread_context: str = "",
) -> tuple[str, str]:
    """Detect if a follow-up message is correcting the bot's response."""
    system = """You detect corrections in conversation threads.

A correction is when a human tells the bot its answer was wrong,
incomplete, or outdated, and provides the correct information.

Return valid JSON:
{
  "is_correction": true/false,
  "confidence": 0.0-1.0,
  "correction_text": "The correct information extracted from the follow-up",
  "correction_type": "factual_error|outdated|incomplete|wrong_process|misattribution"
}"""

    user = (
        f"BOT'S ORIGINAL RESPONSE:\n{original_message}\n\n"
        f"HUMAN'S FOLLOW-UP:\n{follow_up}"
    )
    if thread_context:
        user += f"\n\nTHREAD CONTEXT:\n{thread_context}"

    return system, user


def extraction_prompt(
    content: str,
    use_case: str = "helpdesk",
    use_case_config: Optional[Dict[str, Any]] = None,
) -> tuple[str, str]:
    """
    Knowledge extraction prompt for the learning pipeline.

    Uses the use case's extraction_prompt if available.
    """
    if use_case_config and "extraction_prompt" in use_case_config:
        system = (
            "You are a knowledge extraction specialist. "
            "Extract structured knowledge items from conversations."
        )
        user = (
            f"{use_case_config['extraction_prompt']}\n\n"
            "Return valid JSON array of knowledge items:\n"
            '[{"content": "...", "knowledge_type": "...", "confidence": 0.0-1.0, '
            '"keywords": ["..."], "entities": ["..."]}]\n\n'
            f"Conversation:\n{content}"
        )
        return system, user

    return content_analysis_prompt(content, use_case, use_case_config)


def question_detection_prompt(
    message: str,
    use_case: str = "helpdesk",
    use_case_config: Optional[Dict[str, Any]] = None,
) -> tuple[str, str]:
    """Detect if a message is a question the bot should answer."""
    if use_case_config and "question_detection_prompt" in use_case_config:
        detection_guidance = use_case_config["question_detection_prompt"]
    else:
        detection_guidance = (
            "Determine if this message is a question that a knowledge bot should answer."
        )

    system = f"""You classify messages.

{detection_guidance}

Return valid JSON:
{{"is_question": true/false, "confidence": 0.0-1.0, "topic": "brief topic"}}"""

    user = f"Message:\n{message}"
    return system, user


def staleness_check_prompt(
    content: str,
    knowledge_type: str,
    days_since_update: int,
    use_case: str = "helpdesk",
) -> tuple[str, str]:
    """Check if knowledge content is likely stale."""
    system = """You assess whether knowledge content may be outdated.

Consider:
- Does the content reference specific dates, versions, or time-sensitive information?
- Is the topic area one that changes frequently?
- Are there signals that the information may no longer be accurate?

Return valid JSON:
{"is_likely_stale": true/false, "confidence": 0.0-1.0, "reason": "..."}"""

    user = (
        f"Knowledge type: {knowledge_type}\n"
        f"Days since last update: {days_since_update}\n\n"
        f"Content:\n{content}"
    )
    return system, user
