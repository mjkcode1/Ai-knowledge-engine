#!/usr/bin/env python3
"""
Semantic search over the knowledge base.

Usage: python scripts/search_knowledge.py "authentication" --limit 5
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Search the knowledge base")
    parser.add_argument("query", help="Search query")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    with httpx.Client(timeout=30.0) as client:
        response = client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/knowledge/search",
            params={
                "team_id": args.team_id,
                "q": args.query,
                "limit": args.limit,
            },
        )
        data = response.json()

    if not data.get("success"):
        print(f"Error: {data.get('error', 'Unknown error')}", file=sys.stderr)
        sys.exit(1)

    results = data.get("result", [])
    print(f"Found {len(results)} results for: {args.query}")
    print()

    for i, item in enumerate(results, 1):
        score = item.get("combined_score", item.get("score", 0))
        text = item.get("text", "")
        print(f"[{i}] (score: {score:.2f})")
        print(f"    {text[:200]}")
        print()


if __name__ == "__main__":
    main()
