"""
Document ingestion pipeline.

Handles ingestion of documents shared in Slack:
- URLs (Google Docs, Notion pages, web pages)
- Uploaded files (PDF, text, markdown)

Fetches content, chunks it, and feeds to the learning engine.
"""

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from core import llm

logger = logging.getLogger(__name__)


async def ingest_url(
    url: str,
    *,
    team_id: str,
    channel_id: Optional[str] = None,
    use_case: str = "helpdesk",
    source_type: str = "document",
) -> Dict[str, Any]:
    """
    Fetch and ingest content from a URL.

    Supports web pages, Google Docs (published), Notion pages (public).
    """
    content = await _fetch_url_content(url)
    if not content or len(content.strip()) < 50:
        return {"status": "skipped", "reason": "No meaningful content at URL"}

    chunks = _smart_chunk(content, max_tokens=500)
    logger.info(f"URL ingested: {url} → {len(chunks)} chunks")

    from agents.teaching import TeachingInterface

    teacher = TeachingInterface(
        team_id=team_id,
        channel_id=channel_id,
        use_case=use_case,
        auto_approve_threshold=0.5,
    )

    accepted = 0
    for chunk in chunks:
        try:
            result = await teacher.teach(
                chunk,
                source_type=source_type,
                source=url,
            )
            if result.status.value in ("accepted", "merged"):
                accepted += 1
        except Exception as e:
            logger.warning(f"Chunk ingestion failed: {e}")

    return {
        "status": "ingested",
        "url": url,
        "chunks": len(chunks),
        "accepted": accepted,
    }


async def ingest_text_file(
    content: str,
    filename: str,
    *,
    team_id: str,
    channel_id: Optional[str] = None,
    use_case: str = "helpdesk",
) -> Dict[str, Any]:
    """Ingest plain text or markdown file content."""
    chunks = _smart_chunk(content, max_tokens=500)
    logger.info(f"File ingested: {filename} → {len(chunks)} chunks")

    from agents.teaching import TeachingInterface

    teacher = TeachingInterface(
        team_id=team_id,
        channel_id=channel_id,
        use_case=use_case,
        auto_approve_threshold=0.5,
    )

    accepted = 0
    for chunk in chunks:
        try:
            result = await teacher.teach(
                chunk,
                source_type="document",
                source=filename,
            )
            if result.status.value in ("accepted", "merged"):
                accepted += 1
        except Exception as e:
            logger.warning(f"Chunk ingestion failed: {e}")

    return {
        "status": "ingested",
        "filename": filename,
        "chunks": len(chunks),
        "accepted": accepted,
    }


async def _fetch_url_content(url: str) -> str:
    """Fetch readable content from a URL."""
    parsed = urlparse(url)

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            resp = await client.get(url, headers={
                "User-Agent": "SLA-Bot/1.0 (Knowledge Ingestion)",
                "Accept": "text/html,text/plain,application/json",
            })
            resp.raise_for_status()
        except Exception as e:
            logger.warning(f"Failed to fetch {url}: {e}")
            return ""

    content_type = resp.headers.get("content-type", "")
    text = resp.text

    if "text/html" in content_type:
        text = _html_to_text(text)
    elif "application/json" in content_type:
        import json
        try:
            data = json.loads(text)
            text = json.dumps(data, indent=2)
        except Exception:
            pass

    return text.strip()


def _html_to_text(html: str) -> str:
    """Extract readable text from HTML (simple regex-based)."""
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL)
    text = re.sub(r"<nav[^>]*>.*?</nav>", "", text, flags=re.DOTALL)
    text = re.sub(r"<footer[^>]*>.*?</footer>", "", text, flags=re.DOTALL)
    text = re.sub(r"<header[^>]*>.*?</header>", "", text, flags=re.DOTALL)

    text = re.sub(r"<h[1-6][^>]*>(.*?)</h[1-6]>", r"\n\n## \1\n", text, flags=re.DOTALL)
    text = re.sub(r"<p[^>]*>(.*?)</p>", r"\1\n\n", text, flags=re.DOTALL)
    text = re.sub(r"<li[^>]*>(.*?)</li>", r"- \1\n", text, flags=re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text)

    text = re.sub(r"<[^>]+>", "", text)

    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&quot;", '"', text)

    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r" {2,}", " ", text)

    return text.strip()


def _smart_chunk(text: str, max_tokens: int = 500) -> List[str]:
    """
    Chunk text intelligently by section boundaries.

    Respects headings, paragraphs, and code blocks.
    """
    import tiktoken

    tokenizer = tiktoken.get_encoding("cl100k_base")

    sections = re.split(r"\n(?=##?\s)", text)

    chunks = []
    current = []
    current_tokens = 0

    for section in sections:
        section = section.strip()
        if not section:
            continue

        section_tokens = len(tokenizer.encode(section))

        if section_tokens > max_tokens:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_tokens = 0

            paragraphs = section.split("\n\n")
            para_chunk = []
            para_tokens = 0
            for para in paragraphs:
                pt = len(tokenizer.encode(para))
                if para_tokens + pt > max_tokens and para_chunk:
                    chunks.append("\n\n".join(para_chunk))
                    para_chunk = []
                    para_tokens = 0
                para_chunk.append(para)
                para_tokens += pt
            if para_chunk:
                chunks.append("\n\n".join(para_chunk))
            continue

        if current_tokens + section_tokens > max_tokens and current:
            chunks.append("\n\n".join(current))
            current = []
            current_tokens = 0

        current.append(section)
        current_tokens += section_tokens

    if current:
        chunks.append("\n\n".join(current))

    return [c for c in chunks if len(c.strip()) > 20]
