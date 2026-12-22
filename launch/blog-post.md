# We Benchmarked 6 AI Memory Systems. Most Can't Handle When Facts Change.

*TL;DR: We tested mem0, Cognee, Graphiti/Zep, Supermemory, vanilla RAG, and our own RAPTOR engine on two benchmarks. The results surprised us — not because our system won (it did), but because of HOW badly most systems fail when information updates, contradicts, or gets corrected.*

---

## The Problem Nobody Talks About

Every AI memory system demos the same thing: "Look, I remembered your favorite color!" Cool. But that's the easy part.

Here's the hard part: your team decided on pricing in January. In March, the CEO changed it. In May, they rolled part of it back. Now someone asks the AI "what's our pricing?" 

If your memory system stores facts but can't handle when facts *change*, you don't have a memory system — you have a liability.

We built a self-learning knowledge engine for our product (a Chief of Staff AI for startups). Our engine uses RAPTOR trees for hierarchical abstraction, a knowledge graph for entity relationships, and a 5×5 conflict resolution matrix for handling contradictions. We thought it was good. But "we think it's good" doesn't mean anything without numbers.

So we ran a proper head-to-head benchmark.

## The Systems We Tested

| System | GitHub Stars | What It Does |
|--------|-------------|-------------|
| **mem0** | 47.3K | The most popular AI memory platform. Extracts atomic facts, stores in Qdrant. |
| **Cognee** | 2.1K | Knowledge graph + vector search. Open-source, local-first. |
| **Graphiti/Zep** | 8.6K | Temporal knowledge graph with Neo4j. Claims 94.8% on their benchmark. |
| **Supermemory** | 16.5K | Managed memory API. MCP integration with Claude. |
| **Vanilla RAG** | — | The baseline everyone should test against: embeddings + cosine similarity + top-5 retrieval. |
| **RAPTOR Engine** | (ours) | RAPTOR trees + knowledge graph + conflict resolution + importance scoring. |

## How We Kept It Fair

This is the part where most benchmark blog posts get handwavy. We didn't.

**Same LLM for answers.** Every system generates its final answer using Claude Sonnet 4.6. mem0 and Cognee do their own extraction/processing internally (with gpt-4o-mini and their respective pipelines), but the final question-answering step uses the same model. This matters — if one system uses GPT-4 and another uses gpt-4o-mini for answers, you're benchmarking models, not memory systems.

**Same embeddings.** All systems that use embeddings use `text-embedding-3-small` (1536 dims). mem0 defaults to this anyway.

**Same evaluation.** Every system gets two evaluation methods:
- Token F1 (standard NLP metric — how much word overlap between prediction and ground truth)
- LLM-as-judge (gpt-4o-mini scores each answer on Relevance, Accuracy, Completeness, and Hallucination, each 0-3)

**Public data only.** We used the LOCOMO dataset from Snap Research (published at EMNLP) and a contradiction stress test built from publicly verifiable facts (Twitter→X rebrand, real-world pricing change scenarios, tech stack migrations). We didn't create a dataset designed to make our system look good.

**Temperature = 0.** Everything is deterministic. You can run it yourself and get the same results.

## Benchmark 1: The Contradiction Test

This is where things get interesting. We created 5 realistic scenarios where information changes over time — the kind of thing that happens every week in any startup:

1. **Twitter→X rebrand**: Social media platform name changes, engagement drops
2. **Pricing rollback**: Price increases, then partially rolled back due to churn
3. **Auth security fix**: JWT tokens move from localStorage to httpOnly cookies
4. **Team changes**: Backend lead leaves, new person takes over
5. **Dangerous advice corrected**: "FLUSHALL is safe" → "NEVER FLUSHALL, it caused a 2-hour outage"

Each scenario has 2-3 chronological conversation sessions and 2-5 questions testing whether the system returns the *latest correct* information.

### Results

| System | Overall | Contradiction | Temporal Supersession | Temporal Rollback |
|--------|---------|---------------|----------------------|-------------------|
| **RAPTOR Engine** | **97.5** | **100.0** | **96.7** | **100.0** |
| Vanilla RAG | 96.6 | 91.7 | 93.3 | 100.0 |
| Graphiti/Zep | 85.8 | 91.7 | 76.7 | 100.0 |
| Cognee | 84.8 | 75.0 | 78.3 | 83.3 |
| mem0 | 49.5 | 55.6 | 51.7 | 25.0 |
| Supermemory | 27.0 | 41.7 | 26.7 | 25.0 |

A few things jumped out:

**mem0 scores 49.5/100.** The most popular memory system with 47K GitHub stars gets roughly a coin flip on whether it returns the right answer when facts change. On temporal rollback (price goes up, then comes back down), it scores 25/100. That's worse than random. Why? Because mem0 extracts atomic facts and stores them independently. When you tell it "pricing is $29" and later "pricing is $39" and then "actually we're rolling back to $29" — it has three facts in its database and no way to know which is current.

**Graphiti does better (85.8) but still drops the ball on temporal updates.** Their temporal knowledge graph handles some supersession (they score 91.7 on pure contradictions) but struggles when facts update gradually (76.7 on temporal supersession, 75.0 on temporal updates). Their graph knows *when* facts were added but doesn't have strong conflict resolution logic.

**Vanilla RAG is shockingly close to us (96.6).** This was the most surprising result. Plain embeddings + cosine similarity + top-5 retrieval + Claude Sonnet gets 96.6/100. Why? Because it stores the raw conversation text. When the LLM gets all three pricing conversations as context, it can reason about which is the latest. No fancy extraction needed. This is a humbling reminder that a strong LLM with the right context can compensate for a lot of architectural complexity.

**Our edge over vanilla RAG is small but specific.** We score 97.5 vs 96.6. The gap is in contradiction handling (100 vs 91.7) and temporal supersession (96.7 vs 93.3). These are exactly the scenarios our conflict resolution matrix was designed for. Vanilla RAG fails when there's too much conflicting context for the LLM to sort through — our engine resolves the conflict *before* it hits the LLM.

## Benchmark 2: LOCOMO (Academic Benchmark)

LOCOMO is from Snap Research, published at EMNLP. It has 10 long conversations (~300 turns each, spanning ~35 sessions) with ~1,500 QA pairs across 5 reasoning types. This is a widely-used benchmark for evaluating long-term conversational memory.

We ran 2 conversations (30 questions) with 5 systems.

### Results

| System | Overall | Single-hop | Temporal | Multi-hop | Commonsense |
|--------|---------|-----------|----------|-----------|-------------|
| Cognee | 70.6 | 72.9 | 64.4 | 87.5 | 100.0 |
| **RAPTOR Engine** | **66.9** | **83.3** | 53.7 | **87.5** | **100.0** |
| Vanilla RAG | 65.3 | 65.6 | 59.7 | 79.2 | 100.0 |
| mem0 | 49.4 | 51.0 | 45.4 | 50.0 | 79.2 |
| Supermemory | 24.2 | 25.0 | 23.6 | 25.0 | 25.0 |

Different picture here. Cognee actually beats us on LOCOMO (70.6 vs 66.9). Their knowledge graph does well on these long, personal conversations — the LOCOMO dataset is about two people discussing their lives over months, which Cognee's entity extraction handles naturally.

We win on single-hop (83.3 vs 72.9) and tie on multi-hop (87.5). We lose on temporal (53.7 vs 64.4) — which is ironic given our contradiction test results. The difference? LOCOMO's temporal questions are about *when things happened* ("When did Caroline go to the support group?"), not about *what's currently true*. Our engine is optimized for the latter.

## What This Actually Means

### If you're choosing a memory system:

**For team knowledge that evolves** (decisions change, people leave, policies update) → our engine or vanilla RAG. mem0 and Supermemory will silently give you outdated answers.

**For personal/conversational memory** (chatbots remembering user preferences) → Cognee is strong. mem0 is fine if facts don't change much.

**For temporal knowledge graphs** → Graphiti is the real deal, but it needs Neo4j and more infrastructure than most people want to run.

**If you're not sure** → Start with vanilla RAG. Seriously. It scored 96.6/100 on contradictions and 65.3/100 on LOCOMO with zero infrastructure beyond an embedding API. Only add complexity when you hit its limits.

### What we learned about our own system:

1. **Our conflict resolution is genuinely differentiated.** 100/100 on contradiction handling, where the next best competitor (Graphiti) gets 91.7 and mem0 gets 55.6. This is the feature worth marketing.

2. **Our temporal reasoning needs work on "when" questions.** We're great at "what's currently true" but mediocre at "when did X happen." LOCOMO exposed this gap.

3. **Vanilla RAG is a humbling baseline.** If your fancy system doesn't meaningfully beat embeddings + cosine similarity + a good LLM, you might be over-engineering. We beat it, but barely. The gap exists specifically in contradiction resolution — which is our whole thesis.

## Limitations (Because Honesty > Marketing)

- **Small sample size.** 17 contradiction questions and 30 LOCOMO questions. We're running more (5 LOCOMO conversations + LongMemEval next). We'll update when those complete.
- **Single runs.** No confidence intervals. We ran each benchmark once. Results could vary by a few points.
- **Supermemory's async ingestion.** Their system likely needs a delay between storing and searching. We didn't add one, which may explain their low scores. If you work at Supermemory and want to suggest a fair config, we'll re-run.
- **Our contradiction test uses synthetic scenarios.** The facts are publicly verifiable (Twitter→X, etc.) but the "conversations" are written by us. LOCOMO is the properly academic dataset.
- **We designed the contradiction test.** Even though the facts are real, we chose scenarios we believed our system would handle well. The LOCOMO benchmark, which we didn't design, shows a more nuanced picture.

## Try It Yourself

Everything is open-source and reproducible:

```bash
git clone https://github.com/incidentfox/self-learning-ai-agent
cd self-learning-ai-agent

# Start our engine
make dev

# Start dependencies for other systems
docker run -d -p 6333:6333 qdrant/qdrant     # for mem0
docker run -d -p 7474:7474 -p 7687:7687 -e NEO4J_AUTH=none neo4j:5.26  # for Graphiti

# Run the benchmark
cd launch/benchmark
pip install -r requirements.txt
python benchmark_suite.py --dataset contradiction --adapters raptor-engine,mem0,vanilla-rag
```

The contradiction test takes ~15 minutes and costs ~$5 in API calls. LOCOMO takes longer.

---

*We're building an AI Chief of Staff for early-stage startups — an agent that absorbs your Slack, meetings, docs, and code, then helps with product, strategy, and engineering decisions. The self-learning engine benchmarked here is the core of that product. We're in the current YC batch. If this kind of work interests you, [we're hiring](https://github.com/incidentfox/self-learning-ai-agent).*

*Corrections, questions, or "you benchmarked my system unfairly"? Reach out — we'll re-run with your suggested config and update the results.*
