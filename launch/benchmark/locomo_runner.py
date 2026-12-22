#!/usr/bin/env python3
"""
LOCOMO Benchmark Runner

Evaluates memory systems on the LOCOMO long-term conversational memory benchmark.
Compares our RAPTOR engine against vanilla RAG and full-context baselines.

Usage:
    python locomo_runner.py [--adapters raptor-engine,vanilla-rag,full-context]
                            [--max-conversations 3]
                            [--max-questions 50]
                            [--engine-url http://localhost:8002]
                            [--categories 1,2,3]

Examples:
    # Quick test (1 conversation, 20 questions)
    python locomo_runner.py --max-conversations 1 --max-questions 20

    # Full benchmark
    python locomo_runner.py

    # Only our engine vs vanilla RAG on temporal questions
    python locomo_runner.py --adapters raptor-engine,vanilla-rag --categories 2
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from tqdm import tqdm

from adapters import (
    OurEngineAdapter,
    VanillaRAGAdapter,
    FullContextAdapter,
    NoContextAdapter,
    MemoryAdapter,
)
from evaluate import evaluate_predictions
from report import generate_report

DATA_FILE = Path(__file__).parent / "data" / "locomo10.json"
OUTPUT_DIR = Path(__file__).parent / "outputs"

ADAPTER_REGISTRY = {
    "raptor-engine": OurEngineAdapter,
    "vanilla-rag": VanillaRAGAdapter,
    "full-context": FullContextAdapter,
    "no-context": NoContextAdapter,
}


def load_dataset(path: Path) -> list[dict]:
    if not path.exists():
        print(f"Dataset not found at {path}")
        print("Run: python setup_data.py")
        sys.exit(1)
    return json.loads(path.read_text())


def extract_conversations(sample: dict) -> list[dict]:
    """Extract session conversations from a LOCOMO sample."""
    sessions = []
    i = 1
    while True:
        key = f"session_{i}"
        if key not in sample.get("conversation", {}):
            break
        turns = sample["conversation"][key]
        date_key = f"session_{i}_date_time"
        date = sample["conversation"].get(date_key, f"session_{i}")

        text_lines = []
        for turn in turns:
            speaker = turn.get("speaker", "?")
            text = turn.get("text", "")
            text_lines.append(f"{speaker}: {text}")

        sessions.append({
            "session_id": i,
            "date": date,
            "text": "\n".join(text_lines),
            "num_turns": len(turns),
        })
        i += 1

    return sessions


def extract_qa(sample: dict, categories: list[int] | None = None) -> list[dict]:
    """Extract QA pairs from a LOCOMO sample, optionally filtered by category."""
    qas = sample.get("qa", [])
    if categories:
        qas = [qa for qa in qas if qa.get("category") in categories]
    return qas


async def run_adapter(
    adapter: MemoryAdapter,
    sessions: list[dict],
    questions: list[dict],
    sample_id: str,
    progress_prefix: str = "",
) -> list[dict]:
    """Run a single adapter: ingest all sessions, then answer all questions."""

    # Ingest sessions
    for session in sessions:
        metadata = {"session_id": session["session_id"], "date": session["date"]}
        await adapter.ingest(session["text"], metadata=metadata)

    # Answer questions
    predictions = []
    for qa in tqdm(questions, desc=f"{progress_prefix}{adapter.name}", leave=False):
        question = qa["question"]
        ground_truth = qa["answer"]
        category = qa.get("category", 0)

        try:
            answer = await adapter.query(question)
        except Exception as e:
            answer = f"ERROR: {e}"

        predictions.append({
            "sample_id": sample_id,
            "question": question,
            "prediction": answer,
            "ground_truth": ground_truth,
            "category": category,
            "adapter": adapter.name,
            "evidence": qa.get("evidence", []),
        })

    return predictions


async def run_benchmark(
    adapter_names: list[str],
    max_conversations: int | None = None,
    max_questions: int | None = None,
    engine_url: str = "http://localhost:8002",
    categories: list[int] | None = None,
):
    """Run the full benchmark across all adapters."""

    dataset = load_dataset(DATA_FILE)
    if max_conversations:
        dataset = dataset[:max_conversations]

    OUTPUT_DIR.mkdir(exist_ok=True)

    all_results = {}

    for adapter_name in adapter_names:
        if adapter_name not in ADAPTER_REGISTRY:
            print(f"Unknown adapter: {adapter_name}")
            continue

        print(f"\n{'='*60}")
        print(f"  Running: {adapter_name}")
        print(f"{'='*60}")

        # Create adapter
        if adapter_name == "raptor-engine":
            adapter = OurEngineAdapter(engine_url=engine_url, team_id=f"bench-{adapter_name}")
        else:
            adapter = ADAPTER_REGISTRY[adapter_name]()

        all_predictions = []
        total_ingest_time = 0
        total_query_time = 0

        for conv_idx, sample in enumerate(dataset):
            sample_id = sample.get("sample_id", f"conv-{conv_idx}")
            sessions = extract_conversations(sample)
            questions = extract_qa(sample, categories=categories)

            if max_questions:
                questions = questions[:max_questions]

            if not sessions or not questions:
                continue

            print(f"\n  Conversation {conv_idx + 1}/{len(dataset)}: "
                  f"{len(sessions)} sessions, {len(questions)} questions")

            # Reset adapter state
            await adapter.reset()

            # Ingest
            t0 = time.time()
            for session in sessions:
                metadata = {"session_id": session["session_id"], "date": session["date"]}
                await adapter.ingest(session["text"], metadata=metadata)
            ingest_time = time.time() - t0
            total_ingest_time += ingest_time
            print(f"  Ingestion: {ingest_time:.1f}s ({len(sessions)} sessions)")

            # Query
            t0 = time.time()
            prefix = f"  Conv {conv_idx+1} | "
            for qa in tqdm(questions, desc=f"{prefix}{adapter_name}", leave=False):
                question = qa["question"]
                ground_truth = qa["answer"]
                category = qa.get("category", 0)

                try:
                    answer = await adapter.query(question)
                except Exception as e:
                    answer = f"ERROR: {e}"

                all_predictions.append({
                    "sample_id": sample_id,
                    "question": question,
                    "prediction": answer,
                    "ground_truth": ground_truth,
                    "category": category,
                    "adapter": adapter_name,
                })
            query_time = time.time() - t0
            total_query_time += query_time
            print(f"  Queries: {query_time:.1f}s ({len(questions)} questions)")

        # Save raw predictions
        pred_path = OUTPUT_DIR / f"predictions_{adapter_name}.json"
        pred_path.write_text(json.dumps(all_predictions, indent=2))

        # Evaluate
        eval_result = evaluate_predictions(all_predictions)
        all_results[adapter_name] = eval_result

        eval_path = OUTPUT_DIR / f"eval_{adapter_name}.json"
        eval_path.write_text(json.dumps(eval_result, indent=2))

        overall = eval_result.get("overall", {})
        print(f"\n  Results for {adapter_name}:")
        print(f"    F1: {overall.get('f1', 0):.1%}")
        print(f"    Contains: {overall.get('contains_answer', 0):.1%}")
        print(f"    Exact Match: {overall.get('exact_match', 0):.1%}")
        print(f"    Ingest time: {total_ingest_time:.1f}s")
        print(f"    Query time: {total_query_time:.1f}s")

        # Per-category breakdown
        for cat, cat_data in sorted(eval_result.get("by_category", {}).items()):
            print(f"    {cat_data['name']}: F1={cat_data['f1']:.1%} (n={cat_data['n']})")

        # Cleanup
        if hasattr(adapter, "close"):
            await adapter.close()

    # Generate comparison report
    if len(all_results) > 1:
        report_path = OUTPUT_DIR / "benchmark_report.md"
        model = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")
        report = generate_report(all_results, output_path=report_path, model_name=model)
        print(f"\n  Report written to {report_path}")

    return all_results


def main():
    parser = argparse.ArgumentParser(description="LOCOMO Benchmark Runner")
    parser.add_argument(
        "--adapters",
        default="raptor-engine,vanilla-rag,full-context,no-context",
        help="Comma-separated list of adapters to test",
    )
    parser.add_argument("--max-conversations", type=int, default=None, help="Max conversations to test")
    parser.add_argument("--max-questions", type=int, default=None, help="Max questions per conversation")
    parser.add_argument("--engine-url", default="http://localhost:8002", help="Learning engine URL")
    parser.add_argument(
        "--categories",
        default=None,
        help="Comma-separated category numbers to test (1-5)",
    )
    args = parser.parse_args()

    adapter_names = [a.strip() for a in args.adapters.split(",")]
    categories = [int(c) for c in args.categories.split(",")] if args.categories else None

    results = asyncio.run(run_benchmark(
        adapter_names=adapter_names,
        max_conversations=args.max_conversations,
        max_questions=args.max_questions,
        engine_url=args.engine_url,
        categories=categories,
    ))


if __name__ == "__main__":
    main()
