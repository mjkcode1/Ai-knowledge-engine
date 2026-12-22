# Benchmark Status — Honest State of Affairs

**Last updated**: 2026-02-22 10:15 AM PST
**Status**: MESSY — multiple partial runs, no single clean end-to-end benchmark

---

## What Exists

### 1. Contradiction Test (COMPLETE, but weak)
- **17 questions**, 5 scenarios
- **All 6 systems tested**: raptor (97.5), vanilla-rag (96.6), graphiti (85.8), cognee (84.8), mem0 (49.5), supermemory (27.0)
- **Problem**: We designed the data. n=17 is tiny. Vanilla RAG is 0.9 points behind us.
- **Files**: `benchmark/outputs/` (from early runs, predictions overwritten by later runs)

### 2. LOCOMO Academic (COMPLETE, small sample)
- **30 questions**, 2 of 10 conversations from Snap Research
- **5 systems**: cognee (70.6), raptor (66.9), vanilla-rag (65.3), mem0 (49.4), supermemory (24.2)
- **Problem**: Only 2 conversations. Small sample.
- **Files**: `benchmark/outputs/locomo_run.log`

### 3. Scale Test — WITHOUT Cohere (COMPLETE, 3 systems only)
- **29 questions**, 175 items (100 Scoutflo playbooks + 75 enterprise)
- **3 systems completed**: vanilla-rag (92.8), raptor (87.4), mem0 (82.8)
- **Problem**: Cohere reranking was NOT installed. Cognee/Graphiti/Supermemory never ran.
- **Files**: `benchmark/outputs/raptor_final_100.log`, `vanilla_solo_scale.log`, `mem0_solo_scale.log`

### 4. Scale Test — WITH Cohere (FAILED — 8.6/100)
- Raptor-engine only, 175 items, Cohere installed
- **Result**: 8.6/100 — queries returned empty (0ms latency)
- **Root cause**: Engine was restarting/unstable during query phase. Direct query test shows engine works fine (confidence 0.798, 3 sources).
- **The ported retrieval code (BM25, HyDE, Cohere, QueryDecomp) may have timing/error-handling issues under benchmark load.**
- **Files**: `benchmark/outputs/raptor_cohere_scale.log`

### Key Finding: The 87.4 Score IS Our Real Result
- The 87.4/100 score (Run 3, without Cohere) used an older Docker image where the retrieval code was simpler and more stable
- Direct query testing confirms the engine produces good results (confidence 0.798)
- The benchmark adapter's rapid-fire queries may overwhelm the engine during the transition from ingestion to query phase
- **Action needed**: Add a health check/cooldown between ingestion and querying in the benchmark adapter

### 5. MultiHop-RAG Ablation (COMPLETE, STRONG — from rag_benchmarking repo)
- **2,556 queries**, 609 documents
- **72.89% Recall@10**, beats RAPTOR baseline ~70%
- Ablation: semantic 55.2% → +RAPTOR 62.5% → +Cohere 71.8% → +BM25 72.4% → +HyDE 72.89%
- **This is the strongest result we have.** Different repo (`/Users/apple/Desktop/rag_benchmarking/`)
- **Problem**: Tests retrieval recall, not end-to-end answer quality or contradiction handling

---

## What Went Wrong (Timeline)

| Time | What happened |
|------|--------------|
| Evening Day 1 | Contradiction test worked. LOCOMO 2-conv worked. Good results. |
| Night Day 1 | Kicked off scale test (325 items, all 6 adapters sequential). Estimated 14-16 hours. |
| Night Day 1 | Docker disk filled up (42GB). Postgres crashed. All services down. |
| Night Day 1 | Cleaned Docker. Restarted. Tried parallel — engine crashed under concurrent load from 6 adapters. |
| Night Day 1 | Ran adapters solo. Raptor failed — DB had 1,666 leftover nodes from all previous runs. O(n²) conflict resolution. |
| Morning Day 2 | Cleaned DB. Ran raptor solo with 175 items. Got 87.4/100. But Cohere was NOT installed in Docker. |
| Morning Day 2 | Discovered Cohere missing. Fixed lockfile. Rebuilt image. Re-running with Cohere. |

**Root causes of mess:**
1. **No proper test isolation** — all runs share the same DB. Leftover data contaminates results.
2. **No Docker resource management** — disk filled, containers crashed.
3. **The adapter's reset() doesn't work reliably** — it tries to delete via config-service API but misses data.
4. **Concurrent load kills the engine** — single uvicorn worker can't handle 6 benchmark adapters at once.
5. **uv lockfile wasn't regenerated** — Cohere dependency was in pyproject.toml but not in uv.lock.

---

## What We Can Credibly Claim

### Strong claims (evidence supports)
- Our retrieval architecture improves recall by +17.7 points over semantic-only (2,556 queries, ablation study)
- Cohere reranking is the single biggest factor (+9.3 points)
- mem0 struggles with contradictions (49.5/100 on our test)

### Weak claims (evidence is suggestive but not definitive)
- We beat mem0 at scale (87.4 vs 82.8 — small gap, no Cohere, n=29)
- We handle contradictions better than everyone (97.5 — but n=17, our data)
- Cognee is our closest competitor (84.8 contradiction, 70.6 LOCOMO)

### Claims we CANNOT make
- "We beat vanilla RAG" — we don't, at any scale tested (92.8 vs 87.4)
- "We outperform SOTA" — no head-to-head on standard benchmarks with all systems
- "Statistically significant results" — single runs, no confidence intervals

---

## What Needs to Happen for a Clean Benchmark

### Infrastructure fixes (before any more runs)
1. **DB isolation**: Each adapter run gets its own team_id (UUID), not the shared default
2. **Docker resources**: Set memory limits, monitor disk, clean between runs
3. **Single-adapter runs**: Don't run multiple adapters against the learning engine simultaneously
4. **Cohere confirmed**: Now installed and verified in Docker container

### The clean run we need
1. Clean DB (zero nodes)
2. Run raptor-engine on 175-item scale test WITH Cohere (~30 min)
3. Compare against already-completed vanilla-rag (92.8) and mem0 (82.8)
4. If raptor + Cohere > 92.8, we have a real story
5. If raptor + Cohere < 92.8, be honest about it
6. Run cognee and graphiti on same dataset for full comparison (1-2 hours each)

### For the blog post
- Lead with the MultiHop-RAG ablation (2,556 queries, strong science)
- Include contradiction test as capability demo (not benchmark)
- Include scale test results once clean
- Be transparent about methodology and limitations

---

## File Locations

| File | What it contains |
|------|-----------------|
| `launch/benchmark/outputs/raptor_cohere_scale.log` | RUNNING — raptor with Cohere on 175 items |
| `launch/benchmark/outputs/raptor_final_100.log` | Raptor WITHOUT Cohere: 87.4/100 |
| `launch/benchmark/outputs/vanilla_solo_scale.log` | Vanilla RAG scale: 92.8/100 |
| `launch/benchmark/outputs/mem0_solo_scale.log` | mem0 scale: 82.8/100 |
| `launch/benchmark/outputs/locomo_run.log` | LOCOMO 2-conv results |
| `launch/benchmark/outputs/RESULTS_SUMMARY.md` | Contradiction test full results (all 6 systems) |
| `launch/benchmark/benchmark_suite.py` | Main benchmark runner |
| `launch/benchmark/adapters.py` | All 6 adapter implementations |
| `launch/benchmark/scale_data.py` | Scale test data generator (Scoutflo + enterprise) |
| `launch/benchmark/llm_judge.py` | LLM-as-judge evaluation |
| `launch/blog-post.md` | Blog post draft (NEEDS REWRITING with actual results) |
| `/Users/apple/Desktop/rag_benchmarking/` | MultiHop-RAG benchmark (separate repo, strongest results) |

---

## Immediate Next Steps

1. Wait for raptor+Cohere run to finish (~30 min)
2. If score > 92.8: We have a story. Update blog post.
3. If score < 92.8: Be honest. Lead with ablation study instead.
4. Run cognee + graphiti on same 175-item dataset for full comparison
5. Rewrite blog post based on actual, verified results
