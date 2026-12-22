#!/usr/bin/env python3
"""
Query the team's knowledge base.

Usage: python scripts/query_knowledge.py "What is our refund policy?"
       python scripts/query_knowledge.py --team-id <id> "query here"
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Query the knowledge base")
    parser.add_argument("query", help="The question to search for")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    parser.add_argument("--use-case", default="helpdesk")
    parser.add_argument("--max-results", type=int, default=5)
    args = parser.parse_args()

    with httpx.Client(timeout=30.0) as client:
        response = client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/query",
            json={
                "team_id": args.team_id,
                "query": args.query,
                "use_case": args.use_case,
                "max_results": args.max_results,
            },
        )
        data = response.json()

    if not data.get("success"):
        print(f"Error: {data.get('error', 'Unknown error')}", file=sys.stderr)
        sys.exit(1)

    result = data["result"]
    confidence = result.get("confidence", 0.0)
    sources = result.get("sources", [])

    print(f"Confidence: {confidence:.0%}")
    print(f"Sources found: {len(sources)}")
    print()

    for i, source in enumerate(sources, 1):
        score = source.get("score", 0)
        text = source.get("text", source.get("preview", ""))
        meta = source.get("metadata", {})
        knowledge_type = meta.get("knowledge_type", "unknown")
        entities = meta.get("entities_mentioned", [])
        created_at = meta.get("created_at", "")
        updated_at = meta.get("updated_at", "")
        source_type = meta.get("source_type") or meta.get("source", {}).get("source_type", "")

        date_info = ""
        if updated_at:
            date_info = f", updated: {updated_at[:10]}"
        elif created_at:
            date_info = f", learned: {created_at[:10]}"

        source_info = f", source: {source_type}" if source_type else ""

        print(f"[{i}] (score: {score:.2f}, type: {knowledge_type}{date_info}{source_info})")
        print(f"    {text}")
        if entities:
            print(f"    Entities: {', '.join(entities[:5])}")
        print()


if __name__ == "__main__":
    main()
