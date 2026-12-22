#!/usr/bin/env python3
"""
Demo script that feeds simulated team conversations into the learning engine,
then runs test questions to demonstrate retrieval quality.

Usage:
    python run_demo.py [--engine-url http://localhost:8002] [--team-id default]
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

DEMO_DATA = Path(__file__).parent / "demo_data.json"


async def run_demo(engine_url: str, team_id: str):
    data = json.loads(DEMO_DATA.read_text())

    async with httpx.AsyncClient(base_url=engine_url, timeout=120.0) as client:
        # Health check
        try:
            resp = await client.get("/health")
            resp.raise_for_status()
        except Exception as e:
            print(f"\n  ERROR: Cannot connect to learning engine at {engine_url}")
            print(f"  Make sure it's running: make dev\n")
            sys.exit(1)

        print("=" * 70)
        print("  RAPTOR Memory Demo — Self-Learning Knowledge Engine")
        print("=" * 70)

        # Phase 1: Feed conversations
        print("\n  PHASE 1: Learning from team conversations\n")

        for convo in data["conversations"]:
            content = "\n".join(convo["messages"])
            print(f"  Day {convo['day']:>2} | {convo['channel']:<15} | {len(convo['messages'])} messages ... ", end="", flush=True)

            start = time.time()
            resp = await client.post("/api/v1/learn", json={
                "team_id": team_id,
                "content": content,
                "source_type": "slack",
                "metadata": {"channel": convo["channel"], "day": convo["day"]},
            })
            elapsed = time.time() - start

            result = resp.json()
            if result.get("success"):
                status = result.get("result", {}).get("status", "ok")
                print(f"learned ({status}) [{elapsed:.1f}s]")
            else:
                print(f"FAILED: {result.get('error', 'unknown')}")

        # Phase 2: Check stats
        print("\n  PHASE 2: Knowledge base stats\n")

        resp = await client.get(f"/api/v1/knowledge/stats?team_id={team_id}")
        stats = resp.json().get("result", {})
        print(f"  Total knowledge nodes: {stats.get('total_nodes', '?')}")
        print(f"  Leaf nodes:            {stats.get('leaf_nodes', '?')}")
        print(f"  Summary nodes:         {stats.get('summary_nodes', '?')}")
        print(f"  Avg importance:        {stats.get('avg_importance', '?')}")

        # Phase 3: Test questions
        print("\n  PHASE 3: Answering questions from learned knowledge\n")
        print("-" * 70)

        results = []
        for i, q in enumerate(data["test_questions"], 1):
            print(f"\n  Q{i} [{q['reasoning_type']}]: {q['question']}")

            start = time.time()
            resp = await client.post("/api/v1/query", json={
                "team_id": team_id,
                "query": q["question"],
                "use_case": "chief_of_staff",
            })
            elapsed = time.time() - start

            result = resp.json()
            if result.get("success"):
                r = result["result"]
                answer = r.get("answer", "No answer")
                confidence = r.get("confidence", 0)
                sources = r.get("sources", [])

                print(f"  A:  {answer[:200]}{'...' if len(answer) > 200 else ''}")
                print(f"  Confidence: {confidence:.2f} | Sources: {len(sources)} | Time: {elapsed:.1f}s")

                # Check expected keywords
                answer_lower = answer.lower()
                found = [kw for kw in q["expected_keywords"] if kw.lower() in answer_lower]
                missing = [kw for kw in q["expected_keywords"] if kw.lower() not in answer_lower]
                hit_rate = len(found) / len(q["expected_keywords"]) if q["expected_keywords"] else 0

                results.append({
                    "question": q["question"],
                    "type": q["reasoning_type"],
                    "confidence": confidence,
                    "hit_rate": hit_rate,
                    "found_keywords": found,
                    "missing_keywords": missing,
                    "latency": elapsed,
                })

                if missing:
                    print(f"  Keywords found: {found}")
                    print(f"  Keywords missing: {missing}")
            else:
                print(f"  ERROR: {result.get('error', 'unknown')}")
                results.append({
                    "question": q["question"],
                    "type": q["reasoning_type"],
                    "confidence": 0,
                    "hit_rate": 0,
                    "latency": elapsed,
                })

        # Phase 4: Summary
        print("\n" + "=" * 70)
        print("  RESULTS SUMMARY")
        print("=" * 70)

        if results:
            avg_confidence = sum(r["confidence"] for r in results) / len(results)
            avg_hit_rate = sum(r["hit_rate"] for r in results) / len(results)
            avg_latency = sum(r["latency"] for r in results) / len(results)

            by_type = {}
            for r in results:
                t = r["type"]
                if t not in by_type:
                    by_type[t] = []
                by_type[t].append(r)

            print(f"\n  Overall:")
            print(f"    Avg confidence:     {avg_confidence:.2f}")
            print(f"    Avg keyword hit:    {avg_hit_rate:.0%}")
            print(f"    Avg latency:        {avg_latency:.1f}s")

            print(f"\n  By reasoning type:")
            for t, rs in sorted(by_type.items()):
                t_conf = sum(r["confidence"] for r in rs) / len(rs)
                t_hit = sum(r["hit_rate"] for r in rs) / len(rs)
                print(f"    {t:<15} conf={t_conf:.2f}  hit={t_hit:.0%}  (n={len(rs)})")

        print()


def main():
    parser = argparse.ArgumentParser(description="RAPTOR Memory Demo")
    parser.add_argument("--engine-url", default="http://localhost:8002")
    parser.add_argument("--team-id", default="default")
    args = parser.parse_args()
    asyncio.run(run_demo(args.engine_url, args.team_id))


if __name__ == "__main__":
    main()
