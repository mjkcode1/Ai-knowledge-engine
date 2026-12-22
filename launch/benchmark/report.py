"""
Generate markdown comparison reports from benchmark results.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional


def generate_report(
    results: dict[str, dict],
    output_path: Optional[Path] = None,
    model_name: str = "claude-sonnet-4-6",
) -> str:
    """
    Generate a markdown report comparing multiple adapters.

    Args:
        results: {adapter_name: evaluation_result}
        output_path: optional file to write to
        model_name: LLM model used
    """

    cat_names = {
        1: "Single-hop",
        2: "Temporal",
        3: "Multi-hop",
        4: "Commonsense",
        5: "Adversarial",
    }

    lines = [
        "# LOCOMO Benchmark Results",
        "",
        f"**Date**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"**Model**: {model_name}",
        f"**Dataset**: LOCOMO-10 (10 conversations, ~300 turns each)",
        "",
        "## Overall Results",
        "",
        "| System | F1 Score | Contains Answer | Exact Match | N |",
        "|--------|----------|-----------------|-------------|---|",
    ]

    # Sort by F1 descending
    sorted_adapters = sorted(results.items(), key=lambda x: x[1].get("overall", {}).get("f1", 0), reverse=True)

    for adapter_name, eval_result in sorted_adapters:
        o = eval_result.get("overall", {})
        lines.append(
            f"| **{adapter_name}** | {o.get('f1', 0):.1%} | "
            f"{o.get('contains_answer', 0):.1%} | "
            f"{o.get('exact_match', 0):.1%} | "
            f"{o.get('n', 0)} |"
        )

    lines.extend([
        "",
        "## Results by Reasoning Type",
        "",
    ])

    # Per-category comparison table
    all_cats = set()
    for eval_result in results.values():
        all_cats.update(eval_result.get("by_category", {}).keys())

    for cat in sorted(all_cats):
        cat_name = cat_names.get(cat, f"Category {cat}")
        lines.extend([
            f"### {cat_name} (Category {cat})",
            "",
            "| System | F1 Score | Contains Answer | N |",
            "|--------|----------|-----------------|---|",
        ])

        cat_results = []
        for adapter_name, eval_result in sorted_adapters:
            cat_data = eval_result.get("by_category", {}).get(cat, {})
            if cat_data:
                cat_results.append((adapter_name, cat_data))

        cat_results.sort(key=lambda x: x[1].get("f1", 0), reverse=True)

        for adapter_name, cat_data in cat_results:
            lines.append(
                f"| **{adapter_name}** | {cat_data.get('f1', 0):.1%} | "
                f"{cat_data.get('contains_answer', 0):.1%} | "
                f"{cat_data.get('n', 0)} |"
            )

        lines.append("")

    # Analysis section
    if len(results) >= 2:
        lines.extend([
            "## Analysis",
            "",
        ])

        our_result = results.get("raptor-engine")
        vanilla_result = results.get("vanilla-rag")
        full_result = results.get("full-context")

        if our_result and vanilla_result:
            our_f1 = our_result.get("overall", {}).get("f1", 0)
            vanilla_f1 = vanilla_result.get("overall", {}).get("f1", 0)
            if vanilla_f1 > 0:
                improvement = (our_f1 - vanilla_f1) / vanilla_f1 * 100
                lines.append(f"- **RAPTOR Engine vs Vanilla RAG**: {improvement:+.1f}% F1 improvement")

            # Per-category improvements
            for cat in sorted(all_cats):
                our_cat = our_result.get("by_category", {}).get(cat, {})
                vanilla_cat = vanilla_result.get("by_category", {}).get(cat, {})
                if our_cat and vanilla_cat and vanilla_cat.get("f1", 0) > 0:
                    cat_improvement = (our_cat["f1"] - vanilla_cat["f1"]) / vanilla_cat["f1"] * 100
                    cat_name = cat_names.get(cat, f"Category {cat}")
                    lines.append(f"  - {cat_name}: {cat_improvement:+.1f}%")

        if our_result and full_result:
            our_f1 = our_result.get("overall", {}).get("f1", 0)
            full_f1 = full_result.get("overall", {}).get("f1", 0)
            if full_f1 > 0:
                gap = (full_f1 - our_f1) / full_f1 * 100
                lines.append(f"- **Gap to full-context upper bound**: {gap:.1f}%")

        lines.append("")

    # Methodology section
    lines.extend([
        "## Methodology",
        "",
        "### Systems Compared",
        "",
        "| System | Description |",
        "|--------|-------------|",
        "| **raptor-engine** | Our system: RAPTOR trees + Knowledge Graph + conflict resolution + multi-strategy retrieval + importance scoring |",
        "| **vanilla-rag** | Baseline: OpenAI embeddings + cosine similarity, 500-char chunks, top-5 retrieval |",
        "| **full-context** | Upper bound: entire conversation passed to LLM (no retrieval needed) |",
        "| **no-context** | Lower bound: LLM with no conversation history (pretraining only) |",
        "",
        "### Evaluation Protocol",
        "",
        "1. Conversations are fed session-by-session to each memory system",
        "2. After all sessions are ingested, QA questions are asked",
        "3. Answers are evaluated against ground truth using:",
        "   - **F1 Score**: Token-level overlap (primary metric)",
        "   - **Contains Answer**: Whether the ground truth appears in the prediction",
        "   - **Exact Match**: Normalized string equality",
        "",
        "### LOCOMO Reasoning Types",
        "",
        "| Category | Description | What it Tests |",
        "|----------|-------------|---------------|",
        "| 1 - Single-hop | Direct factual retrieval | Basic memory recall |",
        "| 2 - Temporal | Time-based reasoning | Ordering events, dates |",
        "| 3 - Multi-hop | Chaining multiple facts | Connecting information across sessions |",
        "| 4 - Commonsense | External knowledge + dialogue | Integration with world knowledge |",
        "| 5 - Adversarial | Misleading questions | Robustness to confusion |",
        "",
    ])

    report = "\n".join(lines)

    if output_path:
        output_path.write_text(report)
        print(f"Report written to {output_path}")

    return report
