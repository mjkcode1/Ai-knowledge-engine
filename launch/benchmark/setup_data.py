#!/usr/bin/env python3
"""
Download and prepare the LOCOMO dataset for benchmarking.
"""

import json
import subprocess
import sys
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
LOCOMO_REPO = "https://github.com/snap-research/locomo.git"


def setup():
    DATA_DIR.mkdir(exist_ok=True)

    locomo_file = DATA_DIR / "locomo10.json"
    if locomo_file.exists():
        print(f"Dataset already exists at {locomo_file}")
        data = json.loads(locomo_file.read_text())
        print(f"Loaded {len(data)} conversations")
        return

    print("Downloading LOCOMO dataset...")
    clone_dir = DATA_DIR / "locomo-repo"

    if not clone_dir.exists():
        subprocess.run(
            ["git", "clone", "--depth=1", LOCOMO_REPO, str(clone_dir)],
            check=True,
        )

    # Find the dataset file
    candidates = list(clone_dir.rglob("locomo10.json"))
    if not candidates:
        candidates = list(clone_dir.rglob("*.json"))
        print(f"locomo10.json not found. Available JSON files:")
        for c in candidates[:10]:
            print(f"  {c.relative_to(clone_dir)}")
        print("\nPlease copy the dataset file manually to:")
        print(f"  {locomo_file}")
        sys.exit(1)

    src = candidates[0]
    print(f"Found dataset at {src.relative_to(clone_dir)}")

    import shutil
    shutil.copy2(src, locomo_file)

    data = json.loads(locomo_file.read_text())
    print(f"Dataset ready: {len(data)} conversations")

    # Print dataset stats
    total_qa = 0
    categories = {}
    for conv in data:
        qas = conv.get("qa", [])
        total_qa += len(qas)
        for qa in qas:
            cat = qa.get("category", 0)
            categories[cat] = categories.get(cat, 0) + 1

    print(f"Total QA pairs: {total_qa}")
    print("By category:")
    cat_names = {1: "single-hop", 2: "temporal", 3: "multi-hop", 4: "commonsense", 5: "adversarial"}
    for cat in sorted(categories):
        print(f"  {cat} ({cat_names.get(cat, '?')}): {categories[cat]}")


if __name__ == "__main__":
    setup()
