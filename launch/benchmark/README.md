# Scientific Benchmark: RAPTOR Engine vs mem0 vs Baselines

> **Goal**: Prove with reproducible numbers that our RAPTOR + Knowledge Graph engine outperforms mem0 and vanilla RAG on long-term memory tasks. No cherry-picked data, no synthetic benchmarks we designed to win.

## Why This Benchmark Is Credible

| Concern | How We Address It |
|---------|-------------------|
| "You made up the data" | LOCOMO dataset from Snap Research (EMNLP). Contradiction test uses publicly verifiable facts. |
| "You tuned your system for this test" | Same embeddings (text-embedding-3-small), same answer LLM, same evaluation pipeline for all systems. |
| "Different eval methods for each system" | Every system gets BOTH token F1 AND LLM-as-judge (4 dimensions) scoring. |
| "Not reproducible" | Temperature=0, deterministic, all code open-source, documented methodology. |
| "Small dataset" | LOCOMO has ~1500 QA pairs across 5 reasoning types. Plus contradiction stress test. |

## Systems Compared

| System | What It Is | Extraction | Embeddings | Answer Gen |
|--------|-----------|------------|------------|------------|
| **raptor-engine** (ours) | RAPTOR trees + Knowledge Graph + conflict resolution | Claude Sonnet 4.6 | text-embedding-3-small | Claude Sonnet 4.6 |
| **mem0** | mem0ai open-source with Qdrant | gpt-4o-mini* | text-embedding-3-small | Claude Sonnet 4.6** |
| **vanilla-rag** | Embeddings + cosine similarity, top-5 | N/A | text-embedding-3-small | Claude Sonnet 4.6 |
| **full-context** | Entire conversation passed to LLM | N/A | N/A | Claude Sonnet 4.6 |

\* mem0 doesn't support Anthropic for extraction (sends temperature+top_p which Anthropic rejects)
\** mem0 only does retrieval — we add the SAME answer generation LLM for fair comparison

## Datasets

### LOCOMO (Snap Research, EMNLP 2024)
- 10 long conversations, ~300 turns each, ~35 sessions
- ~1500 QA pairs across 5 reasoning types:
  - **Single-hop** (Category 1): Direct fact recall
  - **Temporal** (Category 2): Time-based reasoning
  - **Multi-hop** (Category 3): Connecting facts across sessions
  - **Commonsense** (Category 4): External + dialogue knowledge
  - **Adversarial** (Category 5): Robustness to misleading questions

### Contradiction Stress Test
5 scenarios using publicly verifiable facts:
1. **Twitter/X rebrand** — name change, engagement shift
2. **Pricing changes** — price increase then partial rollback
3. **Tech stack migration** — localStorage to httpOnly cookies
4. **Team personnel changes** — people leaving, role transfers
5. **Conflicting operational advice** — dangerous advice corrected

Each scenario has 2-3 chronological conversation sessions and 2-5 questions testing whether the system returns the LATEST correct information.

### Evaluation (Dual-Method)

**Token F1** (free, fast):
- Token-level overlap between prediction and ground truth
- Standard NLP metric, comparable across papers

**LLM-as-Judge** (gpt-4o-mini, ~$0.01/question):
4 dimensions scored 0-3 each:
- **Relevance**: Does the answer address the question?
- **Accuracy**: Is the information correct vs ground truth?
- **Completeness**: Does it cover all key points?
- **Hallucination**: Any fabricated info? (3 = clean)

Composite = (R + A + C + H) / 12 * 100 → 0-100 scale

## Quick Start

### Prerequisites

```bash
# 1. Start our learning engine
cd /path/to/self-learning-agents
make dev

# 2. Start Qdrant for mem0
docker run -d -p 6333:6333 qdrant/qdrant

# 3. Set API keys
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
```

### Run Benchmarks

```bash
cd launch/benchmark
pip install -r requirements.txt

# Quick test — contradiction scenarios only (~5 min, ~$2)
python benchmark_suite.py --quick

# Contradiction test with all adapters (~15 min, ~$5)
python benchmark_suite.py --dataset contradiction

# LOCOMO — 1 conversation, head-to-head (~20 min, ~$10)
python benchmark_suite.py --dataset locomo --max-conversations 1

# Full benchmark — everything (~2 hours, ~$50)
python benchmark_suite.py --full

# Without LLM judge (faster, cheaper, less informative)
python benchmark_suite.py --dataset contradiction --no-judge

# Just our engine vs mem0
python benchmark_suite.py --adapters raptor-engine,mem0 --dataset contradiction
```

### Results

```
outputs/
├── predictions_raptor-engine.json   # Raw predictions + judge scores
├── predictions_mem0.json
├── predictions_vanilla-rag.json
├── eval_raptor-engine.json          # Aggregated metrics
├── eval_mem0.json
├── eval_vanilla-rag.json
└── benchmark_report.md              # THE comparison report
```

## Expected Results

Based on architectural analysis and prior benchmarking (IncidentFox PR #343):

| Category | Expected Winner | Why |
|----------|----------------|-----|
| **Contradiction** | **RAPTOR Engine** by a lot | 5x5 conflict resolution matrix vs mem0's "store both facts" approach. mem0 scored 63.9% on contradictions in PR #343. |
| **Temporal supersession** | **RAPTOR Engine** | Temporal context + correction detection vs mem0's flat timestamped facts |
| **Multi-hop** | **RAPTOR Engine** | Knowledge graph traversal connects entities. RAPTOR hierarchy provides multi-level context. |
| **Completeness** | **RAPTOR Engine** | mem0 strips context to atomic facts (1.9/3.0 completeness in PR #343). We preserve full procedural context. |
| **Single-hop** | **Tie** | Both can do basic recall |
| **Latency** | **mem0** | mem0 retrieval is ~214ms. Our engine is ~1-3.5s (more processing). |
| **Ingestion speed** | **RAPTOR Engine** | mem0 is slow (~11s/item, LLM extraction). We batch more efficiently. |

## Cost Estimate

| Run | Approximate Cost | Time |
|-----|-----------------|------|
| Quick (contradiction only) | ~$2 | ~5 min |
| Contradiction + judge | ~$5 | ~15 min |
| LOCOMO 1 conversation | ~$10 | ~20 min |
| Full benchmark | ~$50 | ~2 hours |

## Prior Art

This benchmark builds on the mem0 comparison from [IncidentFox PR #343](https://github.com/incidentfox/incidentfox/pull/343), which found:
- mem0 composite: 76.1/100 on synthetic SRE data
- mem0 weakest on: contradiction (63.9%), compliance (54.2%), completeness (1.9/3.0)
- mem0 strongest on: temporal recall (91.7%), cross-entity (86.1%)

This benchmark fixes the limitations of that PR:
1. Uses public data instead of synthetic SRE knowledge items
2. Runs the SAME evaluation on ALL systems (not different methods per system)
3. Includes our engine as a direct participant (PR #343 didn't run the RAG engine through the judge)
