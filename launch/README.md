# Launch Assets

Two projects for demonstrating the self-learning engine's superiority:

## 1. OpenClaw Skill (`openclaw-skill/`)

An MCP server + OpenClaw skill that replaces OpenClaw's primitive Markdown-file memory with our RAPTOR + Knowledge Graph + conflict resolution engine. Demonstrates that our learning engine makes any AI agent dramatically smarter.

**Distribution play**: OpenClaw has 182K+ GitHub stars. Publishing this skill on ClawHub gets our technology in front of the largest open-source AI agent community.

## 2. LOCOMO Benchmark (`benchmark/`)

A reproducible benchmark comparing our learning engine against vanilla RAG and full-context baselines on the LOCOMO long-term conversational memory dataset. Generates a comparison report showing per-category performance (single-hop, temporal, multi-hop, commonsense, adversarial).

**Credibility play**: Concrete numbers showing our engine outperforms alternatives, especially on temporal reasoning and multi-hop queries where RAPTOR + Knowledge Graph shine.

## Quick Start

```bash
# Prerequisites: docker compose running the platform
cd /Users/apple/Desktop/self-learning-agents
make dev

# Run the benchmark
cd launch/benchmark
pip install -r requirements.txt
python setup_data.py
python locomo_runner.py

# Install the OpenClaw skill
cd launch/openclaw-skill
# See README.md for installation instructions
```
