from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Backend
    secret_key: str = "change-me"
    api_key: str = "change-me"

    # Whisper
    whisper_url: str = "http://whisper:8000"
    whisper_model: str = "Systran/faster-whisper-large-v3"

    # Ollama
    ollama_url: str = "http://ollama:11434"
    ollama_model: str = "llama3.1:8b"

    # PostgreSQL
    postgres_db: str = "omi"
    postgres_user: str = "omi"
    postgres_password: str = "changeme"
    postgres_host: str = "postgres"
    postgres_port: int = 5432

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # Qdrant
    qdrant_host: str = "qdrant"
    qdrant_port: int = 6333
    qdrant_api_key: str = ""
    qdrant_collection: str = "memories"

    # MinIO
    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "changeme123"
    minio_bucket_audio: str = "omi-audio"
    minio_bucket_profiles: str = "omi-profiles"
    minio_bucket_backups: str = "omi-backups"
    minio_secure: bool = False

    # Redis
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = "changeme"

    # Meilisearch
    meilisearch_url: str = "http://meilisearch:7700"
    meilisearch_key: str = "changeme"

    class Config:
        env_file = ".env"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
