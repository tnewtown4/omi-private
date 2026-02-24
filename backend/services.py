"""
Service clients for all self-hosted dependencies.
Each client wraps the connection to its respective service.
"""

import httpx
import io
from minio import Minio
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from redis.asyncio import Redis
import meilisearch
from openai import AsyncOpenAI
from config import get_settings

settings = get_settings()


# =============================================================================
# Whisper (Speech-to-Text)
# =============================================================================
class WhisperService:
    """Faster Whisper server — OpenAI-compatible API."""

    def __init__(self):
        self.base_url = settings.whisper_url

    async def transcribe(self, audio_bytes: bytes, language: str = None) -> dict:
        """Transcribe audio bytes. Returns OpenAI-compatible response."""
        async with httpx.AsyncClient(timeout=120.0) as client:
            files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
            data = {"model": settings.whisper_model, "response_format": "verbose_json"}
            if language:
                data["language"] = language

            response = await client.post(
                f"{self.base_url}/v1/audio/transcriptions",
                files=files,
                data=data,
            )
            response.raise_for_status()
            return response.json()


# =============================================================================
# Ollama (LLM — OpenAI-compatible)
# =============================================================================
class LLMService:
    """Ollama via OpenAI-compatible client."""

    def __init__(self):
        self.client = AsyncOpenAI(
            base_url=f"{settings.ollama_url}/v1",
            api_key="ollama",  # Ollama doesn't need a key but the client requires one
        )
        self.model = settings.ollama_model

    async def chat(self, messages: list[dict], temperature: float = 0.7) -> str:
        """Send chat completion request."""
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return response.choices[0].message.content

    async def summarize_conversation(self, transcript: str) -> dict:
        """Generate summary, action items, and key topics from a transcript."""
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a conversation analyst. Given a transcript, produce a JSON response with:\n"
                    '- "summary": a concise 2-3 sentence summary\n'
                    '- "action_items": array of action items extracted\n'
                    '- "key_topics": array of key topics discussed\n'
                    '- "memories": array of facts worth remembering about the speakers\n'
                    "Respond ONLY with valid JSON, no markdown."
                ),
            },
            {"role": "user", "content": f"Transcript:\n\n{transcript}"},
        ]
        result = await self.chat(messages, temperature=0.3)
        import json
        try:
            return json.loads(result.strip().removeprefix("```json").removesuffix("```").strip())
        except json.JSONDecodeError:
            return {"summary": result, "action_items": [], "key_topics": [], "memories": []}

    async def embed(self, text: str) -> list[float]:
        """Get embedding vector for text."""
        response = await self.client.embeddings.create(
            model="nomic-embed-text",
            input=text,
        )
        return response.data[0].embedding


# =============================================================================
# MinIO (Object Storage)
# =============================================================================
class StorageService:
    """MinIO S3-compatible object storage."""

    def __init__(self):
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=settings.minio_secure,
        )
        self._ensure_buckets()

    def _ensure_buckets(self):
        for bucket in [
            settings.minio_bucket_audio,
            settings.minio_bucket_profiles,
            settings.minio_bucket_backups,
        ]:
            if not self.client.bucket_exists(bucket):
                self.client.make_bucket(bucket)

    def upload_audio(self, object_name: str, data: bytes, content_type: str = "audio/opus") -> str:
        self.client.put_object(
            settings.minio_bucket_audio,
            object_name,
            io.BytesIO(data),
            len(data),
            content_type=content_type,
        )
        return f"{settings.minio_bucket_audio}/{object_name}"

    def get_audio(self, object_name: str) -> bytes:
        response = self.client.get_object(settings.minio_bucket_audio, object_name)
        return response.read()


# =============================================================================
# Qdrant (Vector Database)
# =============================================================================
class VectorService:
    """Qdrant vector database for semantic memory search."""

    EMBEDDING_DIM = 768  # nomic-embed-text dimension

    def __init__(self):
        self.client = QdrantClient(
            host=settings.qdrant_host,
            port=settings.qdrant_port,
            api_key=settings.qdrant_api_key or None,
        )
        self.collection = settings.qdrant_collection
        self._ensure_collection()

    def _ensure_collection(self):
        collections = [c.name for c in self.client.get_collections().collections]
        if self.collection not in collections:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(
                    size=self.EMBEDDING_DIM,
                    distance=Distance.COSINE,
                ),
            )

    def upsert(self, point_id: str, vector: list[float], payload: dict):
        self.client.upsert(
            collection_name=self.collection,
            points=[PointStruct(id=point_id, vector=vector, payload=payload)],
        )

    def search(self, vector: list[float], limit: int = 10) -> list:
        return self.client.query_points(
            collection_name=self.collection,
            query=vector,
            limit=limit,
        ).points


# =============================================================================
# Redis (Cache)
# =============================================================================
def get_redis() -> Redis:
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password,
        decode_responses=True,
    )


# =============================================================================
# Meilisearch (Search)
# =============================================================================
def get_search_client() -> meilisearch.Client:
    return meilisearch.Client(settings.meilisearch_url, settings.meilisearch_key)
