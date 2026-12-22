#!/usr/bin/env python3
"""Search for pages in Notion.

Usage:
    python search.py --query "onboarding" [--max-results 10]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from notion_client import search_pages


def main():
    parser = argparse.ArgumentParser(description="Search for pages in Notion")
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument(
        "--max-results", type=int, default=10, help="Maximum results (default: 10)"
    )
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    try:
        pages = search_pages(query=args.query, max_results=args.max_results)

        if args.json:
            print(
                json.dumps(
                    {"query": args.query, "total": len(pages), "pages": pages},
                    indent=2,
                )
            )
        else:
            print(f"\nFound {len(pages)} page(s) for query: {args.query}\n")

            for i, page in enumerate(pages, 1):
                print(f"{i}. {page['title']}")
                print(f"   ID: {page['id']}")
                if page.get("url"):
                    print(f"   URL: {page['url']}")
                if page.get("last_edited"):
                    print(f"   Last Edited: {page['last_edited']}")
                print()

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
