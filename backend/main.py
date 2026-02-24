"""
Omi Self-Hosted Backend
=======================
Minimal FastAPI backend for the Omi wearable.
Handles audio ingestion, transcription, LLM processing, and memory storage.
"""

import json
import uuid
import logging
from datetime import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from database import get_db
from services import WhisperService, LLMService, StorageService, VectorService, get_redis

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()


# =============================================================================
# Lifespan: initialize services on startup
# =============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Omi self-hosted backend...")
    app.state.whisper = WhisperService()
    app.state.llm = LLMService()
    app.state.storage = StorageService()
    app.state.vectors = VectorService()
    app.state.redis = get_redis()
    logger.info("All services initialized.")
    yield
    await app.state.redis.close()
    logger.info("Backend shut down.")


app = FastAPI(
    title="Omi Self-Hosted Backend",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Auth
# =============================================================================
async def verify_api_key(authorization: str = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing API key")
    key = authorization.replace("Bearer ", "")
    if key != settings.api_key:
        raise HTTPException(status_code=403, detail="Invalid API key")
    return key


# =============================================================================
# Health Check
# =============================================================================
@app.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    checks = {}

    # Postgres
    try:
        await db.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as e:
        checks["postgres"] = f"error: {e}"

    # Redis
    try:
        await app.state.redis.ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"error: {e}"

    # Whisper
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{settings.whisper_url}/health")
            checks["whisper"] = "ok" if r.status_code == 200 else f"status: {r.status_code}"
    except Exception as e:
        checks["whisper"] = f"error: {e}"

    # Ollama
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{settings.ollama_url}/api/tags")
            checks["ollama"] = "ok" if r.status_code == 200 else f"status: {r.status_code}"
    except Exception as e:
        checks["ollama"] = f"error: {e}"

    all_ok = all(v == "ok" for v in checks.values())
    return {"status": "healthy" if all_ok else "degraded", "services": checks}


# =============================================================================
# WebSocket: Audio Streaming & Transcription
# =============================================================================
@app.websocket("/ws/audio")
async def audio_websocket(websocket: WebSocket, db: AsyncSession = Depends(get_db)):
    """
    WebSocket endpoint for real-time audio streaming.
    The Omi app sends audio chunks; we accumulate, transcribe, and respond.
    """
    await websocket.accept()
    logger.info("Audio WebSocket connected")

    audio_buffer = bytearray()
    conversation_id = str(uuid.uuid4())
    started_at = datetime.utcnow()

    try:
        while True:
            data = await websocket.receive_bytes()
            audio_buffer.extend(data)

            # Send keepalive acknowledgment
            await websocket.send_json({"type": "ack", "bytes_received": len(audio_buffer)})

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected. Buffer size: {len(audio_buffer)} bytes")

        if len(audio_buffer) < 1000:
            logger.info("Audio too short, skipping processing")
            return

        # Process the accumulated audio
        try:
            await process_conversation(
                conversation_id=conversation_id,
                audio_bytes=bytes(audio_buffer),
                started_at=started_at,
                db=db,
            )
        except Exception as e:
            logger.error(f"Error processing conversation: {e}")


async def process_conversation(
    conversation_id: str,
    audio_bytes: bytes,
    started_at: datetime,
    db: AsyncSession,
):
    """Full pipeline: store audio → transcribe → summarize → extract memories."""
    logger.info(f"Processing conversation {conversation_id}")

    # 1. Store audio in MinIO
    audio_path = f"{conversation_id}.opus"
    app.state.storage.upload_audio(audio_path, audio_bytes)
    logger.info(f"Audio stored: {audio_path}")

    # 2. Transcribe with Whisper
    transcript_result = await app.state.whisper.transcribe(audio_bytes)
    transcript_text = transcript_result.get("text", "")
    segments = transcript_result.get("segments", [])
    logger.info(f"Transcription complete: {len(transcript_text)} chars, {len(segments)} segments")

    if not transcript_text.strip():
        logger.info("Empty transcript, skipping")
        return

    # 3. Summarize with LLM
    analysis = await app.state.llm.summarize_conversation(transcript_text)
    logger.info(f"Analysis complete: {analysis.get('summary', '')[:100]}...")

    # 4. Store conversation in PostgreSQL
    await db.execute(
        text("""
            INSERT INTO conversations (id, user_id, title, status, started_at, finished_at,
                                       transcript, summary, action_items, key_topics, audio_path)
            SELECT :id, u.id, :title, 'completed', :started_at, :finished_at,
                   :transcript, :summary, :action_items, :key_topics, :audio_path
            FROM users u LIMIT 1
        """),
        {
            "id": conversation_id,
            "title": analysis.get("summary", "Untitled")[:100],
            "started_at": started_at,
            "finished_at": datetime.utcnow(),
            "transcript": transcript_text,
            "summary": analysis.get("summary", ""),
            "action_items": json.dumps(analysis.get("action_items", [])),
            "key_topics": json.dumps(analysis.get("key_topics", [])),
            "audio_path": audio_path,
        },
    )
    await db.commit()

    # 5. Store segments
    for i, seg in enumerate(segments):
        await db.execute(
            text("""
                INSERT INTO conversation_segments (conversation_id, text, start_time, end_time,
                                                    confidence, segment_index)
                VALUES (:conv_id, :text, :start, :end, :confidence, :idx)
            """),
            {
                "conv_id": conversation_id,
                "text": seg.get("text", ""),
                "start": seg.get("start", 0),
                "end": seg.get("end", 0),
                "confidence": seg.get("avg_logprob", 0),
                "idx": i,
            },
        )
    await db.commit()

    # 6. Extract and store memories in Qdrant
    memories = analysis.get("memories", [])
    for memory_text in memories:
        memory_id = str(uuid.uuid4())
        try:
            embedding = await app.state.llm.embed(memory_text)
            app.state.vectors.upsert(
                point_id=memory_id,
                vector=embedding,
                payload={
                    "text": memory_text,
                    "conversation_id": conversation_id,
                    "created_at": datetime.utcnow().isoformat(),
                },
            )

            await db.execute(
                text("""
                    INSERT INTO memories (id, user_id, conversation_id, content, embedding_id)
                    SELECT :id, u.id, :conv_id, :content, :embedding_id
                    FROM users u LIMIT 1
                """),
                {
                    "id": memory_id,
                    "conv_id": conversation_id,
                    "content": memory_text,
                    "embedding_id": memory_id,
                },
            )
        except Exception as e:
            logger.error(f"Error storing memory: {e}")
    await db.commit()

    logger.info(f"Conversation {conversation_id} fully processed. {len(memories)} memories stored.")


# =============================================================================
# REST API: Conversations
# =============================================================================
class ConversationResponse(BaseModel):
    id: str
    title: str | None
    summary: str | None
    transcript: str | None
    action_items: list
    key_topics: list
    started_at: str | None
    finished_at: str | None


@app.get("/v1/conversations")
async def list_conversations(
    limit: int = 20,
    offset: int = 0,
    _: str = Depends(verify_api_key),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        text("""
            SELECT id, title, summary, action_items, key_topics, started_at, finished_at
            FROM conversations
            WHERE status = 'completed'
            ORDER BY created_at DESC
            LIMIT :limit OFFSET :offset
        """),
        {"limit": limit, "offset": offset},
    )
    rows = result.fetchall()
    return [
        {
            "id": str(r.id),
            "title": r.title,
            "summary": r.summary,
            "action_items": r.action_items or [],
            "key_topics": r.key_topics or [],
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in rows
    ]


@app.get("/v1/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    _: str = Depends(verify_api_key),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        text("SELECT * FROM conversations WHERE id = :id"),
        {"id": conversation_id},
    )
    row = result.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {
        "id": str(row.id),
        "title": row.title,
        "summary": row.summary,
        "transcript": row.transcript,
        "action_items": row.action_items or [],
        "key_topics": row.key_topics or [],
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


# =============================================================================
# REST API: Memories
# =============================================================================
@app.get("/v1/memories")
async def list_memories(
    limit: int = 50,
    _: str = Depends(verify_api_key),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        text("SELECT id, content, category, created_at FROM memories ORDER BY created_at DESC LIMIT :limit"),
        {"limit": limit},
    )
    return [
        {"id": str(r.id), "content": r.content, "category": r.category, "created_at": r.created_at.isoformat()}
        for r in result.fetchall()
    ]


@app.get("/v1/memories/search")
async def search_memories(
    q: str,
    limit: int = 10,
    _: str = Depends(verify_api_key),
):
    """Semantic search over memories using Qdrant."""
    embedding = await app.state.llm.embed(q)
    results = app.state.vectors.search(embedding, limit=limit)
    return [
        {"id": r.id, "text": r.payload.get("text"), "score": r.score, "conversation_id": r.payload.get("conversation_id")}
        for r in results
    ]


# =============================================================================
# REST API: Transcribe (one-off file upload)
# =============================================================================
@app.post("/v1/transcribe")
async def transcribe_audio(
    _: str = Depends(verify_api_key),
):
    """Direct transcription endpoint for testing."""
    from fastapi import UploadFile, File
    # This would accept a file upload — simplified for now
    return {"message": "Use WebSocket endpoint /ws/audio for real-time transcription"}


# =============================================================================
# REST API: Chat (query your conversations with LLM)
# =============================================================================
class ChatRequest(BaseModel):
    message: str


@app.post("/v1/chat")
async def chat(
    request: ChatRequest,
    _: str = Depends(verify_api_key),
    db: AsyncSession = Depends(get_db),
):
    """Chat with your conversation history using semantic search + LLM."""
    # Find relevant memories
    embedding = await app.state.llm.embed(request.message)
    memory_results = app.state.vectors.search(embedding, limit=5)
    context = "\n".join([r.payload.get("text", "") for r in memory_results])

    # Find recent conversations
    result = await db.execute(
        text("SELECT summary FROM conversations WHERE status = 'completed' ORDER BY created_at DESC LIMIT 5")
    )
    recent_summaries = "\n".join([r.summary for r in result.fetchall() if r.summary])

    messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant with access to the user's conversation history. "
                "Use the following context to answer their question.\n\n"
                f"Relevant memories:\n{context}\n\n"
                f"Recent conversation summaries:\n{recent_summaries}"
            ),
        },
        {"role": "user", "content": request.message},
    ]

    response = await app.state.llm.chat(messages)
    return {"response": response}
