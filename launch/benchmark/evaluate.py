"""
Evaluation metrics for the LOCOMO benchmark.

Implements F1 score (token-level), accuracy, and per-category breakdowns.
"""

import re
import string
from collections import Counter
from typing import Optional


def normalize_answer(s: str) -> str:
    """Normalize answer string for comparison."""
    s = s.lower()
    # Remove articles
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    # Remove punctuation
    s = s.translate(str.maketrans("", "", string.punctuation))
    # Collapse whitespace
    s = " ".join(s.split())
    return s.strip()


def token_f1(prediction: str, ground_truth: str) -> dict:
    """Compute token-level F1 score between prediction and ground truth."""
    pred_tokens = normalize_answer(prediction).split()
    truth_tokens = normalize_answer(ground_truth).split()

    if not pred_tokens and not truth_tokens:
        return {"f1": 1.0, "precision": 1.0, "recall": 1.0, "exact_match": True}

    if not pred_tokens or not truth_tokens:
        return {"f1": 0.0, "precision": 0.0, "recall": 0.0, "exact_match": False}

    common = Counter(pred_tokens) & Counter(truth_tokens)
    num_common = sum(common.values())

    if num_common == 0:
        return {"f1": 0.0, "precision": 0.0, "recall": 0.0, "exact_match": False}

    precision = num_common / len(pred_tokens)
    recall = num_common / len(truth_tokens)
    f1 = 2 * precision * recall / (precision + recall)

    exact = normalize_answer(prediction) == normalize_answer(ground_truth)

    return {"f1": f1, "precision": precision, "recall": recall, "exact_match": exact}


def contains_answer(prediction: str, ground_truth: str) -> bool:
    """Check if the prediction contains the ground truth answer (relaxed match)."""
    return normalize_answer(ground_truth) in normalize_answer(prediction)


def evaluate_predictions(predictions: list[dict]) -> dict:
    """
    Evaluate a list of predictions against ground truth.

    Each prediction dict should have:
      - question: str
      - prediction: str
      - ground_truth: str
      - category: int (1-5)
      - adapter: str
    """
    if not predictions:
        return {}

    category_names = {
        1: "single-hop",
        2: "temporal",
        3: "multi-hop",
        4: "commonsense",
        5: "adversarial",
    }

    overall_f1 = []
    overall_em = []
    overall_contains = []
    by_category: dict[int, list] = {}

    for pred in predictions:
        scores = token_f1(pred["prediction"], pred["ground_truth"])
        contains = contains_answer(pred["prediction"], pred["ground_truth"])
        pred["scores"] = scores
        pred["contains_answer"] = contains

        overall_f1.append(scores["f1"])
        overall_em.append(1.0 if scores["exact_match"] else 0.0)
        overall_contains.append(1.0 if contains else 0.0)

        cat = pred.get("category", 0)
        if cat not in by_category:
            by_category[cat] = []
        by_category[cat].append(pred)

    result = {
        "overall": {
            "f1": sum(overall_f1) / len(overall_f1),
            "exact_match": sum(overall_em) / len(overall_em),
            "contains_answer": sum(overall_contains) / len(overall_contains),
            "n": len(predictions),
        },
        "by_category": {},
    }

    for cat, preds in sorted(by_category.items()):
        cat_f1 = [p["scores"]["f1"] for p in preds]
        cat_em = [1.0 if p["scores"]["exact_match"] else 0.0 for p in preds]
        cat_contains = [1.0 if p["contains_answer"] else 0.0 for p in preds]

        result["by_category"][cat] = {
            "name": category_names.get(cat, f"category-{cat}"),
            "f1": sum(cat_f1) / len(cat_f1),
            "exact_match": sum(cat_em) / len(cat_em),
            "contains_answer": sum(cat_contains) / len(cat_contains),
            "n": len(preds),
        }

    return result
