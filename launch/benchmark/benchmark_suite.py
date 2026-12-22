#!/usr/bin/env python3
"""
Scientific Head-to-Head Benchmark: Our RAPTOR Engine vs mem0 vs Baselines

Design principles:
  1. PUBLIC DATA ONLY — LOCOMO (Snap Research) + publicly verifiable contradiction scenarios
  2. SAME EVAL FOR ALL — every system gets token F1 AND LLM-as-judge scoring
  3. SAME LLM — all systems use the same model for answer generation (only extraction differs)
  4. SAME EMBEDDINGS — all systems use text-embedding-3-small
  5. REPRODUCIBLE — temperature=0, deterministic, documented methodology
  6. FAIR CONFIG — no tuning one system more than another

Usage:
    # Quick sanity check (1 conversation, 10 questions)
    python benchmark_suite.py --quick

    # Contradiction test only (fastest, most dramatic results)
    python benchmark_suite.py --dataset contradiction

    # Full LOCOMO benchmark (expensive, ~$30-50)
    python benchmark_suite.py --dataset locomo --max-conversations 3

    # Head-to-head: our engine vs mem0 only
    python benchmark_suite.py --adapters raptor-engine,mem0

    # Everything
    python benchmark_suite.py --full

Prerequisites:
    - Our engine running: make dev (from project root)
    - Qdrant for mem0: docker run -p 6333:6333 qdrant/qdrant
    - API keys: ANTHROPIC_API_KEY, OPENAI_API_KEY in environment
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from tqdm import tqdm

from adapters import OurEngineAdapter, Mem0Adapter, VanillaRAGAdapter, FullContextAdapter, CogneeAdapter, SupermemoryAdapter, GraphitiAdapter
from evaluate import evaluate_predictions, token_f1
from llm_judge import judge_batch, aggregate_judge_scores
from report import generate_report
from real_data import load_all_datasets, setup_locomo, setup_contradiction_test, setup_longmemeval
from scale_data import build_scale_benchmark

OUTPUT_DIR = Path(__file__).parent / "outputs"

ADAPTER_REGISTRY = {
    "raptor-engine": lambda: OurEngineAdapter(
        engine_url=os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002"),
    ),
    "mem0": lambda: Mem0Adapter(),
    "vanilla-rag": lambda: VanillaRAGAdapter(),
    "full-context": lambda: FullContextAdapter(),
    "cognee": lambda: CogneeAdapter(),
    "supermemory": lambda: SupermemoryAdapter(),
    "graphiti": lambda: GraphitiAdapter(),
}


async def check_prerequisites(adapter_names: list[str]) -> bool:
    """Verify required services are running."""
    ok = True

    if "raptor-engine" in adapter_names:
        import httpx
        url = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
        try:
            async with httpx.AsyncClient() as c:
                r = await c.get(f"{url}/health", timeout=5)
                r.raise_for_status()
                print(f"  [OK] Learning engine at {url}")
        except Exception:
            print(f"  [FAIL] Learning engine not reachable at {url}")
            print(f"         Run: make dev (from project root)")
            ok = False

    if "mem0" in adapter_names:
        import httpx
        qdrant_host = os.environ.get("QDRANT_HOST", "localhost")
        qdrant_port = os.environ.get("QDRANT_PORT", "6333")
        try:
            async with httpx.AsyncClient() as c:
                r = await c.get(f"http://{qdrant_host}:{qdrant_port}/healthz", timeout=5)
                print(f"  [OK] Qdrant at {qdrant_host}:{qdrant_port}")
        except Exception:
            print(f"  [FAIL] Qdrant not reachable at {qdrant_host}:{qdrant_port}")
            print(f"         Run: docker run -d -p 6333:6333 qdrant/qdrant")
            ok = False

    if not os.environ.get("OPENAI_API_KEY"):
        print("  [FAIL] OPENAI_API_KEY not set (needed for embeddings + mem0 + judge)")
        ok = False

    if "raptor-engine" in adapter_names and not os.environ.get("ANTHROPIC_API_KEY"):
        print("  [WARN] ANTHROPIC_API_KEY not set (needed for raptor-engine if using Claude)")

    return ok


async def run_single_benchmark(
    adapter_name: str,
    samples: list[dict],
    max_questions_per_sample: int | None = None,
    use_judge: bool = True,
) -> dict:
    """Run a single adapter against a dataset and return results."""

    adapter = ADAPTER_REGISTRY[adapter_name]()
    all_predictions = []
    total_ingest_ms = 0
    total_query_ms = 0

    for sample_idx, sample in enumerate(samples):
        sessions = sample["conversations"]
        questions = sample["questions"]
        if max_questions_per_sample:
            questions = questions[:max_questions_per_sample]
        if not sessions or not questions:
            continue

        sample_id = sample.get("sample_id", f"sample-{sample_idx}")
        dataset = sample.get("dataset", "unknown")

        print(f"    {dataset}/{sample_id}: {len(sessions)} sessions, {len(questions)} Qs ... ", end="", flush=True)

        # Reset adapter state
        await adapter.reset()

        # Ingest sessions in order
        for session in sessions:
            try:
                result = await adapter.ingest(session["text"], metadata={
                    "session_id": session.get("session_id"),
                    "date": session.get("date", ""),
                })
                total_ingest_ms += result.get("latency_ms", 0)
            except Exception as e:
                print(f"INGEST ERROR: {e}")

        # Query
        for qa in questions:
            try:
                result = await adapter.query(qa["question"])
                answer = result.get("answer", "")
                latency = result.get("latency_ms", 0)
                total_query_ms += latency
            except Exception as e:
                answer = f"ERROR: {e}"
                latency = 0

            all_predictions.append({
                "sample_id": sample_id,
                "dataset": dataset,
                "question": qa["question"],
                "prediction": answer,
                "ground_truth": qa["answer"],
                "category": qa.get("category", "unknown"),
                "adapter": adapter_name,
                "latency_ms": latency,
            })

        print(f"done")

    # Token-level F1 evaluation
    f1_result = evaluate_predictions(all_predictions)

    # LLM-as-judge evaluation
    judge_result = {}
    if use_judge and all_predictions:
        print(f"    Running LLM judge on {len(all_predictions)} predictions...")
        judged = await judge_batch(all_predictions, concurrency=5)
        judge_result = aggregate_judge_scores(judged)
        all_predictions = judged

    # Cleanup
    if hasattr(adapter, "close"):
        await adapter.close()

    return {
        "adapter": adapter_name,
        "predictions": all_predictions,
        "f1_eval": f1_result,
        "judge_eval": judge_result,
        "timing": {
            "total_ingest_ms": total_ingest_ms,
            "total_query_ms": total_query_ms,
            "avg_query_ms": total_query_ms / len(all_predictions) if all_predictions else 0,
        },
    }


def generate_full_report(all_results: dict[str, dict], output_dir: Path) -> str:
    """Generate a comprehensive comparison report."""

    lines = [
        "# Head-to-Head Benchmark: RAPTOR Engine vs mem0 vs Baselines",
        "",
        f"**Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"**Completion Model**: {os.environ.get('DEFAULT_MODEL', 'claude-sonnet-4-6')}",
        f"**Embedding Model**: text-embedding-3-small",
        f"**Judge Model**: {os.environ.get('JUDGE_MODEL', 'gpt-4o-mini')}",
        "",
        "## Methodology",
        "",
        "### Fairness Controls",
        "- **Same LLM** for all answer generation (only extraction model differs — mem0 uses gpt-4o-mini for fact extraction, our engine uses Claude Sonnet 4.6)",
        "- **Same embeddings** (text-embedding-3-small, 1536 dims) across all systems",
        "- **Same evaluation** pipeline for all systems (token F1 + LLM-as-judge)",
        "- **Public datasets only** — no data created by us",
        "- **Temperature = 0** — deterministic, reproducible",
        "",
        "### Datasets",
        "- **LOCOMO** (Snap Research, EMNLP 2024): 10 long conversations, ~1500 QA pairs, 5 reasoning types",
        "- **Contradiction Stress Test**: 5 scenarios using publicly verifiable facts (Twitter/X rebrand, pricing changes, team changes, security updates, conflicting advice)",
        "",
        "### Evaluation",
        "- **Token F1**: Token-level overlap between prediction and ground truth (primary metric)",
        "- **LLM-as-Judge**: 4-dimension scoring (Relevance, Accuracy, Completeness, Hallucination), composite 0-100",
        "",
    ]

    # Overall comparison table
    lines.extend([
        "## Overall Results",
        "",
        "| System | Token F1 | Judge Composite | Avg Latency (ms) |",
        "|--------|----------|-----------------|-------------------|",
    ])

    sorted_results = sorted(
        all_results.items(),
        key=lambda x: x[1].get("judge_eval", {}).get("composite", {}).get("mean", 0),
        reverse=True,
    )

    for name, result in sorted_results:
        f1 = result.get("f1_eval", {}).get("overall", {}).get("f1", 0)
        composite = result.get("judge_eval", {}).get("composite", {}).get("mean", 0)
        avg_latency = result.get("timing", {}).get("avg_query_ms", 0)
        lines.append(f"| **{name}** | {f1:.1%} | {composite:.1f}/100 | {avg_latency:.0f}ms |")

    lines.append("")

    # Judge dimensions breakdown
    if any(r.get("judge_eval") for r in all_results.values()):
        lines.extend([
            "## LLM-Judge Dimension Breakdown",
            "",
            "| System | Relevance (0-3) | Accuracy (0-3) | Completeness (0-3) | Hallucination (0-3) |",
            "|--------|-----------------|----------------|---------------------|---------------------|",
        ])

        for name, result in sorted_results:
            je = result.get("judge_eval", {})
            r = je.get("relevance", {}).get("mean", 0)
            a = je.get("accuracy", {}).get("mean", 0)
            c = je.get("completeness", {}).get("mean", 0)
            h = je.get("hallucination", {}).get("mean", 0)
            lines.append(f"| **{name}** | {r:.2f} | {a:.2f} | {c:.2f} | {h:.2f} |")

        lines.append("")

    # Per-category comparison
    all_categories = set()
    for result in all_results.values():
        cats = result.get("f1_eval", {}).get("by_category", {})
        all_categories.update(cats.keys() if isinstance(cats, dict) else [])
        cats = result.get("judge_eval", {}).get("by_category", {})
        all_categories.update(cats.keys() if isinstance(cats, dict) else [])

    if all_categories:
        lines.extend([
            "## Results by Category",
            "",
            "| Category | " + " | ".join(f"**{n}**" for n, _ in sorted_results) + " |",
            "|----------|" + "|".join("-" * (len(n) + 4) for n, _ in sorted_results) + "|",
        ])

        for cat in sorted(all_categories, key=str):
            row = f"| {cat} |"
            for name, result in sorted_results:
                # Prefer judge composite, fall back to F1
                je_cat = result.get("judge_eval", {}).get("by_category", {}).get(cat, {})
                f1_cat = result.get("f1_eval", {}).get("by_category", {})
                if isinstance(f1_cat, dict):
                    f1_cat = f1_cat.get(cat, {})
                else:
                    f1_cat = {}

                if je_cat:
                    score = je_cat.get("composite_mean", 0)
                    row += f" {score:.1f}/100 |"
                elif f1_cat:
                    score = f1_cat.get("f1", 0)
                    row += f" F1:{score:.1%} |"
                else:
                    row += " — |"
            lines.append(row)

        lines.append("")

    # Head-to-head analysis
    our = all_results.get("raptor-engine", {})
    mem0_r = all_results.get("mem0", {})
    vanilla = all_results.get("vanilla-rag", {})

    if our and mem0_r:
        our_composite = our.get("judge_eval", {}).get("composite", {}).get("mean", 0)
        mem0_composite = mem0_r.get("judge_eval", {}).get("composite", {}).get("mean", 0)
        diff = our_composite - mem0_composite
        pct = (diff / mem0_composite * 100) if mem0_composite > 0 else 0

        lines.extend([
            "## Head-to-Head: RAPTOR Engine vs mem0",
            "",
            f"**Overall**: RAPTOR Engine scores {our_composite:.1f}/100 vs mem0's {mem0_composite:.1f}/100 ({pct:+.1f}%)",
            "",
        ])

        # Per-category comparison
        our_cats = our.get("judge_eval", {}).get("by_category", {})
        mem0_cats = mem0_r.get("judge_eval", {}).get("by_category", {})

        if our_cats and mem0_cats:
            lines.extend([
                "| Category | RAPTOR Engine | mem0 | Delta |",
                "|----------|---------------|------|-------|",
            ])
            for cat in sorted(set(list(our_cats.keys()) + list(mem0_cats.keys())), key=str):
                our_score = our_cats.get(cat, {}).get("composite_mean", 0)
                mem0_score = mem0_cats.get(cat, {}).get("composite_mean", 0)
                delta = our_score - mem0_score
                marker = "**" if abs(delta) > 5 else ""
                lines.append(
                    f"| {cat} | {our_score:.1f} | {mem0_score:.1f} | {marker}{delta:+.1f}{marker} |"
                )
            lines.append("")

    # Timing comparison
    lines.extend([
        "## Performance",
        "",
        "| System | Total Ingest (s) | Total Query (s) | Avg Query (ms) |",
        "|--------|------------------|-----------------|----------------|",
    ])

    for name, result in sorted_results:
        t = result.get("timing", {})
        lines.append(
            f"| **{name}** | {t.get('total_ingest_ms', 0)/1000:.1f}s | "
            f"{t.get('total_query_ms', 0)/1000:.1f}s | "
            f"{t.get('avg_query_ms', 0):.0f}ms |"
        )

    lines.extend([
        "",
        "## Reproducibility",
        "",
        "```bash",
        "# Install dependencies",
        "pip install -r requirements.txt",
        "",
        "# Start services",
        "make dev  # our learning engine",
        "docker run -d -p 6333:6333 qdrant/qdrant  # for mem0",
        "",
        "# Run benchmark",
        "python benchmark_suite.py --full",
        "```",
        "",
        "All code, data references, and evaluation scripts are open-source.",
        "",
    ])

    report = "\n".join(lines)
    report_path = output_dir / "benchmark_report.md"
    report_path.write_text(report)
    print(f"\nReport written to {report_path}")
    return report


async def main():
    parser = argparse.ArgumentParser(description="Scientific Head-to-Head Benchmark")
    parser.add_argument(
        "--adapters", default="raptor-engine,mem0,vanilla-rag",
        help="Comma-separated adapters (raptor-engine, mem0, vanilla-rag, full-context)",
    )
    parser.add_argument("--dataset", default="all", help="Dataset: locomo, contradiction, multidoc, all")
    parser.add_argument("--max-conversations", type=int, default=None)
    parser.add_argument("--max-questions", type=int, default=None)
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM-as-judge (faster, cheaper)")
    parser.add_argument("--quick", action="store_true", help="Quick test: contradiction only, 5 Qs each")
    parser.add_argument("--full", action="store_true", help="Full benchmark: all datasets, all adapters")
    args = parser.parse_args()

    adapter_names = [a.strip() for a in args.adapters.split(",")]

    if args.quick:
        args.dataset = "contradiction"
        args.max_questions = 5

    if args.full:
        args.dataset = "all"
        adapter_names = ["raptor-engine", "mem0", "vanilla-rag", "full-context"]

    print("=" * 70)
    print("  SCIENTIFIC BENCHMARK: Head-to-Head Comparison")
    print("=" * 70)
    print(f"\n  Adapters: {', '.join(adapter_names)}")
    print(f"  Dataset: {args.dataset}")
    print(f"  LLM Judge: {'enabled' if not args.no_judge else 'disabled'}")

    # Check prerequisites
    print(f"\n  Checking prerequisites...")
    ok = await check_prerequisites(adapter_names)
    if not ok:
        print("\n  Fix the issues above and retry.")
        sys.exit(1)

    # Load datasets
    all_samples = []
    if args.dataset in ("locomo", "all"):
        locomo = setup_locomo()
        if args.max_conversations:
            locomo = locomo[:args.max_conversations]
        all_samples.extend(locomo)
    if args.dataset in ("contradiction", "all"):
        all_samples.extend(setup_contradiction_test())
    if args.dataset in ("longmemeval", "all"):
        lme_max = args.max_questions or 30
        all_samples.extend(setup_longmemeval(max_questions=lme_max))
    if args.dataset in ("scale", "all"):
        scale = build_scale_benchmark(max_playbooks=args.max_conversations or 0)
        all_samples.extend(scale["samples"])
    if args.dataset in ("multidoc", "all"):
        from real_data import setup_multidoc2dial
        all_samples.extend(setup_multidoc2dial())

    if not all_samples:
        print("No data loaded. Run setup_data.py first for LOCOMO.")
        sys.exit(1)

    total_q = sum(len(s["questions"]) for s in all_samples)
    print(f"\n  Total: {len(all_samples)} samples, {total_q} questions")

    OUTPUT_DIR.mkdir(exist_ok=True)

    # Run each adapter
    all_results = {}
    for adapter_name in adapter_names:
        if adapter_name not in ADAPTER_REGISTRY:
            print(f"\n  Unknown adapter: {adapter_name}, skipping")
            continue

        print(f"\n{'='*60}")
        print(f"  Running: {adapter_name}")
        print(f"{'='*60}")

        try:
            result = await run_single_benchmark(
                adapter_name=adapter_name,
                samples=all_samples,
                max_questions_per_sample=args.max_questions,
                use_judge=not args.no_judge,
            )
            all_results[adapter_name] = result

            # Save raw results with unique filenames (never overwrite)
            ts = datetime.now().strftime("%Y%m%d_%H%M")
            ds_tag = args.dataset if hasattr(args, 'dataset') else "mixed"

            pred_path = OUTPUT_DIR / f"predictions_{adapter_name}_{ds_tag}_{ts}.json"
            pred_path.write_text(json.dumps(result["predictions"], indent=2, default=str))

            eval_path = OUTPUT_DIR / f"eval_{adapter_name}_{ds_tag}_{ts}.json"
            eval_path.write_text(json.dumps({
                "adapter": adapter_name,
                "dataset": ds_tag,
                "timestamp": ts,
                "f1_eval": result["f1_eval"],
                "judge_eval": result["judge_eval"],
                "timing": result["timing"],
            }, indent=2, default=str))

            # Also write to latest (for convenience)
            (OUTPUT_DIR / f"predictions_{adapter_name}.json").write_text(
                json.dumps(result["predictions"], indent=2, default=str))
            (OUTPUT_DIR / f"eval_{adapter_name}.json").write_text(
                json.dumps({"f1_eval": result["f1_eval"], "judge_eval": result["judge_eval"], "timing": result["timing"]}, indent=2, default=str))

            # Print summary
            f1 = result["f1_eval"].get("overall", {}).get("f1", 0)
            composite = result["judge_eval"].get("composite", {}).get("mean", 0) if result["judge_eval"] else 0
            avg_ms = result["timing"]["avg_query_ms"]
            print(f"\n  {adapter_name} Results:")
            print(f"    Token F1:        {f1:.1%}")
            if composite > 0:
                print(f"    Judge Composite: {composite:.1f}/100")
            print(f"    Avg latency:     {avg_ms:.0f}ms")

        except Exception as e:
            print(f"\n  ERROR running {adapter_name}: {e}")
            import traceback
            traceback.print_exc()

    # Generate comparison report
    if len(all_results) >= 2:
        print(f"\n{'='*60}")
        print("  Generating comparison report...")
        print(f"{'='*60}")
        generate_full_report(all_results, OUTPUT_DIR)

    print(f"\n  All results saved to {OUTPUT_DIR}/")
    print("  Done.")


if __name__ == "__main__":
    asyncio.run(main())
