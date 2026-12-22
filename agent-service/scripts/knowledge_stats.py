#!/usr/bin/env python3
"""
Get knowledge base statistics.

Usage: python scripts/knowledge_stats.py
       python scripts/knowledge_stats.py --team-id <id>
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Get knowledge base stats")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    args = parser.parse_args()

    with httpx.Client(timeout=10.0) as client:
        response = client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/knowledge/stats",
            params={"team_id": args.team_id},
        )
        data = response.json()

    if not data.get("success"):
        print(f"Error: {data.get('error', 'Unknown error')}", file=sys.stderr)
        sys.exit(1)

    result = data["result"]
    print(f"Total knowledge nodes: {result.get('total_nodes', 0)}")
    print(f"  Leaf nodes: {result.get('leaf_nodes', 0)}")
    print(f"  Summary nodes: {result.get('summary_nodes', 0)}")
    print(f"  Avg importance: {result.get('avg_importance', 0):.2f}")
    if result.get("last_updated"):
        print(f"  Last updated: {result['last_updated']}")


if __name__ == "__main__":
    main()
