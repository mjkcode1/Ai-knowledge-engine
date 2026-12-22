"""
LLM summarization for RAPTOR tree building.

Uses the learning-engine's litellm wrapper (core/llm.py) instead of
direct OpenAI calls. Supports layer-aware summarization with different
styles at different tree depths.
"""

import logging
from typing import Optional

from core import llm

logger = logging.getLogger(__name__)


async def summarize(
    context: str,
    *,
    max_tokens: int = 500,
    layer: int = 0,
    team_id: Optional[str] = None,
) -> str:
    """
    Generate a summary for RAPTOR tree node construction.

    Higher layers get more abstract/concise summaries.
    """
    target_words = max(40, int(max_tokens * 0.7))

    if layer >= 3:
        system = (
            "You create high-level outlines for browsing. "
            "Be abstractive: do not quote sentences verbatim. "
            "No code blocks or YAML."
        )
        user = (
            f"Summarize the text as 6-10 bullet points.\n"
            f"- Each bullet: 3-7 words.\n"
            f"- Focus on main concepts.\n"
            f"- No code blocks, YAML, or copied sentences.\n\n"
            f"Text:\n{context}"
        )
    elif layer >= 1:
        system = (
            "You write concise summaries for browsing. "
            "Be abstractive: do not quote sentences verbatim. "
            "No code blocks or YAML."
        )
        user = (
            f"Write a concise summary focusing on the main ideas.\n"
            f"- Length: <= {target_words} words.\n"
            f"- Prefer abstraction over examples.\n"
            f"- Do NOT copy sentences verbatim.\n"
            f"- No code blocks or YAML.\n\n"
            f"Text:\n{context}"
        )
    else:
        system = (
            "You are a helpful assistant. "
            "Be mostly abstractive: avoid copying full sentences verbatim. "
            "Do NOT include code blocks or YAML; describe them instead."
        )
        user = (
            f"Write a detailed summary of the following.\n"
            f"- Length: <= {target_words} words.\n"
            f"- Prefer paraphrase over quoting.\n"
            f"- No code blocks or YAML.\n\n"
            f"Text:\n{context}"
        )

    result = await llm.completion(
        user,
        system=system,
        max_tokens=max_tokens,
        temperature=0.1,
        team_id=team_id,
    )

    result = (result or "").strip()
    if not result:
        import tiktoken

        tokenizer = tiktoken.get_encoding("cl100k_base")
        toks = tokenizer.encode(context or "")[:max(1, max_tokens)]
        return tokenizer.decode(toks).strip() or " "

    return result
