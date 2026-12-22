#!/bin/bash
# Run all adapters IN PARALLEL on the scale benchmark.
# Each adapter runs as a separate process. Results merge at the end.
set -e
cd "$(dirname "$0")"

export OPENAI_API_KEY=$(grep OPENAI_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export ANTHROPIC_API_KEY=$(grep ANTHROPIC_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export SUPERMEMORY_API_KEY=$(grep SUPERMEMORY_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export COHERE_API_KEY=$(grep COHERE_API_KEY /Users/apple/Desktop/self-learning-agents/.env | cut -d= -f2)
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USER=neo4j
export NEO4J_PASSWORD=none
export DEFAULT_MODEL=claude-sonnet-4-6
export JUDGE_MODEL=gpt-4o-mini

PYTHON=.venv12/bin/python
DATASET="scale"
# Limit playbooks to 250 for speed (250 playbooks + 75 enterprise = ~325 total items)
EXTRA_ARGS="--max-conversations 250"
TS=$(date +%Y%m%d_%H%M)

echo "========================================"
echo "  PARALLEL BENCHMARK — $(date)"
echo "  Dataset: $DATASET (300+ items)"
echo "  Running all adapters in parallel"
echo "========================================"

mkdir -p outputs

# Run each adapter as a separate background process
echo "Starting raptor-engine..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters raptor-engine \
  2>&1 | tee outputs/parallel_raptor_${TS}.log &
PID_RAPTOR=$!

echo "Starting vanilla-rag..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters vanilla-rag \
  2>&1 | tee outputs/parallel_vanilla_${TS}.log &
PID_VANILLA=$!

echo "Starting mem0..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters mem0 \
  2>&1 | tee outputs/parallel_mem0_${TS}.log &
PID_MEM0=$!

echo "Starting cognee..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters cognee \
  2>&1 | tee outputs/parallel_cognee_${TS}.log &
PID_COGNEE=$!

echo "Starting graphiti..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters graphiti \
  2>&1 | tee outputs/parallel_graphiti_${TS}.log &
PID_GRAPHITI=$!

echo "Starting supermemory..."
$PYTHON benchmark_suite.py --dataset $DATASET $EXTRA_ARGS --adapters supermemory \
  2>&1 | tee outputs/parallel_supermemory_${TS}.log &
PID_SUPER=$!

echo ""
echo "All 6 adapters running in parallel!"
echo "PIDs: raptor=$PID_RAPTOR vanilla=$PID_VANILLA mem0=$PID_MEM0 cognee=$PID_COGNEE graphiti=$PID_GRAPHITI super=$PID_SUPER"
echo ""
echo "Monitor progress:"
echo "  tail -5 outputs/parallel_*_${TS}.log"
echo ""

# Wait for all to complete
echo "Waiting for all adapters to finish..."
wait $PID_VANILLA
echo "  [DONE] vanilla-rag"
wait $PID_SUPER
echo "  [DONE] supermemory"
wait $PID_RAPTOR
echo "  [DONE] raptor-engine"
wait $PID_MEM0
echo "  [DONE] mem0"
wait $PID_COGNEE
echo "  [DONE] cognee"
wait $PID_GRAPHITI
echo "  [DONE] graphiti"

echo ""
echo "========================================"
echo "  ALL DONE — $(date)"
echo "========================================"

# Print summary from each log
echo ""
echo "=== RESULTS SUMMARY ==="
for adapter in raptor vanilla mem0 cognee graphiti supermemory; do
  LOG="outputs/parallel_${adapter}_${TS}.log"
  if [ -f "$LOG" ]; then
    SCORE=$(grep "Judge Composite:" "$LOG" | tail -1 | awk '{print $3}')
    echo "  ${adapter}: ${SCORE:-ERROR}"
  fi
done
