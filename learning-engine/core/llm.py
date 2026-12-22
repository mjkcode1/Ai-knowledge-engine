"""
LLM Abstraction Layer

Single wrapper around litellm. ALL LLM calls in the system go through this.
Configurable per team. Tracks token usage for billing/analytics.
"""

import asyncio
import json
import os
from typing import Any, Dict, List, Optional

import litellm
import structlog

logger = structlog.get_logger(__name__)

DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")

litellm.telemetry = False

MAX_RETRIES = 3
RETRY_BACKOFF = [1, 3, 10]  # seconds


async def completion(
    prompt: str,
    *,
    model: Optional[str] = None,
    system: Optional[str] = None,
    temperature: float = 0.0,
    max_tokens: int = 4096,
    team_id: Optional[str] = None,
) -> str:
    """
    Generate a text completion.

    Args:
        prompt: The user prompt
        model: Model override (defaults to DEFAULT_MODEL)
        system: System prompt
        temperature: Sampling temperature
        max_tokens: Maximum tokens in response
        team_id: For usage tracking

    Returns:
        The generated text
    """
    model = model or DEFAULT_MODEL
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    for attempt in range(MAX_RETRIES):
        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            result = response.choices[0].message.content

            logger.info(
                "llm_completion",
                model=model,
                prompt_tokens=response.usage.prompt_tokens,
                completion_tokens=response.usage.completion_tokens,
                team_id=team_id,
            )
            return result

        except Exception as e:
            is_retryable = "rate_limit" in str(e).lower() or "timeout" in str(e).lower() or "502" in str(e) or "503" in str(e)
            if is_retryable and attempt < MAX_RETRIES - 1:
                wait = RETRY_BACKOFF[attempt]
                logger.warning(f"llm_retry attempt={attempt+1} wait={wait}s error={e}")
                await asyncio.sleep(wait)
                continue
            logger.error("llm_completion_error", model=model, error=str(e), team_id=team_id)
            raise


async def completion_json(
    prompt: str,
    *,
    model: Optional[str] = None,
    system: Optional[str] = None,
    temperature: float = 0.0,
    max_tokens: int = 4096,
    team_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate a completion and parse as JSON.

    The prompt should instruct the model to return valid JSON.
    """
    result = await completion(
        prompt,
        model=model,
        system=system,
        temperature=temperature,
        max_tokens=max_tokens,
        team_id=team_id,
    )

    # Try to extract JSON from the response
    text = result.strip()
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]

    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        logger.warning("llm_json_parse_error", response_preview=text[:200])
        raise ValueError(f"Failed to parse LLM response as JSON: {text[:200]}")


async def embed(
    texts: List[str],
    *,
    model: str = "text-embedding-3-small",
    team_id: Optional[str] = None,
) -> List[List[float]]:
    """
    Generate embeddings for a list of texts.

    Args:
        texts: List of strings to embed
        model: Embedding model (default: OpenAI text-embedding-3-small)
        team_id: For usage tracking

    Returns:
        List of embedding vectors
    """
    for attempt in range(MAX_RETRIES):
        try:
            response = await litellm.aembedding(model=model, input=texts)
            embeddings = [item["embedding"] for item in response.data]

            logger.info(
                "llm_embed",
                model=model,
            count=len(texts),
            total_tokens=response.usage.total_tokens,
            team_id=team_id,
        )
            return embeddings

        except Exception as e:
            is_retryable = "rate_limit" in str(e).lower() or "timeout" in str(e).lower()
            if is_retryable and attempt < MAX_RETRIES - 1:
                await asyncio.sleep(RETRY_BACKOFF[attempt])
                continue
            logger.error("llm_embed_error", model=model, error=str(e), team_id=team_id)
            raise


async def embed_single(
    text: str,
    *,
    model: str = "text-embedding-3-small",
    team_id: Optional[str] = None,
) -> List[float]:
    """Generate embedding for a single text."""
    embeddings = await embed([text], model=model, team_id=team_id)
    return embeddings[0]
