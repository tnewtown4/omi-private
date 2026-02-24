# Omi Self-Hosted Backend

A fully self-hosted backend for the [Omi](https://omi.me) AI wearable. **Zero third-party dependencies** — all audio processing, transcription, LLM inference, and data storage runs on your own infrastructure.

## Architecture

```
Omi Device → (BLE) → Flutter App → (WebSocket) → Your Server
                                                      │
                                    ┌─────────────────┼─────────────────┐
                                    │                 │                 │
                              Faster Whisper      Ollama          PostgreSQL
                              (speech-to-text)   (LLM)          (database)
                                    │                 │                 │
                                    │            Qdrant            MinIO
                                    │          (vectors)        (audio files)
                                    │                                  │
                                  Redis                         Meilisearch
                                 (cache)                         (search)
```

## Services

| Service | Purpose | Port | GPU |
|---------|---------|------|-----|
| Backend (FastAPI) | API & WebSocket server | 8000 | No |
| Faster Whisper | Speech-to-text | 8001 | **Yes** |
| Ollama | LLM (summaries, chat, embeddings) | 11434 | **Yes** |
| PostgreSQL | Database | 5432 | No |
| Qdrant | Vector search (memories) | 6333 | No |
| MinIO | Object storage (audio files) | 9000/9001 | No |
| Redis | Cache & sessions | 6379 | No |
| Meilisearch | Full-text search | 7700 | No |

## Prerequisites

- Docker & Docker Compose
- NVIDIA GPU with CUDA support
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)
- At least 24GB VRAM (for Whisper + LLM)
- 32GB+ RAM
- 100GB+ disk space (models + data)

### Install NVIDIA Container Toolkit

```bash
# Add repo
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
  sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list

# Install
sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit

# Configure Docker
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker

# Verify
docker run --rm --gpus all nvidia/cuda:12.0-base nvidia-smi
```

## Quick Start

```bash
# 1. Clone and configure
cp .env.example .env
# Edit .env — at minimum change all passwords and set API_KEY

# 2. Start all services
docker compose up -d

# 3. Pull models and verify (takes a while on first run)
bash scripts/setup.sh

# 4. Run tests
bash scripts/test.sh
```

## API Endpoints

### Health Check
```bash
curl http://localhost:8000/health
```

### List Conversations
```bash
curl -H "Authorization: Bearer YOUR_API_KEY" http://localhost:8000/v1/conversations
```

### Get Conversation
```bash
curl -H "Authorization: Bearer YOUR_API_KEY" http://localhost:8000/v1/conversations/{id}
```

### Search Memories (semantic)
```bash
curl -H "Authorization: Bearer YOUR_API_KEY" "http://localhost:8000/v1/memories/search?q=meeting+about+budget"
```

### Chat with History
```bash
curl -X POST -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"message": "What did I discuss yesterday?"}' \
  http://localhost:8000/v1/chat
```

### WebSocket Audio Stream
```
ws://localhost:8000/ws/audio
```
Send raw audio bytes. On disconnect, the server processes the full conversation.

## Connecting the Omi App

1. Fork the [Omi Flutter app](https://github.com/BasedHardware/omi)
2. In `.dev.env`, set:
   ```
   API_BASE_URL=https://your-server-domain/
   ```
3. Replace Firebase Auth with API key auth
4. Build and deploy to your device

## Service UIs

- **MinIO Console**: http://localhost:9001 (manage audio files)
- **Qdrant Dashboard**: http://localhost:6333/dashboard (browse vectors)
- **Meilisearch**: http://localhost:7700 (search index)

## Backups

```bash
# PostgreSQL
docker exec omi-postgres pg_dump -U omi omi > backup-$(date +%Y%m%d).sql

# MinIO (using mc client)
docker run --rm --network omi-self-hosted_omi-network \
  minio/mc alias set local http://minio:9000 minioadmin changeme123 && \
  mc mirror local/omi-audio ./backup-audio/

# Qdrant
curl -X POST "http://localhost:6333/collections/memories/snapshots"
```

## Models

### Whisper (Speech-to-Text)
- `Systran/faster-whisper-large-v3` — best quality (~3GB VRAM)
- `Systran/faster-whisper-large-v3-turbo` — faster, slightly lower quality (~2GB VRAM)
- `Systran/faster-whisper-medium` — lighter option (~1.5GB VRAM)

### LLM (via Ollama)
- `llama3.1:8b` — good balance of speed and quality (~5GB VRAM)
- `qwen2.5:7b` — strong alternative (~5GB VRAM)
- `qwen2.5:32b` — higher quality, needs more VRAM (~20GB)
- `nomic-embed-text` — embedding model for vector search (~300MB VRAM)

## Troubleshooting

**GPU not detected**: Ensure `nvidia-container-toolkit` is installed and Docker is restarted.

**Whisper slow on first request**: The model downloads on first use. Subsequent requests are fast.

**Out of VRAM**: Use smaller models. Whisper medium + Llama 8B fits in ~8GB.

**Backend can't connect to services**: Ensure all containers are on the `omi-network`. Check with `docker compose logs`.
