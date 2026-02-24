#!/bin/bash
# =============================================================================
# Omi Self-Hosted: Test Script
# =============================================================================
# Quick smoke test for all services.
# =============================================================================

set -e

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

BACKEND_PORT=${BACKEND_PORT:-8000}
WHISPER_PORT=${WHISPER_PORT:-8001}
OLLAMA_PORT=${OLLAMA_PORT:-11434}
OLLAMA_MODEL=${OLLAMA_MODEL:-llama3.1:8b}
API_KEY=${API_KEY:-your-personal-api-key-here}

pass() { echo -e "  ${GREEN}✓ $1${NC}"; }
fail() { echo -e "  ${RED}✗ $1${NC}"; }

echo "============================================="
echo "  Omi Self-Hosted — Service Tests"
echo "============================================="

# 1. Backend health
echo ""
echo "1. Backend health check"
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$BACKEND_PORT/health")
[ "$STATUS" = "200" ] && pass "Backend is running" || fail "Backend returned $STATUS"

# 2. PostgreSQL (via backend)
echo ""
echo "2. PostgreSQL"
PG=$(curl -s "http://localhost:$BACKEND_PORT/health" | python3 -c "import sys,json; print(json.load(sys.stdin)['services']['postgres'])" 2>/dev/null)
[ "$PG" = "ok" ] && pass "PostgreSQL connected" || fail "PostgreSQL: $PG"

# 3. Redis (via backend)
echo ""
echo "3. Redis"
RD=$(curl -s "http://localhost:$BACKEND_PORT/health" | python3 -c "import sys,json; print(json.load(sys.stdin)['services']['redis'])" 2>/dev/null)
[ "$RD" = "ok" ] && pass "Redis connected" || fail "Redis: $RD"

# 4. Whisper
echo ""
echo "4. Whisper (Faster Whisper)"
WH=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$WHISPER_PORT/health" 2>/dev/null)
[ "$WH" = "200" ] && pass "Whisper server running" || fail "Whisper returned $WH"

# 5. Ollama
echo ""
echo "5. Ollama"
OL=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$OLLAMA_PORT/api/tags" 2>/dev/null)
[ "$OL" = "200" ] && pass "Ollama running" || fail "Ollama returned $OL"

# Check if model is available
MODELS=$(curl -s "http://localhost:$OLLAMA_PORT/api/tags" | python3 -c "import sys,json; [print(m['name']) for m in json.load(sys.stdin).get('models',[])]" 2>/dev/null)
echo "$MODELS" | grep -q "$OLLAMA_MODEL" && pass "Model $OLLAMA_MODEL available" || fail "Model $OLLAMA_MODEL not found"
echo "$MODELS" | grep -q "nomic-embed-text" && pass "Embedding model available" || fail "nomic-embed-text not found"

# 6. Qdrant
echo ""
echo "6. Qdrant"
QD=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:${QDRANT_PORT:-6333}/collections" 2>/dev/null)
[ "$QD" = "200" ] && pass "Qdrant running" || fail "Qdrant returned $QD"

# 7. MinIO
echo ""
echo "7. MinIO"
MN=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:${MINIO_PORT:-9000}/minio/health/live" 2>/dev/null)
[ "$MN" = "200" ] && pass "MinIO running" || fail "MinIO returned $MN"

# 8. Meilisearch
echo ""
echo "8. Meilisearch"
MS=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:${MEILISEARCH_PORT:-7700}/health" 2>/dev/null)
[ "$MS" = "200" ] && pass "Meilisearch running" || fail "Meilisearch returned $MS"

# 9. API test: list conversations
echo ""
echo "9. API: List conversations"
API=$(curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer $API_KEY" "http://localhost:$BACKEND_PORT/v1/conversations" 2>/dev/null)
[ "$API" = "200" ] && pass "Conversations endpoint works" || fail "Conversations returned $API"

# 10. API test: list memories
echo ""
echo "10. API: List memories"
MEM=$(curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer $API_KEY" "http://localhost:$BACKEND_PORT/v1/memories" 2>/dev/null)
[ "$MEM" = "200" ] && pass "Memories endpoint works" || fail "Memories returned $MEM"

# 11. LLM test: quick generation
echo ""
echo "11. LLM: Quick generation test"
LLM_RESP=$(curl -s "http://localhost:$OLLAMA_PORT/api/generate" \
    -d "{\"model\": \"$OLLAMA_MODEL\", \"prompt\": \"Say hello in one word.\", \"stream\": false}" 2>/dev/null)
LLM_TEXT=$(echo "$LLM_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('response','')[:50])" 2>/dev/null)
[ -n "$LLM_TEXT" ] && pass "LLM responded: $LLM_TEXT" || fail "LLM no response"

echo ""
echo "============================================="
echo "  Tests complete"
echo "============================================="
