#!/usr/bin/env python3
"""
Teach the agent new knowledge.

Usage: python scripts/teach_knowledge.py "Our deploy process uses GitHub Actions..."
       python scripts/teach_knowledge.py --source "engineering_docs" "content here"
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Teach the agent new knowledge")
    parser.add_argument("content", help="The knowledge to teach")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    parser.add_argument("--source-type", default="manual")
    parser.add_argument("--source", default=None, help="Source URL or reference")
    args = parser.parse_args()

    with httpx.Client(timeout=60.0) as client:
        response = client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/learn",
            json={
                "team_id": args.team_id,
                "content": args.content,
                "source_type": args.source_type,
            },
        )
        data = response.json()

    if not data.get("success"):
        print(f"Error: {data.get('error', 'Unknown error')}", file=sys.stderr)
        sys.exit(1)

    result = data["result"]
    print(f"Status: {result.get('status')}")
    print(f"Confidence: {result.get('confidence', 0):.0%}")
    if result.get("node_id"):
        print(f"Node ID: {result['node_id']}")
    if result.get("message"):
        print(f"Message: {result['message']}")


if __name__ == "__main__":
    main()
