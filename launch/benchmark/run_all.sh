#!/bin/bash
# Run all remaining benchmarks sequentially to avoid resource contention.
# Results are saved with unique timestamps so nothing gets overwritten.

set -e
cd "$(dirname "$0")"

export OPENAI_API_KEY=$(grep OPENAI_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export ANTHROPIC_API_KEY=$(grep ANTHROPIC_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export SUPERMEMORY_API_KEY=sm_oMkLZwerboFzcUy8qv6aeM_YFjrXwANewLKZkdGdzUktAqIuqwsNHJwpMmNfHKQdjBNszpmdGBZiuhvPmqqrTcR
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USER=neo4j
export NEO4J_PASSWORD=none
export DEFAULT_MODEL=claude-sonnet-4-6
export JUDGE_MODEL=gpt-4o-mini

PYTHON=.venv12/bin/python

echo "========================================"
echo "  Benchmark Suite — Full Run"
echo "  Started: $(date)"
echo "========================================"

# 1. Contradiction test — all adapters (fast, ~15 min)
echo ""
echo ">>> [1/3] Contradiction Test (all adapters)"
$PYTHON benchmark_suite.py --dataset contradiction \
  --adapters raptor-engine,mem0,vanilla-rag,cognee,graphiti,supermemory \
  2>&1 | tee outputs/run_contradiction_$(date +%Y%m%d_%H%M).log

# 2. LOCOMO — 5 conversations (slow, ~2 hours)
echo ""
echo ">>> [2/3] LOCOMO (5 conversations, all adapters)"
$PYTHON benchmark_suite.py --dataset locomo \
  --max-conversations 5 --max-questions 15 \
  --adapters raptor-engine,mem0,vanilla-rag,cognee,graphiti,supermemory \
  2>&1 | tee outputs/run_locomo5_$(date +%Y%m%d_%H%M).log

# 3. LongMemEval — 20 questions (medium, ~1 hour)
echo ""
echo ">>> [3/3] LongMemEval (20 questions, all adapters)"
$PYTHON benchmark_suite.py --dataset longmemeval \
  --max-questions 20 \
  --adapters raptor-engine,mem0,vanilla-rag,cognee,graphiti,supermemory \
  2>&1 | tee outputs/run_longmemeval_$(date +%Y%m%d_%H%M).log

echo ""
echo "========================================"
echo "  All benchmarks complete!"
echo "  Finished: $(date)"
echo "  Results in: outputs/"
echo "========================================"
