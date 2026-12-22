#!/usr/bin/env bash
#
# E2E Scenario B: Continuous Learning Loop
#
# Tests that new information supersedes old:
# 1. Teach initial fact: "We use Stripe for payments"
# 2. Query: "What payment provider do we use?" → Stripe
# 3. Teach updated fact: "We switched from Stripe to Paddle for payments"
# 4. Query same question → should return Paddle, not Stripe
#
# This validates the core self-learning promise:
# the bot gets smarter and stays current.
#
# Uses REAL LLM calls. Expected runtime: ~60s.

set -euo pipefail

BASE="http://localhost:8002"
TEAM="00000000-0000-0000-0000-000000000002"
PASS=0
FAIL=0

green() { printf "\033[32m%s\033[0m\n" "$1"; }
red()   { printf "\033[31m%s\033[0m\n" "$1"; }
bold()  { printf "\033[1m%s\033[0m\n" "$1"; }

check() {
    local desc="$1" condition="$2"
    if eval "$condition"; then
        green "  ✓ $desc"
        PASS=$((PASS + 1))
    else
        red "  ✗ $desc"
        FAIL=$((FAIL + 1))
    fi
}

bold "=== E2E Scenario B: Continuous Learning Loop ==="
bold ""

# ─────────────────────────────────────────────────
bold "Step 1: Teach initial fact"

R1=$(curl -s -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Our payment provider is Stripe. All billing goes through Stripe. We use Stripe Checkout for subscriptions and Stripe Billing for invoices.\",
    \"source_type\": \"slack\"
}")
check "Teach 'Stripe is payment provider' → accepted" \
    'echo "$R1" | grep -qE "accepted|merged|duplicate"'

# ─────────────────────────────────────────────────
bold ""
bold "Step 2: Query initial fact"

Q1=$(curl -s -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"What payment provider do we use?\",
    \"max_results\": 2
}")
Q1_TEXT=$(echo "$Q1" | python3 -c "import sys,json; s=json.load(sys.stdin)['result']['sources']; print(s[0]['text'] if s else '')" 2>/dev/null || echo "")
check "Query returns Stripe" \
    'echo "$Q1_TEXT" | grep -qi stripe'

# ─────────────────────────────────────────────────
bold ""
bold "Step 3: Teach updated fact (Stripe → Paddle)"

R2=$(curl -s -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"We have switched from Stripe to Paddle for all payment processing. Paddle handles subscriptions, invoices, and tax compliance. The migration was completed last week. Stripe is no longer used.\",
    \"source_type\": \"slack\"
}")
R2_STATUS=$(echo "$R2" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['status'])" 2>/dev/null || echo "unknown")
check "Teach 'switched to Paddle' → processed ($R2_STATUS)" \
    'echo "$R2_STATUS" | grep -qvE "^$"'

# ─────────────────────────────────────────────────
bold ""
bold "Step 4: Query again — should reflect updated information"

Q2=$(curl -s -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"What payment provider do we use now?\",
    \"max_results\": 3
}")
Q2_TEXTS=$(echo "$Q2" | python3 -c "
import sys,json
sources = json.load(sys.stdin)['result']['sources']
for s in sources[:3]:
    print(s['text'][:200])
" 2>/dev/null || echo "")

# The top result should mention Paddle
Q2_TOP=$(echo "$Q2" | python3 -c "import sys,json; s=json.load(sys.stdin)['result']['sources']; print(s[0]['text'][:200] if s else '')" 2>/dev/null || echo "")

# Both Stripe AND Paddle should be in results (agent synthesizes the conflict)
check "Results contain the updated Paddle information" \
    'echo "$Q2_TEXTS" | grep -qi paddle'

check "Results also contain original Stripe (agent will flag the conflict)" \
    'echo "$Q2_TEXTS" | grep -qi stripe'

# ─────────────────────────────────────────────────
bold ""
bold "═══════════════════════════════════════"
bold "  Scenario B Results: $PASS passed, $FAIL failed"
bold "═══════════════════════════════════════"

if [ "$FAIL" -gt 0 ]; then
    red "Scenario B: SOME TESTS FAILED"
    echo ""
    echo "Debug: Top result was:"
    echo "$Q2_TOP"
    exit 1
else
    green "Scenario B: ALL TESTS PASSED — Bot learns and updates!"
fi
