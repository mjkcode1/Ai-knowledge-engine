#!/usr/bin/env python3
"""
Generate a weekly learning report.

Usage: python scripts/weekly_report.py
       python scripts/weekly_report.py --team-id <id>
"""

import argparse
import json
import os
import sys

import httpx

LEARNING_ENGINE_URL = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
DEFAULT_TEAM_ID = os.environ.get("TEAM_ID", "00000000-0000-0000-0000-000000000002")


def main():
    parser = argparse.ArgumentParser(description="Generate weekly learning report")
    parser.add_argument("--team-id", default=DEFAULT_TEAM_ID)
    args = parser.parse_args()

    with httpx.Client(timeout=10.0) as client:
        report_resp = client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/report/weekly",
            params={"team_id": args.team_id},
        )
        report = report_resp.json().get("result", {})

        stats_resp = client.get(
            f"{LEARNING_ENGINE_URL}/api/v1/knowledge/stats",
            params={"team_id": args.team_id},
        )
        stats = stats_resp.json().get("result", {})

    print("=== Weekly Learning Report ===")
    print()
    print(f"Knowledge Base:")
    print(f"  Total nodes: {stats.get('total_nodes', 0)}")
    print(f"  Avg importance: {stats.get('avg_importance', 0):.2f}")
    print(f"  Last updated: {stats.get('last_updated', 'never')}")
    print()
    print(f"Activity this week:")
    print(f"  Questions answered: {report.get('questions_answered', 0)}")
    print(f"  Knowledge created: {report.get('knowledge_created', 0)}")
    print(f"  Corrections received: {report.get('corrections_received', 0)}")
    print(f"  Escalations: {report.get('escalations', 0)}")
    print(f"  Teachings approved: {report.get('teachings_approved', 0)}")
    print(f"  Teachings rejected: {report.get('teachings_rejected', 0)}")


if __name__ == "__main__":
    main()
