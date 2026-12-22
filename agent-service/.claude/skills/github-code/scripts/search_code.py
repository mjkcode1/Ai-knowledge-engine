#!/usr/bin/env python3
"""Search code in a GitHub repository.

Usage:
    python search_code.py --query "authentication" [--repo owner/repo]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from github_client import search_code


def main():
    parser = argparse.ArgumentParser(description="Search code in a GitHub repo")
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument("--repo", help="Limit to specific repo (OWNER/REPO)")
    parser.add_argument("--limit", type=int, default=20, help="Max results (default: 20)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    try:
        result = search_code(args.query, repo=args.repo, per_page=args.limit)

        total = result.get("total_count", 0)
        items = result.get("items", [])

        if args.json:
            output = {
                "query": args.query,
                "repo": args.repo,
                "total_count": total,
                "returned": len(items),
                "results": [
                    {
                        "repo": item.get("repository", {}).get("full_name", ""),
                        "path": item.get("path", ""),
                        "url": item.get("html_url", ""),
                    }
                    for item in items
                ],
            }
            print(json.dumps(output, indent=2))
        else:
            print(f"Found {total} results (showing {len(items)}):\n")
            for item in items:
                repo_name = item.get("repository", {}).get("full_name", "")
                file_path = item.get("path", "")
                url = item.get("html_url", "")
                print(f"  {repo_name}/{file_path}")
                print(f"    {url}")

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
