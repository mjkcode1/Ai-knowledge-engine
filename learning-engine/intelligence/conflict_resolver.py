"""
Conflict resolution for knowledge management.

When new knowledge arrives, it may duplicate, supersede, contradict,
or complement existing knowledge. This module uses LLM analysis to
determine the relationship and recommend an action.

5x5 conflict resolution matrix:
- duplicate + high confidence → skip
- supersedes + high confidence → replace
- contradicts → flag_review
- complements → merge
- unrelated → add_as_new
"""

import logging
from typing import Any, Dict, List, Optional

import numpy as np

from core import llm

from .models import (
    ConflictRecommendation,
    ConflictRelationship,
    ConflictResolutionResult,
)
from .prompts import conflict_resolution_prompt

logger = logging.getLogger(__name__)


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    a_arr = np.asarray(a, dtype=np.float32)
    b_arr = np.asarray(b, dtype=np.float32)
    denom = (np.linalg.norm(a_arr) * np.linalg.norm(b_arr)) + 1e-12
    return float(np.dot(a_arr, b_arr) / denom)


class ConflictResolver:
    """
    Resolves conflicts between new and existing knowledge.

    Flow:
    1. Embed new content
    2. Find semantically similar existing nodes
    3. For each similar node, use LLM to classify the relationship
    4. Apply the resolution (skip/replace/merge/add/flag)
    """

    def __init__(
        self,
        *,
        team_id: Optional[str] = None,
        similarity_threshold: float = 0.7,
        embedding_model: str = "text-embedding-3-small",
    ):
        self.team_id = team_id
        self.similarity_threshold = similarity_threshold
        self.embedding_model = embedding_model

    async def check_conflicts(
        self,
        new_content: str,
        existing_contents: List[Dict[str, Any]],
        *,
        use_case: str = "helpdesk",
    ) -> List[ConflictResolutionResult]:
        """
        Check new content against a list of existing knowledge items.

        Args:
            new_content: The new knowledge text
            existing_contents: List of dicts with 'id', 'content', and optionally 'embedding'
            use_case: Channel use case for prompt parameterization

        Returns:
            List of ConflictResolutionResult for each conflict found
        """
        new_embedding = await llm.embed_single(
            new_content, model=self.embedding_model, team_id=self.team_id
        )

        conflicts = []
        for existing in existing_contents:
            existing_emb = existing.get("embedding")
            if existing_emb is None:
                existing_emb = await llm.embed_single(
                    existing["content"], model=self.embedding_model, team_id=self.team_id
                )

            similarity = _cosine_similarity(new_embedding, existing_emb)
            if similarity < self.similarity_threshold:
                continue

            resolution = await self.resolve_conflict(
                new_content, existing["content"], use_case=use_case
            )
            resolution.existing_node_id = existing.get("id")
            conflicts.append(resolution)

        return conflicts

    async def resolve_conflict(
        self,
        new_content: str,
        existing_content: str,
        *,
        use_case: str = "helpdesk",
    ) -> ConflictResolutionResult:
        """Use LLM to classify the relationship between new and existing knowledge."""
        system, user = conflict_resolution_prompt(new_content, existing_content, use_case)

        try:
            data = await llm.completion_json(user, system=system, team_id=self.team_id)
        except Exception as e:
            logger.warning(f"Conflict resolution LLM call failed: {e}")
            return ConflictResolutionResult(
                relationship=ConflictRelationship.UNRELATED,
                recommendation=ConflictRecommendation.FLAG_REVIEW,
                explanation=f"LLM analysis failed: {e}",
                confidence=0.1,
            )

        try:
            relationship = ConflictRelationship(data.get("relationship", "unrelated"))
        except ValueError:
            relationship = ConflictRelationship.UNRELATED

        try:
            recommendation = ConflictRecommendation(data.get("recommendation", "flag_review"))
        except ValueError:
            recommendation = ConflictRecommendation.FLAG_REVIEW

        return ConflictResolutionResult(
            relationship=relationship,
            recommendation=recommendation,
            explanation=data.get("explanation", ""),
            confidence=float(data.get("confidence", 0.5)),
            merged_content=data.get("merged_content"),
        )

    async def resolve_and_apply(
        self,
        new_content: str,
        existing_nodes: List[Dict[str, Any]],
        *,
        use_case: str = "helpdesk",
        auto_approve_threshold: float = 0.8,
    ) -> Dict[str, Any]:
        """
        Check conflicts and apply automatic resolutions.

        High-confidence resolutions (skip, replace, add_as_new) are auto-applied.
        Contradictions and uncertain results are queued for human review.
        """
        conflicts = await self.check_conflicts(new_content, existing_nodes, use_case=use_case)

        if not conflicts:
            return {"action": "add_as_new", "auto_applied": True, "conflicts": []}

        for conflict in conflicts:
            if conflict.recommendation == ConflictRecommendation.SKIP:
                if conflict.confidence >= auto_approve_threshold:
                    return {
                        "action": "skip",
                        "auto_applied": True,
                        "reason": "Duplicate detected with high confidence",
                        "conflicts": [conflict],
                    }

            elif conflict.recommendation == ConflictRecommendation.REPLACE:
                if conflict.confidence >= auto_approve_threshold:
                    return {
                        "action": "replace",
                        "auto_applied": True,
                        "existing_node_id": conflict.existing_node_id,
                        "conflicts": [conflict],
                    }

            elif conflict.recommendation == ConflictRecommendation.MERGE:
                if conflict.confidence >= auto_approve_threshold and conflict.merged_content:
                    return {
                        "action": "merge",
                        "auto_applied": True,
                        "merged_content": conflict.merged_content,
                        "existing_node_id": conflict.existing_node_id,
                        "conflicts": [conflict],
                    }

            elif conflict.recommendation == ConflictRecommendation.FLAG_REVIEW:
                return {
                    "action": "flag_review",
                    "auto_applied": False,
                    "reason": conflict.explanation,
                    "conflicts": [conflict],
                }

        return {"action": "add_as_new", "auto_applied": True, "conflicts": conflicts}
