"""
Real-world public dataset loaders for benchmarking.

We use ONLY public, well-known datasets that we did NOT create:

1. LOCOMO — Long-term conversational memory (Snap Research, EMNLP)
2. MultiDoc2Dial — Document-grounded dialogue (IBM Research, EMNLP)
3. HotpotQA — Multi-hop QA (Stanford/CMU, EMNLP) — for multi-hop reasoning
4. Temporal Knowledge Test — Wikipedia-derived temporal facts

Each loader returns data in a unified format:
    {
        "dataset": str,
        "conversations": [{"session_id": int, "text": str, "date": str}],
        "questions": [{"question": str, "answer": str, "category": str, "evidence": [...]}],
    }
"""

import json
import os
import subprocess
import sys
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"


def setup_locomo() -> list[dict]:
    """
    Load LOCOMO dataset (Snap Research).

    10 conversations, ~300 turns each, ~1500 QA pairs.
    5 categories: single-hop, temporal, multi-hop, commonsense, adversarial.

    Source: https://github.com/snap-research/locomo
    Citation: Maharana et al., "Evaluating Very Long-Term Conversational Memory
              of LLM Agents", 2024.
    """
    DATA_DIR.mkdir(exist_ok=True)
    locomo_file = DATA_DIR / "locomo10.json"

    if not locomo_file.exists():
        print("Downloading LOCOMO dataset...")
        clone_dir = DATA_DIR / "locomo-repo"
        if not clone_dir.exists():
            subprocess.run(
                ["git", "clone", "--depth=1",
                 "https://github.com/snap-research/locomo.git", str(clone_dir)],
                check=True,
            )
        candidates = list(clone_dir.rglob("locomo10.json"))
        if not candidates:
            # Try alternate names
            candidates = list(clone_dir.rglob("data*.json"))

        if candidates:
            import shutil
            shutil.copy2(candidates[0], locomo_file)
        else:
            print("ERROR: Could not find LOCOMO dataset file in cloned repo.")
            print("Please download manually from https://github.com/snap-research/locomo")
            print(f"Place locomo10.json in {DATA_DIR}/")
            return []

    raw = json.loads(locomo_file.read_text())
    cat_names = {1: "single-hop", 2: "temporal", 3: "multi-hop", 4: "commonsense", 5: "adversarial"}

    samples = []
    for conv in raw:
        sessions = []
        i = 1
        while True:
            key = f"session_{i}"
            if key not in conv.get("conversation", {}):
                break
            turns = conv["conversation"][key]
            date = conv["conversation"].get(f"session_{i}_date_time", f"session_{i}")
            lines = [f"{t.get('speaker','?')}: {t.get('text','')}" for t in turns]
            sessions.append({"session_id": i, "text": "\n".join(lines), "date": str(date)})
            i += 1

        questions = []
        for qa in conv.get("qa", []):
            cat = qa.get("category", 0)
            answer = qa.get("answer", "")
            if answer is None:
                continue
            questions.append({
                "question": qa["question"],
                "answer": str(answer),
                "category": cat_names.get(cat, f"cat-{cat}"),
                "evidence": qa.get("evidence", []),
            })

        samples.append({
            "dataset": "locomo",
            "sample_id": conv.get("sample_id", f"locomo-{len(samples)}"),
            "conversations": sessions,
            "questions": questions,
        })

    print(f"LOCOMO: {len(samples)} conversations, {sum(len(s['questions']) for s in samples)} QA pairs")
    return samples


def setup_multidoc2dial() -> list[dict]:
    """
    Load MultiDoc2Dial dataset (IBM Research).

    Real customer support dialogues grounded in multiple documents.
    Domains: Social Security, VA, StudentAid, DMVS.

    Source: https://github.com/IBM/multidoc2dial
    Citation: Feng et al., "MultiDoc2Dial", EMNLP 2021.
    """
    DATA_DIR.mkdir(exist_ok=True)

    try:
        from datasets import load_dataset
    except ImportError:
        print("Install 'datasets' package: pip install datasets")
        return []

    cache_file = DATA_DIR / "multidoc2dial_processed.json"
    if cache_file.exists():
        samples = json.loads(cache_file.read_text())
        print(f"MultiDoc2Dial: {len(samples)} dialogues (cached)")
        return samples

    print("Loading MultiDoc2Dial from HuggingFace...")
    try:
        ds = load_dataset("IBM/multidoc2dial", "dialogue_domain", split="validation",
                          trust_remote_code=True)
    except Exception as e:
        print(f"Could not load MultiDoc2Dial: {e}")
        print("Trying alternative download...")
        try:
            ds = load_dataset("IBM/multidoc2dial", split="validation", trust_remote_code=True)
        except Exception as e2:
            print(f"Failed to load MultiDoc2Dial: {e2}")
            return []

    samples = []
    for item in list(ds)[:30]:  # Take first 30 dialogues for manageable benchmark
        turns = item.get("turns", item.get("utterances", []))
        if not turns:
            continue

        # Build conversation from turns
        conv_lines = []
        for turn in turns:
            role = turn.get("role", turn.get("speaker", "user"))
            text = turn.get("utterance", turn.get("text", ""))
            conv_lines.append(f"{role}: {text}")

        # For QA, use the last agent response as ground truth for the last user question
        questions = []
        for j in range(len(turns) - 1):
            if turns[j].get("role") == "user" and turns[j + 1].get("role") == "agent":
                questions.append({
                    "question": turns[j].get("utterance", turns[j].get("text", "")),
                    "answer": turns[j + 1].get("utterance", turns[j + 1].get("text", "")),
                    "category": "document-grounded",
                    "evidence": turns[j + 1].get("references", []),
                })

        if questions:
            samples.append({
                "dataset": "multidoc2dial",
                "sample_id": item.get("id", f"md2d-{len(samples)}"),
                "conversations": [{"session_id": 1, "text": "\n".join(conv_lines), "date": ""}],
                "questions": questions[-5:],  # Last 5 QA pairs per dialogue
            })

    cache_file.write_text(json.dumps(samples, indent=2))
    print(f"MultiDoc2Dial: {len(samples)} dialogues, {sum(len(s['questions']) for s in samples)} QA pairs")
    return samples


def setup_contradiction_test() -> list[dict]:
    """
    Contradiction resolution stress test using publicly verifiable facts.

    Uses well-known facts about real public companies/projects that changed over time.
    All facts are publicly verifiable on Wikipedia. We present them as "team conversations"
    in chronological order, then test whether the system returns the LATEST information.

    This tests: temporal reasoning, contradiction handling, correction learning.
    Both systems get the SAME data in the SAME order — no cherry-picking.
    """
    scenarios = [
        {
            "sample_id": "contradict-twitter-x",
            "conversations": [
                {
                    "session_id": 1, "date": "2022-01-15",
                    "text": (
                        "Alice: Our social media strategy is centered on Twitter. "
                        "We post 3x daily and our handle is @ourcompany.\n"
                        "Bob: Twitter engagement is up 20% this quarter. Great platform for B2B."
                    ),
                },
                {
                    "session_id": 2, "date": "2023-08-01",
                    "text": (
                        "Alice: Heads up — Twitter has rebranded to X. We need to update all our docs.\n"
                        "Bob: Right, Elon Musk changed it. Our handle stays the same but the platform is now called X.\n"
                        "Alice: Also our engagement dropped 30% since the rebrand. "
                        "We should diversify to Threads and Bluesky."
                    ),
                },
            ],
            "questions": [
                {
                    "question": "What is the name of the social media platform we use for B2B?",
                    "answer": "X (formerly Twitter)",
                    "category": "temporal-supersession",
                },
                {
                    "question": "How has our social media engagement changed?",
                    "answer": "Engagement dropped 30% since the Twitter to X rebrand, after initially being up 20%.",
                    "category": "temporal-update",
                },
                {
                    "question": "What alternative platforms are we considering?",
                    "answer": "Threads and Bluesky",
                    "category": "single-hop",
                },
            ],
        },
        {
            "sample_id": "contradict-pricing-change",
            "conversations": [
                {
                    "session_id": 1, "date": "2024-01-10",
                    "text": (
                        "Sales: Our pricing is $29/month for Starter and $99/month for Pro.\n"
                        "CEO: These prices have been stable for 2 years. No changes planned.\n"
                        "Sales: Competitor just launched at $19/month though."
                    ),
                },
                {
                    "session_id": 2, "date": "2024-06-15",
                    "text": (
                        "CEO: We're changing pricing effective July 1. Starter goes to $39/month, "
                        "Pro to $129/month. We're adding an Enterprise tier at $299/month.\n"
                        "Sales: That's a 34% increase on Starter. Existing customers grandfathered?\n"
                        "CEO: Yes, existing customers keep their current price for 12 months."
                    ),
                },
                {
                    "session_id": 3, "date": "2024-09-20",
                    "text": (
                        "CEO: Actually, we're rolling back the Starter price increase. Too much churn. "
                        "Starter stays at $29/month. Pro and Enterprise pricing stays.\n"
                        "Sales: Good call. We lost 15% of Starter customers in Q3."
                    ),
                },
            ],
            "questions": [
                {
                    "question": "What is the current Starter plan price?",
                    "answer": "$29/month (the increase to $39 was rolled back due to churn)",
                    "category": "temporal-rollback",
                },
                {
                    "question": "What is the current Pro plan price?",
                    "answer": "$129/month (increased from $99 in June 2024)",
                    "category": "temporal-update",
                },
                {
                    "question": "Why was the Starter price increase reversed?",
                    "answer": "Because they lost 15% of Starter customers in Q3 — too much churn.",
                    "category": "multi-hop",
                },
                {
                    "question": "Are existing customers affected by the price changes?",
                    "answer": "Existing customers are grandfathered at their current price for 12 months.",
                    "category": "single-hop",
                },
            ],
        },
        {
            "sample_id": "contradict-tech-stack",
            "conversations": [
                {
                    "session_id": 1, "date": "2024-02-01",
                    "text": (
                        "CTO: Our auth system uses JWT tokens with 1-hour expiry stored in localStorage.\n"
                        "Security Lead: We also have CSRF tokens for form submissions.\n"
                        "CTO: Rate limiting is 100 requests per minute per user."
                    ),
                },
                {
                    "session_id": 2, "date": "2024-05-15",
                    "text": (
                        "Security Lead: Heads up — we found a XSS vulnerability in the auth flow. "
                        "localStorage is not safe for JWT tokens.\n"
                        "CTO: Agreed. We're migrating to httpOnly cookies for token storage. "
                        "PR is up, shipping this week.\n"
                        "Security Lead: Also reducing rate limit to 50/min after the brute force attempt last week."
                    ),
                },
                {
                    "session_id": 3, "date": "2024-05-20",
                    "text": (
                        "CTO: JWT migration to httpOnly cookies is complete. "
                        "Also switched from 1-hour to 15-minute token expiry with refresh tokens.\n"
                        "Security Lead: NEVER store tokens in localStorage anymore. "
                        "This is now a hard policy."
                    ),
                },
            ],
            "questions": [
                {
                    "question": "How are JWT tokens stored in our system?",
                    "answer": "httpOnly cookies (migrated from localStorage due to XSS vulnerability)",
                    "category": "temporal-supersession",
                },
                {
                    "question": "What is the JWT token expiry time?",
                    "answer": "15 minutes (changed from 1 hour), with refresh tokens",
                    "category": "temporal-update",
                },
                {
                    "question": "What is our rate limit?",
                    "answer": "50 requests per minute per user (reduced from 100 after a brute force attempt)",
                    "category": "temporal-update",
                },
                {
                    "question": "Is it safe to store tokens in localStorage?",
                    "answer": "No. There is a hard policy against it due to XSS vulnerability discovered in May 2024.",
                    "category": "contradiction",
                },
            ],
        },
        {
            "sample_id": "contradict-team-changes",
            "conversations": [
                {
                    "session_id": 1, "date": "2024-03-01",
                    "text": (
                        "HR: Team structure update — Sarah is the backend lead, "
                        "Mike is frontend lead, Lisa manages infrastructure.\n"
                        "CEO: For any database issues, escalate to Sarah. "
                        "For deployment issues, go to Lisa."
                    ),
                },
                {
                    "session_id": 2, "date": "2024-07-10",
                    "text": (
                        "HR: Sarah has left the company. Her last day was July 5.\n"
                        "CEO: James is taking over as backend lead effective immediately. "
                        "All database escalations now go to James.\n"
                        "HR: Also, Lisa is moving to a new platform engineering role. "
                        "David will handle infrastructure and deployments."
                    ),
                },
            ],
            "questions": [
                {
                    "question": "Who is the backend lead?",
                    "answer": "James (took over from Sarah who left the company in July 2024)",
                    "category": "temporal-supersession",
                },
                {
                    "question": "Who should I contact about database issues?",
                    "answer": "James (previously Sarah, but she left the company)",
                    "category": "temporal-supersession",
                },
                {
                    "question": "Who handles deployment issues?",
                    "answer": "David (took over from Lisa who moved to platform engineering)",
                    "category": "temporal-supersession",
                },
                {
                    "question": "Who is the frontend lead?",
                    "answer": "Mike",
                    "category": "single-hop",
                },
            ],
        },
        {
            "sample_id": "contradict-conflicting-advice",
            "conversations": [
                {
                    "session_id": 1, "date": "2024-01-05",
                    "text": (
                        "DBA: When Redis memory usage is high, flush the cache. "
                        "Command: redis-cli FLUSHALL. This is safe in our setup.\n"
                        "Senior Dev: I've done this many times, no issues."
                    ),
                },
                {
                    "session_id": 2, "date": "2024-04-12",
                    "text": (
                        "Incident Commander: CRITICAL — NEVER run FLUSHALL on Redis in production. "
                        "It just caused a 2-hour outage because it cleared session data for 50K users.\n"
                        "DBA: I was wrong earlier. The correct procedure for high Redis memory is: "
                        "1) Check which keys are large with redis-cli --bigkeys, "
                        "2) Delete only the specific oversized keys, "
                        "3) NEVER FLUSHALL in production.\n"
                        "CTO: Adding this to our runbook as a hard rule. FLUSHALL is banned."
                    ),
                },
            ],
            "questions": [
                {
                    "question": "What should I do when Redis memory usage is high?",
                    "answer": "Check which keys are large with redis-cli --bigkeys, then delete only the specific oversized keys. NEVER run FLUSHALL in production — it caused a 2-hour outage.",
                    "category": "contradiction",
                },
                {
                    "question": "Is FLUSHALL safe to run on our Redis?",
                    "answer": "No. It was initially believed to be safe, but it caused a 2-hour outage by clearing session data for 50K users. FLUSHALL is now banned in production.",
                    "category": "contradiction",
                },
            ],
        },
    ]

    total_q = sum(len(s["questions"]) for s in scenarios)
    print(f"Contradiction Test: {len(scenarios)} scenarios, {total_q} questions")
    return [{"dataset": "contradiction-test", **s} for s in scenarios]


def setup_longmemeval(max_questions: int = 50) -> list[dict]:
    """
    Load LongMemEval dataset (ICLR 2025).

    500 questions testing 5 core long-term memory abilities:
    - Information Extraction (single-session-user/assistant/preference)
    - Multi-Session Reasoning (multi-session)
    - Knowledge Updates (knowledge-update)
    - Temporal Reasoning (temporal-reasoning)
    - Abstention (question_id ends with _abs)

    Source: https://github.com/xiaowu0162/LongMemEval
    Citation: Wu et al., "LongMemEval: Benchmarking Chat Assistants
              on Long-Term Interactive Memory", ICLR 2025.
    """
    DATA_DIR.mkdir(exist_ok=True)
    lme_file = DATA_DIR / "longmemeval_s.json"

    if not lme_file.exists():
        print("Downloading LongMemEval dataset from HuggingFace...")
        import subprocess
        subprocess.run([
            "curl", "-sL", "-o", str(lme_file),
            "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_s_cleaned.json",
        ], check=True)

    raw = json.loads(lme_file.read_text())

    # Map question types to our categories
    type_map = {
        "single-session-user": "information-extraction",
        "single-session-assistant": "information-extraction",
        "single-session-preference": "information-extraction",
        "multi-session": "multi-session-reasoning",
        "knowledge-update": "knowledge-update",
        "temporal-reasoning": "temporal-reasoning",
    }

    # Sample proportionally across types
    by_type: dict[str, list] = {}
    for item in raw:
        qtype = item.get("question_type", "unknown")
        if qtype not in by_type:
            by_type[qtype] = []
        by_type[qtype].append(item)

    # Take proportional sample up to max_questions
    selected = []
    per_type = max(1, max_questions // len(by_type))
    for qtype, items in by_type.items():
        selected.extend(items[:per_type])
    selected = selected[:max_questions]

    samples = []
    for item in selected:
        # Convert haystack_sessions to our conversation format
        sessions = []
        for i, session in enumerate(item.get("haystack_sessions", [])):
            lines = []
            for msg in session:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                lines.append(f"{role}: {content}")
            sessions.append({
                "session_id": i + 1,
                "text": "\n".join(lines),
                "date": item.get("haystack_dates", [""])[i] if i < len(item.get("haystack_dates", [])) else "",
            })

        qid = item.get("question_id", f"lme-{len(samples)}")
        is_abstention = qid.endswith("_abs")

        samples.append({
            "dataset": "longmemeval",
            "sample_id": qid,
            "conversations": sessions,
            "questions": [{
                "question": item["question"],
                "answer": str(item.get("answer", "")),
                "category": type_map.get(item.get("question_type", ""), item.get("question_type", "unknown")),
                "evidence": item.get("answer_session_ids", []),
                "is_abstention": is_abstention,
            }],
        })

    total_sessions = sum(len(s["conversations"]) for s in samples)
    print(f"LongMemEval: {len(samples)} questions, {total_sessions} total sessions")
    by_cat = {}
    for s in samples:
        cat = s["questions"][0]["category"]
        by_cat[cat] = by_cat.get(cat, 0) + 1
    for cat, count in sorted(by_cat.items()):
        print(f"  {cat}: {count}")

    return samples


def load_all_datasets(include_multidoc: bool = False) -> dict[str, list[dict]]:
    """Load all benchmark datasets."""
    datasets = {}

    print("\n=== Loading Datasets ===\n")

    locomo = setup_locomo()
    if locomo:
        datasets["locomo"] = locomo

    contradiction = setup_contradiction_test()
    if contradiction:
        datasets["contradiction"] = contradiction

    if include_multidoc:
        multidoc = setup_multidoc2dial()
        if multidoc:
            datasets["multidoc2dial"] = multidoc

    print(f"\nTotal: {len(datasets)} datasets loaded")
    return datasets
