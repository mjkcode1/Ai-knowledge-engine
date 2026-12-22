#!/usr/bin/env python3
"""Create a new Linear issue.

Usage:
    python create_issue.py --title "Fix bug" [--description "..."] [--priority 2]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from linear_client import create_issue


def main():
    parser = argparse.ArgumentParser(description="Create a Linear issue")
    parser.add_argument("--title", required=True, help="Issue title")
    parser.add_argument("--description", default="", help="Issue description")
    parser.add_argument("--team-id", help="Team ID (UUID)")
    parser.add_argument(
        "--priority",
        type=int,
        default=0,
        help="0=None, 1=Urgent, 2=High, 3=Medium, 4=Low",
    )
    parser.add_argument("--assignee-id", help="Assignee user ID")
    parser.add_argument("--labels", help="Comma-separated label IDs")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    try:
        label_ids = (
            [lbl.strip() for lbl in args.labels.split(",")] if args.labels else None
        )

        issue = create_issue(
            title=args.title,
            description=args.description,
            team_id=args.team_id,
            priority=args.priority,
            assignee_id=args.assignee_id,
            label_ids=label_ids,
        )

        if args.json:
            print(json.dumps(issue, indent=2))
        else:
            print(f"Created: {issue['identifier']} - {issue['title']}")
            print(f"URL: {issue['url']}")

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
