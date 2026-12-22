#!/usr/bin/env python3
"""
Simulate the Slack @mention flow end-to-end.

Posts results to a real Slack channel so you can see them.

Usage:
    python tests/slack_simulation.py --channel C0A43KS7UV9
    python tests/slack_simulation.py --channel C0A43KS7UV9 --question "How do I deploy?"
"""

import argparse
import json
import os
import time

import httpx

LEARNING_ENGINE = os.environ.get("LEARNING_ENGINE_URL", "http://localhost:8002")
BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
if not BOT_TOKEN:
    print("ERROR: Set SLACK_BOT_TOKEN environment variable")
    sys.exit(1)
TEAM_ID = "00000000-0000-0000-0000-000000000002"

QUESTIONS = [
    "What is our refund policy?",
    "How do I deploy to production?",
    "Who should I escalate backend issues to?",
    "What authentication system do we use?",
    "Who is on the platform team?",
]


def slack_post(channel: str, text: str, thread_ts: str = None) -> dict:
    with httpx.Client(timeout=10.0) as client:
        payload = {"channel": channel, "text": text}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        resp = client.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {BOT_TOKEN}"},
            json=payload,
        )
        return resp.json()


def slack_update(channel: str, ts: str, text: str, blocks: list = None) -> dict:
    with httpx.Client(timeout=10.0) as client:
        payload = {"channel": channel, "ts": ts, "text": text}
        if blocks:
            payload["blocks"] = blocks
        resp = client.post(
            "https://slack.com/api/chat.update",
            headers={"Authorization": f"Bearer {BOT_TOKEN}"},
            json=payload,
        )
        return resp.json()


def query_knowledge(question: str, use_case: str = "helpdesk") -> dict:
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{LEARNING_ENGINE}/api/v1/query",
            json={
                "team_id": TEAM_ID,
                "query": question,
                "use_case": use_case,
                "max_results": 3,
            },
        )
        return resp.json()


def confidence_emoji(conf: float) -> str:
    if conf >= 0.5:
        return ":large_green_circle:"
    elif conf >= 0.3:
        return ":large_yellow_circle:"
    return ":red_circle:"


def simulate_mention(channel: str, question: str, use_case: str = "helpdesk"):
    """Simulate the full @mention → RAG → answer → Slack update flow."""
    print(f"\n{'='*60}")
    print(f"Question: {question}")
    print(f"{'='*60}")

    # Step 1: Post "Thinking..." to Slack
    thinking = slack_post(channel, ":hourglass_flowing_sand: Thinking...")
    if not thinking.get("ok"):
        print(f"ERROR posting to Slack: {thinking.get('error')}")
        return
    msg_ts = thinking["ts"]
    print(f"  Posted thinking message (ts: {msg_ts})")

    # Step 2: Query learning-engine
    print(f"  Querying knowledge base...")
    result = query_knowledge(question, use_case)
    rag = result.get("result", {})
    confidence = rag.get("confidence", 0.0)
    sources = rag.get("sources", [])
    print(f"  Confidence: {confidence:.0%}, Sources: {len(sources)}")

    # Step 3: Build answer
    if sources and confidence > 0.2:
        answer_parts = []
        for i, src in enumerate(sources[:3], 1):
            text = src.get("text", src.get("preview", ""))
            score = src.get("score", 0)
            if score > 0.25:
                answer_parts.append(f"*[{i}]* _(relevance: {score:.0%})_\n{text}")

        answer = "\n\n".join(answer_parts)
        if not answer:
            answer = "I found some results but they weren't relevant enough. Try rephrasing or teach me!"
    else:
        answer = (
            "I don't have enough knowledge about this topic yet. "
            "You can teach me by saying something like: "
            "'Hey, here's how X works: ...'"
        )

    # Step 4: Update Slack message with answer
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": answer[:3000]}},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"{confidence_emoji(confidence)} Confidence: {confidence:.0%} | Sources: {len(sources)}",
                }
            ],
        },
    ]

    update = slack_update(channel, msg_ts, answer[:3000], blocks)
    if update.get("ok"):
        print(f"  Updated message with answer")
    else:
        print(f"  ERROR updating: {update.get('error')}")

    # Print answer for terminal
    print(f"\n  ANSWER ({confidence:.0%} confidence):")
    for line in answer.split("\n")[:10]:
        print(f"    {line}")

    return {"question": question, "confidence": confidence, "sources": len(sources)}


def main():
    parser = argparse.ArgumentParser(description="Simulate Slack @mention flow")
    parser.add_argument("--channel", required=True, help="Slack channel ID")
    parser.add_argument("--question", default=None, help="Single question to ask")
    parser.add_argument("--use-case", default="helpdesk")
    parser.add_argument("--all", action="store_true", help="Ask all test questions")
    args = parser.parse_args()

    if args.question:
        questions = [args.question]
    elif args.all:
        questions = QUESTIONS
    else:
        questions = QUESTIONS[:3]

    # Post header
    slack_post(args.channel, ":test_tube: *E2E Test Run* — Simulating @mention flow")

    results = []
    for q in questions:
        r = simulate_mention(args.channel, q, args.use_case)
        if r:
            results.append(r)
        time.sleep(1)

    # Summary
    print(f"\n{'='*60}")
    print(f"SUMMARY: {len(results)} questions tested")
    for r in results:
        emoji = "✓" if r["confidence"] > 0.3 else "✗"
        print(f"  {emoji} {r['question'][:50]} → {r['confidence']:.0%}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
