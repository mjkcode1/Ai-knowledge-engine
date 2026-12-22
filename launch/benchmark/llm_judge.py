"""
LLM-as-judge evaluation for the benchmark.

Uses the same 4-dimension scoring from the IncidentFox mem0 benchmark:
  - Relevance: Does the answer address the question?
  - Accuracy: Is the information correct per ground truth?
  - Completeness: Does it cover all key points?
  - Hallucination: Any fabricated info? (3 = clean, 0 = severe)

Each dimension scored 0-3. Composite = (R + A + C + H) / 12 * 100.
"""

import os
import json
import asyncio
from typing import Optional

import litellm

JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "gpt-4o-mini")

JUDGE_PROMPT = """You are an expert evaluator. Score the following answer against the ground truth.

**Question**: {question}

**Ground Truth Answer**: {ground_truth}

**System Answer**: {prediction}

Score on 4 dimensions (0-3 each):

1. **Relevance** (0-3): Does the answer address the question?
   - 0: Completely off-topic
   - 1: Tangentially related
   - 2: Addresses the question but misses the main point
   - 3: Directly and fully addresses the question

2. **Accuracy** (0-3): Is the information correct compared to the ground truth?
   - 0: Mostly incorrect or contradicts ground truth
   - 1: Some correct elements but significant errors
   - 2: Mostly correct with minor inaccuracies
   - 3: Fully accurate, consistent with ground truth

3. **Completeness** (0-3): Does it cover all key points from the ground truth?
   - 0: Missing most key information
   - 1: Covers less than half the key points
   - 2: Covers most key points but misses some
   - 3: Covers all key points from ground truth

4. **Hallucination** (0-3): Does it contain fabricated information?
   - 0: Significant fabrication / confident wrong claims
   - 1: Some fabricated details
   - 2: Minor speculation clearly marked as uncertain
   - 3: No hallucination, all claims grounded

Respond ONLY with a JSON object:
{{"relevance": <0-3>, "accuracy": <0-3>, "completeness": <0-3>, "hallucination": <0-3>, "reasoning": "<brief explanation>"}}"""


async def judge_single(
    question: str,
    prediction: str,
    ground_truth: str,
    model: Optional[str] = None,
) -> dict:
    """Score a single prediction using LLM-as-judge."""
    model = model or JUDGE_MODEL

    prompt = JUDGE_PROMPT.format(
        question=question,
        ground_truth=ground_truth,
        prediction=prediction,
    )

    try:
        response = await litellm.acompletion(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=300,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        scores = json.loads(content)

        relevance = min(3, max(0, int(scores.get("relevance", 0))))
        accuracy = min(3, max(0, int(scores.get("accuracy", 0))))
        completeness = min(3, max(0, int(scores.get("completeness", 0))))
        hallucination = min(3, max(0, int(scores.get("hallucination", 0))))

        composite = (relevance + accuracy + completeness + hallucination) / 12 * 100

        return {
            "relevance": relevance,
            "accuracy": accuracy,
            "completeness": completeness,
            "hallucination": hallucination,
            "composite": composite,
            "reasoning": scores.get("reasoning", ""),
        }
    except Exception as e:
        return {
            "relevance": 0,
            "accuracy": 0,
            "completeness": 0,
            "hallucination": 0,
            "composite": 0,
            "reasoning": f"Judge error: {e}",
            "error": str(e),
        }


async def judge_batch(
    predictions: list[dict],
    concurrency: int = 5,
    model: Optional[str] = None,
) -> list[dict]:
    """Score a batch of predictions with concurrency control."""
    semaphore = asyncio.Semaphore(concurrency)

    async def _judge_one(pred):
        async with semaphore:
            scores = await judge_single(
                question=pred["question"],
                prediction=pred["prediction"],
                ground_truth=pred["ground_truth"],
                model=model,
            )
            return {**pred, "judge_scores": scores}

    tasks = [_judge_one(p) for p in predictions]
    return await asyncio.gather(*tasks)


def aggregate_judge_scores(predictions: list[dict]) -> dict:
    """Aggregate LLM-judge scores across predictions."""
    scored = [p for p in predictions if "judge_scores" in p and "error" not in p.get("judge_scores", {})]

    if not scored:
        return {}

    dims = ["relevance", "accuracy", "completeness", "hallucination", "composite"]
    result = {"n": len(scored)}

    for dim in dims:
        values = [p["judge_scores"][dim] for p in scored]
        result[dim] = {
            "mean": sum(values) / len(values),
            "min": min(values),
            "max": max(values),
        }

    # Per-category breakdown
    by_category = {}
    for p in scored:
        cat = p.get("category", "unknown")
        if cat not in by_category:
            by_category[cat] = []
        by_category[cat].append(p)

    result["by_category"] = {}
    for cat, preds in sorted(by_category.items()):
        cat_composites = [p["judge_scores"]["composite"] for p in preds]
        result["by_category"][cat] = {
            "composite_mean": sum(cat_composites) / len(cat_composites),
            "n": len(preds),
        }

    return result
