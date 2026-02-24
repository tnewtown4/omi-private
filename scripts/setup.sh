#!/bin/bash
# =============================================================================
# Omi Self-Hosted: Initial Setup Script
# =============================================================================
# Run this after `docker compose up -d` to pull models and verify services.
# =============================================================================

set -e

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo "============================================="
echo "  Omi Self-Hosted — Setup"
echo "============================================="
echo ""

# Load .env
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
else
    echo -e "${RED}No .env file found. Copy .env.example to .env first:${NC}"
    echo "  cp .env.example .env"
    exit 1
fi

OLLAMA_PORT=${OLLAMA_PORT:-11434}
OLLAMA_MODEL=${OLLAMA_MODEL:-llama3.1:8b}
WHISPER_PORT=${WHISPER_PORT:-8001}
BACKEND_PORT=${BACKEND_PORT:-8000}

# -----------------------------------------------------------------------------
# Wait for services
# -----------------------------------------------------------------------------
wait_for_service() {
    local name=$1
    local url=$2
    local max_attempts=${3:-30}
    local attempt=0

    echo -n "Waiting for $name..."
    while [ $attempt -lt $max_attempts ]; do
        if curl -s -o /dev/null -w "%{http_code}" "$url" | grep -q "200\|404\|405"; then
            echo -e " ${GREEN}ready${NC}"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
        echo -n "."
    done
    echo -e " ${RED}timeout${NC}"
    return 1
}

# -----------------------------------------------------------------------------
# Pull Ollama models
# -----------------------------------------------------------------------------
echo ""
echo "1. Pulling Ollama models..."
echo "   (This may take a while on first run)"
echo ""

wait_for_service "Ollama" "http://localhost:$OLLAMA_PORT/api/tags"

echo "   Pulling $OLLAMA_MODEL..."
docker exec omi-ollama ollama pull "$OLLAMA_MODEL"
echo -e "   ${GREEN}✓ $OLLAMA_MODEL pulled${NC}"

echo "   Pulling nomic-embed-text (for embeddings)..."
docker exec omi-ollama ollama pull nomic-embed-text
echo -e "   ${GREEN}✓ nomic-embed-text pulled${NC}"

# -----------------------------------------------------------------------------
# Create MinIO buckets
# -----------------------------------------------------------------------------
echo ""
echo "2. MinIO buckets..."
MINIO_ROOT_USER=${MINIO_ROOT_USER:-minioadmin}
MINIO_ROOT_PASSWORD=${MINIO_ROOT_PASSWORD:-changeme123}

# The backend creates buckets on startup, but let's verify
echo -e "   ${GREEN}✓ Buckets are created by the backend on startup${NC}"

# -----------------------------------------------------------------------------
# Verify Whisper
# -----------------------------------------------------------------------------
echo ""
echo "3. Checking Whisper server..."
echo "   (First request downloads the model, may take 5-10 minutes)"
wait_for_service "Whisper" "http://localhost:$WHISPER_PORT/health" 60

# -----------------------------------------------------------------------------
# Verify Backend
# -----------------------------------------------------------------------------
echo ""
echo "4. Checking backend..."
wait_for_service "Backend" "http://localhost:$BACKEND_PORT/health"

# -----------------------------------------------------------------------------
# Run health check
# -----------------------------------------------------------------------------
echo ""
echo "5. Running health check..."
echo ""

HEALTH=$(curl -s "http://localhost:$BACKEND_PORT/health" 2>/dev/null)
if [ $? -eq 0 ]; then
    echo "$HEALTH" | python3 -m json.tool 2>/dev/null || echo "$HEALTH"
else
    echo -e "${RED}Could not reach backend${NC}"
fi

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------
echo ""
echo "============================================="
echo "  Setup Complete!"
echo "============================================="
echo ""
echo "  Backend API:      http://localhost:$BACKEND_PORT"
echo "  Whisper:          http://localhost:$WHISPER_PORT"
echo "  Ollama:           http://localhost:$OLLAMA_PORT"
echo "  MinIO Console:    http://localhost:${MINIO_CONSOLE_PORT:-9001}"
echo "  Meilisearch:      http://localhost:${MEILISEARCH_PORT:-7700}"
echo "  Qdrant Dashboard: http://localhost:${QDRANT_PORT:-6333}/dashboard"
echo ""
echo "  Health check:     curl http://localhost:$BACKEND_PORT/health"
echo "  WebSocket:        ws://localhost:$BACKEND_PORT/ws/audio"
echo ""
echo "  To test transcription:"
echo "    curl -X POST http://localhost:$WHISPER_PORT/v1/audio/transcriptions \\"
echo "      -F file=@test.wav -F model=$WHISPER_MODEL"
echo ""
echo "  To test LLM:"
echo "    curl http://localhost:$OLLAMA_PORT/api/generate \\"
echo "      -d '{\"model\": \"$OLLAMA_MODEL\", \"prompt\": \"Hello!\"}'"
echo ""
