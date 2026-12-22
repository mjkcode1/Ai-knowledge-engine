#!/usr/bin/env python3
"""
Ingest a URL into the knowledge base.

Usage: python scripts/ingest_url.py "https://docs.example.com/guide"
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Ingest a URL into the knowledge base")
    parser.add_argument("url", help="The URL to ingest")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    parser.add_argument("--use-case", default="helpdesk")
    args = parser.parse_args()

    with httpx.Client(timeout=120.0) as client:
        response = client.post(
            f"{LEARNING_ENGINE_URL}/api/v1/ingest/url",
            json={
                "team_id": args.team_id,
                "url": args.url,
                "use_case": args.use_case,
            },
        )
        data = response.json()

    if not data.get("success"):
        print(f"Error: {data.get('error', 'Unknown error')}", file=sys.stderr)
        sys.exit(1)

    result = data["result"]
    print(f"Status: {result.get('status')}")
    print(f"Chunks: {result.get('chunks', 0)}")
    print(f"Accepted: {result.get('accepted', 0)}")


if __name__ == "__main__":
    main()
