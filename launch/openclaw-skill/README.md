# RAPTOR Memory — OpenClaw Skill

> **Replace OpenClaw's flat-file memory with a self-learning knowledge engine.**

OpenClaw's built-in memory stores information in Markdown files with basic BM25 + vector search. It doesn't learn, doesn't resolve conflicts, and can't abstract across information.

This skill replaces it with a production-grade knowledge engine featuring:
- **RAPTOR trees** — hierarchical multi-level abstraction (detail → summary → overview)
- **Knowledge graphs** — entity-relationship extraction and graph traversal retrieval
- **Conflict resolution** — 5x5 matrix (skip/replace/merge/add/flag) when new info contradicts old
- **Multi-strategy retrieval** — semantic + graph + hierarchical search combined
- **Importance scoring** — observation-driven with temporal decay (frequently-used knowledge surfaces first)
- **Correction learning** — detects "actually, that's wrong" and auto-updates

## The Difference

| | OpenClaw Memory | RAPTOR Memory |
|---|---|---|
| **Storage** | Markdown files (`~/.openclaw/memory/`) | Structured knowledge graph + pgvector embeddings |
| **Search** | BM25 + basic cosine similarity | Multi-strategy: semantic + graph traversal + RAPTOR hierarchy |
| **Conflicts** | Last write wins (silent data loss) | 5x5 conflict resolution (detect, classify, resolve/flag) |
| **Abstraction** | None — raw text | RAPTOR tree builds summaries at multiple levels |
| **Importance** | Manual curation + FSRS-6 | Observation-driven scoring (usage frequency, recency, authority) |
| **Learning** | Append text to files | Extract structured knowledge, dedup, merge, type-classify |
| **Corrections** | Manual edit | Auto-detect corrections, supersede old knowledge |
| **Scalability** | Degrades as files grow | pgvector + hierarchical indexing |

## Installation

### Prerequisites

1. Docker and Docker Compose
2. An Anthropic API key (`ANTHROPIC_API_KEY`)
3. An OpenAI API key (`OPENAI_API_KEY`) — for embeddings

### Step 1: Start the learning engine

```bash
cd /path/to/self-learning-agents
cp .env.example .env
# Edit .env with your API keys
make dev
```

This starts PostgreSQL + pgvector, the config service, and the learning engine on port 8002.

### Step 2: Install the MCP server

```bash
cd launch/openclaw-skill/mcp-server
pip install -r requirements.txt
```

### Step 3: Add to OpenClaw

**Option A: Install as a skill**

Copy the skill directory to your OpenClaw skills folder:

```bash
cp -r launch/openclaw-skill ~/.openclaw/skills/raptor-memory
```

Then configure the MCP server in your OpenClaw config:

```json
{
  "mcpServers": {
    "raptor-memory": {
      "command": "python",
      "args": ["/path/to/launch/openclaw-skill/mcp-server/server.py"],
      "env": {
        "LEARNING_ENGINE_URL": "http://localhost:8002"
      }
    }
  }
}
```

**Option B: MCP server only (works with Claude Desktop, Cursor, etc.)**

Add to your MCP client config:

```json
{
  "mcpServers": {
    "raptor-memory": {
      "command": "python",
      "args": ["/path/to/launch/openclaw-skill/mcp-server/server.py"],
      "env": {
        "LEARNING_ENGINE_URL": "http://localhost:8002"
      }
    }
  }
}
```

## Demo

### Feed your agent some team knowledge:

```
> Learn this: "Our Q1 priorities are: 1) Ship v2 API, 2) Migrate to PostgreSQL, 3) Launch mobile app"
```

The engine extracts structured knowledge, classifies it (FACTUAL + TEMPORAL), and stores it with embeddings.

### Ask a question:

```
> What are our priorities this quarter?
```

Returns a grounded answer with confidence score and source citation.

### Correct information:

```
> Actually, we dropped the mobile app from Q1. New priority #3 is "Improve onboarding flow"
```

The engine detects the correction, supersedes the old knowledge, and updates future answers.

### Ask again:

```
> What are our Q1 priorities?
```

Now returns the corrected answer — the old "mobile app" priority is gone.

### Verify with stats:

```
> Show me knowledge stats
```

Returns: total nodes, knowledge types breakdown, average importance, growth over time.

## How It Works

```
User → OpenClaw → MCP Server → Learning Engine API
                                    ↓
                              PostgreSQL + pgvector
                              RAPTOR Tree Builder
                              Knowledge Graph
                              Conflict Resolver
                              Importance Scorer
```

1. **Learn**: Content → LLM extracts structured knowledge → dedup check → conflict resolution → store with embeddings → build RAPTOR summaries
2. **Query**: Question → query analysis → multi-strategy retrieval (semantic + graph + hierarchy) → reranking → grounded answer with citations
3. **Correct**: Correction detected → old knowledge superseded → new knowledge stored → RAPTOR tree updated

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LEARNING_ENGINE_URL` | `http://localhost:8002` | Learning engine API URL |
| `TEAM_ID` | `default` | Team ID for knowledge isolation |

## Architecture Note

This MCP server is a thin HTTP proxy to the learning engine. All intelligence (extraction, conflict resolution, retrieval, importance scoring) runs in the learning engine service, which uses:
- **litellm** with Claude Sonnet 4.6 for analysis/extraction
- **OpenAI text-embedding-3-small** for embeddings (1536 dims)
- **pgvector** for vector similarity search
- **NetworkX** for knowledge graph operations
