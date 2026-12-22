"""
GitHub repository ingestion.

Standalone endpoint for manual GitHub repo ingestion via
POST /api/v1/ingest/github. Delegates to GitHubConnector
for the actual fetching, then feeds results through TeachingInterface.
"""

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


async def ingest_github_repo(
    repo_full_name: str,
    *,
    token: Optional[str] = None,
    team_id: str,
    use_case: str = "engineering",
    max_files: int = 50,
) -> Dict[str, Any]:
    """
    Index a GitHub repository using the GitHubConnector.

    Args:
        repo_full_name: "owner/repo" format
        token: GitHub personal access token (optional for public repos)
        team_id: Team ID for knowledge storage
        use_case: Use case for extraction prompts
        max_files: Maximum files to index
    """
    from connectors.github import GitHubConnector
    from agents.teaching import TeachingInterface

    connector = GitHubConnector()
    config = {"repo": repo_full_name, "max_files": max_files}
    if token:
        config["token"] = token

    await connector.validate_credentials(config)

    teacher = TeachingInterface(
        team_id=team_id,
        use_case=use_case,
        auto_approve_threshold=0.4,
    )

    indexed = 0
    accepted = 0

    async for doc in connector.fetch_all(config):
        try:
            text = f"File: {doc.title}\nSource: {doc.source_url}\n\n{doc.content}"
            result = await teacher.teach(
                text,
                source_type="github",
                source=doc.source_url,
            )
            indexed += 1
            if result.status.value in ("accepted", "merged"):
                accepted += 1
        except Exception as e:
            logger.warning(f"Failed to index {doc.title}: {e}")

    logger.info(f"GitHub ingestion complete: {indexed} indexed, {accepted} accepted")

    return {
        "status": "ingested",
        "repo": repo_full_name,
        "files_indexed": indexed,
        "accepted": accepted,
    }
