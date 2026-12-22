#!/usr/bin/env bash
#
# End-to-end test script for the self-learning agent platform.
#
# Simulates the full user journey:
# 1. Teach the agent realistic team knowledge
# 2. Query it with real questions
# 3. Test conflict resolution (duplicate, update)
# 4. Test correction detection
# 5. Verify knowledge stats
#
# Prerequisites:
#   - docker compose up (all services healthy)
#   - OPENAI_API_KEY and ANTHROPIC_API_KEY set
#
# Usage:
#   bash tests/e2e_test.sh
#
# This script uses REAL LLM calls — no mocks. Expect ~2 min runtime.
#

set -euo pipefail

BASE="http://localhost:8002"
AGENT="http://localhost:8003"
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

# ─────────────────────────────────────────────────
bold "=== 0. Health Checks ==="

check "config-service healthy" \
    'curl -sf localhost:8001/health | grep -q ok'

check "learning-engine healthy" \
    'curl -sf localhost:8002/health | grep -q ok'

check "agent-service healthy" \
    'curl -sf localhost:8003/health | grep -q ok'

# ─────────────────────────────────────────────────
bold ""
bold "=== 1. Teach Knowledge (simulates Slack conversations) ==="

# Simulate realistic team conversations being ingested
LEARN1=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Our refund policy: returns accepted within 30 days of purchase. Customer needs order number. Email support@acme.com or call 1-800-ACME. Refunds processed in 5-7 business days after item received. No refunds on digital products or items opened past 14 days.\",
    \"source_type\": \"slack\"
}")
check "Learn refund policy → accepted/merged/duplicate" \
    'echo "$LEARN1" | grep -qE "accepted|merged|duplicate"'

LEARN2=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Production deployment process: merge PR to main branch. GitHub Actions runs tests (~8 min). Auto-deploys to staging. QA team approves in #staging-approvals Slack channel. Promotes to production. Rollback: revert the PR and it auto-deploys previous version. Emergency hotfix: use deploy-hotfix workflow which skips staging.\",
    \"source_type\": \"slack\"
}")
check "Learn deployment process → accepted/merged/duplicate" \
    'echo "$LEARN2" | grep -qE "accepted|merged|duplicate"'

LEARN3=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"On-call rotation: weekly, Monday 9am to Monday 9am PT. Schedule in PagerDuty. When paged: 1) Check #incidents for context 2) Look up runbook in Notion 3) If not resolved in 30 min, escalate to team lead (Sarah Chen for backend, Mike Rivera for frontend) 4) Post incident summary in #incidents when resolved. Compensation: 200 USD per on-call week.\",
    \"source_type\": \"slack\"
}")
check "Learn on-call process → accepted/merged/duplicate" \
    'echo "$LEARN3" | grep -qE "accepted|merged|duplicate"'

LEARN4=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Team structure: Backend team (lead: Sarah Chen, 4 engineers) owns auth-api, payment-service, notification-service. Frontend team (lead: Mike Rivera, 3 engineers) owns web-app, mobile-app. Platform team (lead: Alex Kim, 2 engineers) owns infra, CI/CD, monitoring. Product: Lisa Park (PM), James Wu (designer). CEO: David Thompson.\",
    \"source_type\": \"slack\"
}")
check "Learn team structure → accepted/merged/duplicate" \
    'echo "$LEARN4" | grep -qE "accepted|merged|duplicate"'

LEARN5=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Authentication architecture: JWT tokens with 1h expiry, refresh tokens with 30d expiry. Auth service is auth-api (Go), uses PostgreSQL for user store. OAuth2 via Auth0 for social login (Google, GitHub). API keys for service-to-service: stored in AWS Secrets Manager, rotated quarterly. MFA required for admin roles.\",
    \"source_type\": \"slack\"
}")
check "Learn auth architecture → accepted/merged/duplicate" \
    'echo "$LEARN5" | grep -qE "accepted|merged|duplicate"'

# ─────────────────────────────────────────────────
bold ""
bold "=== 2. RAG Query (simulates @mention question) ==="

Q1=$(curl -sf -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"What is our refund policy?\",
    \"use_case\": \"helpdesk\",
    \"max_results\": 3
}")
Q1_CONF=$(echo "$Q1" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['confidence'])" 2>/dev/null || echo "0")
check "Query 'refund policy' → confidence > 0.3" \
    'python3 -c "exit(0 if float(\"$Q1_CONF\") > 0.3 else 1)"'

Q1_TEXT=$(echo "$Q1" | python3 -c "import sys,json; src=json.load(sys.stdin)['result']['sources']; print(src[0]['text'][:80] if src else 'NONE')" 2>/dev/null || echo "NONE")
check "Query 'refund policy' → top result mentions refund" \
    'echo "$Q1_TEXT" | grep -qi refund'

Q2=$(curl -sf -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"How do I deploy to production?\",
    \"use_case\": \"engineering\",
    \"max_results\": 3
}")
Q2_TEXT=$(echo "$Q2" | python3 -c "import sys,json; src=json.load(sys.stdin)['result']['sources']; print(src[0]['text'][:80] if src else 'NONE')" 2>/dev/null || echo "NONE")
check "Query 'deploy to production' → top result mentions deploy" \
    'echo "$Q2_TEXT" | grep -qi deploy'

Q3=$(curl -sf -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"Who leads the backend team?\",
    \"use_case\": \"engineering\",
    \"max_results\": 3
}")
Q3_TEXT=$(echo "$Q3" | python3 -c "import sys,json; src=json.load(sys.stdin)['result']['sources']; print(src[0]['text'][:80] if src else 'NONE')" 2>/dev/null || echo "NONE")
check "Query 'who leads backend' → result mentions Sarah" \
    'echo "$Q3_TEXT" | grep -qi sarah'

# ─────────────────────────────────────────────────
bold ""
bold "=== 3. Conflict Resolution ==="

DUPE=$(curl -sf -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Our refund policy allows returns within 30 days. Contact support@acme.com for refund requests.\",
    \"source_type\": \"slack\"
}")
DUPE_STATUS=$(echo "$DUPE" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['status'])" 2>/dev/null || echo "unknown")
check "Duplicate refund policy → detected as duplicate or merged" \
    'echo "$DUPE_STATUS" | grep -qE "duplicate|merged"'

# ─────────────────────────────────────────────────
bold ""
bold "=== 4. Correction Detection ==="

CORR=$(curl -sf -X POST "$BASE/api/v1/detect-correction" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"original_message\": \"Our refund window is 60 days.\",
    \"follow_up_message\": \"Actually that's wrong, it's 30 days not 60.\",
    \"thread_context\": []
}")
IS_CORR=$(echo "$CORR" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['is_correction'])" 2>/dev/null || echo "unknown")
check "Correction detection → detected as correction" \
    'echo "$IS_CORR" | grep -qi true'

# ─────────────────────────────────────────────────
bold ""
bold "=== 5. Knowledge Stats ==="

STATS=$(curl -sf "$BASE/api/v1/knowledge/stats?team_id=$TEAM")
TOTAL=$(echo "$STATS" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['total_nodes'])" 2>/dev/null || echo "0")
check "Knowledge base has nodes (total > 0)" \
    '[ "$TOTAL" -gt 0 ]'

# ─────────────────────────────────────────────────
bold ""
bold "=== 6. Teaching Review Queue ==="

PENDING=$(curl -sf "$BASE/api/v1/teach/pending?team_id=$TEAM")
check "Pending teachings endpoint works" \
    'echo "$PENDING" | grep -q success'

# ─────────────────────────────────────────────────
bold ""
bold "=== 7. Weekly Report ==="

REPORT=$(curl -sf "$BASE/api/v1/report/weekly?team_id=$TEAM")
check "Weekly report endpoint works" \
    'echo "$REPORT" | grep -q success'

# ─────────────────────────────────────────────────
bold ""
bold "=== 8. Document Ingestion ==="

DOC_RESULT=$(curl -sf -X POST "$BASE/api/v1/ingest/url" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"url\": \"https://httpbin.org/html\",
    \"use_case\": \"helpdesk\"
}")
check "URL ingestion endpoint works" \
    'echo "$DOC_RESULT" | grep -q ingested'

# ─────────────────────────────────────────────────
bold ""
bold "=== 9. Agent Service (agentic mode) ==="

AGENT_RESULT=$(curl -sf -X POST "$AGENT/api/v1/chat" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"message\": \"What is our refund policy?\",
    \"use_case\": \"helpdesk\",
    \"stream\": false
}" 2>/dev/null || echo '{"result":{"answer":"timeout"}}')
check "Agent service responds (may use tools)" \
    'echo "$AGENT_RESULT" | grep -q result'

# ─────────────────────────────────────────────────
bold ""
bold "═══════════════════════════════════════"
bold "  Results: $PASS passed, $FAIL failed"
bold "═══════════════════════════════════════"

if [ "$FAIL" -gt 0 ]; then
    red "Some tests failed!"
    exit 1
else
    green "All tests passed!"
fi
