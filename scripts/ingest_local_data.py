#!/usr/bin/env python3
"""
Ingest all local data files into the knowledge base.

Handles: .md, .txt, .csv, .docx files
Chunks intelligently by content type.
"""

import os
import sys
import time

import httpx

LOCAL_DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "local_data")
LEARNING_ENGINE = "http://localhost:8002"
TEAM_ID = "00000000-0000-0000-0000-000000000002"


def read_file(path: str) -> str:
    """Read file content, handling different formats."""
    ext = os.path.splitext(path)[1].lower()

    if ext in (".md", ".txt", ""):
        with open(path, "r", errors="replace") as f:
            return f.read()

    if ext == ".csv":
        with open(path, "r", errors="replace") as f:
            lines = f.readlines()
        if len(lines) <= 1:
            return ""
        header = lines[0].strip()
        rows = [l.strip() for l in lines[1:] if l.strip()]
        if len(rows) > 50:
            rows = rows[:50]
        return f"CSV data ({len(rows)} rows):\nHeaders: {header}\n" + "\n".join(rows)

    if ext == ".docx":
        with open(path, "r", errors="replace") as f:
            return f.read()

    if ext == ".xlsx":
        return ""  # Skip binary files

    with open(path, "r", errors="replace") as f:
        return f.read()


def chunk_text(text: str, filename: str, max_tokens: int = 400) -> list:
    """Chunk text intelligently based on content."""
    if not text.strip():
        return []

    prefix = f"Source: {filename}\n\n"

    if len(text) < 1500:
        return [prefix + text]

    # Split by headers or double newlines
    import re
    sections = re.split(r"\n(?=##?\s)|(?:\n\n)", text)

    chunks = []
    current = prefix
    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(current) + len(section) > 2000 and len(current) > len(prefix):
            chunks.append(current)
            current = prefix
        current += section + "\n\n"

    if len(current) > len(prefix):
        chunks.append(current)

    return chunks


def ingest_chunk(content: str, source_type: str = "document", retries: int = 3) -> dict:
    """Send a chunk to the learning engine with retry."""
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=90.0) as client:
                resp = client.post(
                    f"{LEARNING_ENGINE}/api/v1/learn",
                    json={
                        "team_id": TEAM_ID,
                        "content": content[:3000],
                        "source_type": source_type,
                        "use_case": "chief_of_staff",
                    },
                )
                return resp.json().get("result", {})
        except Exception as e:
            if attempt < retries - 1:
                wait = 5 * (attempt + 1)
                print(f"    retry in {wait}s ({e})")
                time.sleep(wait)
            else:
                raise


def main():
    data_dir = os.path.abspath(LOCAL_DATA_DIR)
    if not os.path.isdir(data_dir):
        print(f"Directory not found: {data_dir}")
        sys.exit(1)

    files = sorted(os.listdir(data_dir))
    skip_ext = {".xlsx", ".xls", ".png", ".jpg", ".pdf"}

    total_files = 0
    total_chunks = 0
    total_accepted = 0
    total_errors = 0

    for filename in files:
        filepath = os.path.join(data_dir, filename)
        if not os.path.isfile(filepath):
            continue

        ext = os.path.splitext(filename)[1].lower()
        if ext in skip_ext:
            print(f"  SKIP {filename} (binary format)")
            continue

        print(f"\n{'='*60}")
        print(f"Processing: {filename}")

        try:
            text = read_file(filepath)
        except Exception as e:
            print(f"  ERROR reading: {e}")
            total_errors += 1
            continue

        if not text.strip() or len(text.strip()) < 30:
            print(f"  SKIP (too short: {len(text)} chars)")
            continue

        chunks = chunk_text(text, filename)
        print(f"  Chunks: {len(chunks)}")

        total_files += 1
        file_accepted = 0

        for i, chunk in enumerate(chunks):
            try:
                result = ingest_chunk(chunk)
                status = result.get("status", "?")
                conf = result.get("confidence", 0)

                if status in ("accepted", "merged"):
                    file_accepted += 1
                    total_accepted += 1
                    print(f"  ✓ chunk {i+1}/{len(chunks)} [{status}] conf={conf:.0%}")
                elif status == "duplicate":
                    print(f"  = chunk {i+1}/{len(chunks)} [duplicate]")
                elif status == "queued":
                    print(f"  ~ chunk {i+1}/{len(chunks)} [queued] conf={conf:.0%}")
                else:
                    print(f"  - chunk {i+1}/{len(chunks)} [{status}]")

                total_chunks += 1
            except Exception as e:
                print(f"  ✗ chunk {i+1} error: {e}")
                total_errors += 1

        print(f"  Result: {file_accepted}/{len(chunks)} accepted")

    print(f"\n{'='*60}")
    print(f"INGESTION COMPLETE")
    print(f"  Files processed: {total_files}")
    print(f"  Total chunks: {total_chunks}")
    print(f"  Accepted: {total_accepted}")
    print(f"  Errors: {total_errors}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
