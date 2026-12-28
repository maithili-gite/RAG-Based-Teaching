import logging
from contextlib import contextmanager
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from app.config import settings

logger = logging.getLogger(__name__)

ACTIVE_PROCESSING_STATUSES = (
    "Extracting audio",
    "Transcribing",
    "Preprocessing",
    "Generating embeddings",
    "Indexing",
)


class DatabaseConfigError(RuntimeError):
    """Raised when SUPABASE_DB_URL is missing or invalid."""


def _require_db_url() -> str:
    db_url = (settings.supabase_db_url or "").strip()
    if not db_url:
        raise DatabaseConfigError(
            "SUPABASE_DB_URL is not configured. Set it in your environment variables."
        )
    return db_url


@contextmanager
def get_db_connection() -> Iterator[psycopg.Connection]:
    """Yield a psycopg connection with dict_row factory and pgvector registered."""
    db_url = _require_db_url()
    conn = psycopg.connect(db_url, row_factory=dict_row, connect_timeout=15)
    try:
        try:
            register_vector(conn)
        except Exception:
            pass
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """
    Initialize PostgreSQL + pgvector tables and indexes in Supabase,
    migrate user_id columns if needed, and recover interrupted background jobs.
    """
    if not (settings.supabase_db_url or "").strip():
        logger.warning(
            "SUPABASE_DB_URL is not set; skipping database schema initialization."
        )
        return

    with get_db_connection() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        conn.commit()
        register_vector(conn)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_users_email
            ON users (email);
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                filename TEXT NOT NULL,
                video_url TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Uploaded',
                duration DOUBLE PRECISION,
                transcript_json JSONB,
                error_message TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            ALTER TABLE videos
            ADD COLUMN IF NOT EXISTS user_id TEXT REFERENCES users(id) ON DELETE CASCADE;
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_videos_created_at
            ON videos (created_at DESC);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_videos_user_id
            ON videos (user_id, created_at DESC);
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS video_chunks (
                id TEXT PRIMARY KEY,
                video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL,
                start_time DOUBLE PRECISION NOT NULL,
                end_time DOUBLE PRECISION NOT NULL,
                content TEXT NOT NULL,
                embedding vector(384),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_video_chunks_video_id
            ON video_chunks (video_id, chunk_index);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_video_chunks_embedding_hnsw
            ON video_chunks USING hnsw (embedding vector_cosine_ops);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_video_chunks_fts
            ON video_chunks USING gin (to_tsvector('english', content));
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_history (
                id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
                video_id TEXT REFERENCES videos(id) ON DELETE CASCADE,
                mode TEXT NOT NULL DEFAULT 'video',
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sources_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            ALTER TABLE chat_history
            ADD COLUMN IF NOT EXISTS user_id TEXT REFERENCES users(id) ON DELETE CASCADE;
            """
        )
        conn.execute(
            """
            ALTER TABLE chat_history
            ADD COLUMN IF NOT EXISTS metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb;
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_chat_history_video_mode
            ON chat_history (video_id, mode, created_at);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_chat_history_user_video
            ON chat_history (user_id, video_id, mode, created_at);
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_references (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                video_id TEXT REFERENCES videos(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                extracted_text TEXT NOT NULL DEFAULT '',
                image_base64 TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_chat_references_user_video
            ON chat_references (user_id, video_id, created_at DESC);
            """
        )

        conn.execute(
            """
            UPDATE videos
            SET status = 'Failed',
                error_message = 'Processing was interrupted before completion. Click Retry Processing to resume.'
            WHERE status = ANY(%s);
            """,
            (list(ACTIVE_PROCESSING_STATUSES),),
        )
        conn.commit()
    logger.info("Supabase PostgreSQL + pgvector database initialized.")
