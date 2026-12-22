#!/usr/bin/env bash
#
# E2E Scenario C: Correction Flow
#
# Tests that corrections are detected and learned:
# 1. Query: bot gives an answer
# 2. User corrects: "Actually that's wrong, it should be X"
# 3. System detects the correction
# 4. Correction is learned
# 5. Re-query: bot now gives the corrected answer
#
# Uses REAL LLM calls. Expected runtime: ~30s.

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

bold "=== E2E Scenario C: Correction Flow ==="
bold ""

# ─────────────────────────────────────────────────
bold "Step 1: Detect a correction"

CORR=$(curl -s -X POST "$BASE/api/v1/detect-correction" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"original_message\": \"Our standard support hours are Monday to Friday 8am to 5pm.\",
    \"follow_up_message\": \"Actually that's not right anymore. We switched to 24/7 support last month. The on-call team covers nights and weekends.\",
    \"thread_context\": []
}")
IS_CORR=$(echo "$CORR" | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',{}).get('is_correction',False))" 2>/dev/null || echo "error")
CORR_TEXT=$(echo "$CORR" | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',{}).get('correction_text',''))" 2>/dev/null || echo "")
check "Correction detected (is_correction=true)" \
    'echo "$IS_CORR" | grep -qi true'

bold ""
bold "Step 2: Detect a NON-correction (casual chat)"

NON_CORR=$(curl -s -X POST "$BASE/api/v1/detect-correction" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"original_message\": \"The deployment should be done by 3pm today.\",
    \"follow_up_message\": \"Sounds good, thanks for the update!\",
    \"thread_context\": []
}")
IS_NON_CORR=$(echo "$NON_CORR" | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',{}).get('is_correction',True))" 2>/dev/null || echo "error")
check "Non-correction NOT flagged (is_correction=false)" \
    'echo "$IS_NON_CORR" | grep -qi false'

bold ""
bold "Step 3: Teach the correction"

TEACH=$(curl -s -X POST "$BASE/api/v1/learn" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"content\": \"Support hours: 24/7. The on-call team covers nights and weekends. We switched from Monday-Friday 8am-5pm to 24/7 coverage last month.\",
    \"source_type\": \"correction\"
}")
TEACH_STATUS=$(echo "$TEACH" | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',{}).get('status',''))" 2>/dev/null || echo "unknown")
check "Correction processed ($TEACH_STATUS)" \
    'echo "$TEACH_STATUS" | grep -qE "accepted|merged|duplicate|queued"'

bold ""
bold "Step 4: Query — should reflect corrected information"

Q=$(curl -s -X POST "$BASE/api/v1/query" -H "Content-Type: application/json" -d "{
    \"team_id\": \"$TEAM\",
    \"query\": \"What are our support hours?\",
    \"max_results\": 2
}")
Q_TEXT=$(echo "$Q" | python3 -c "import sys,json; s=json.load(sys.stdin)['result']['sources']; print(s[0]['text'][:200] if s else '')" 2>/dev/null || echo "")
check "Query returns corrected info (24/7)" \
    'echo "$Q_TEXT" | grep -qi "24"'

# ─────────────────────────────────────────────────
bold ""
bold "═══════════════════════════════════════"
bold "  Scenario C Results: $PASS passed, $FAIL failed"
bold "═══════════════════════════════════════"

if [ "$FAIL" -gt 0 ]; then
    red "Scenario C: SOME TESTS FAILED"
    exit 1
else
    green "Scenario C: ALL TESTS PASSED — Corrections detected and learned!"
fi
