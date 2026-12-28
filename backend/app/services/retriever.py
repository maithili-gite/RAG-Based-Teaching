import logging
from typing import Optional

from app.database import get_db_connection
from app.services.embedder import generate_embedding

logger = logging.getLogger(__name__)


class VectorStoreError(Exception):
    """Raised when Supabase pgvector storage or retrieval fails."""


def store_video_chunks_in_pgvector(video_id: str, records: list[dict]) -> int:
    """
    Persist transcript chunks and their 384-dim FastEmbed vectors into
    Supabase PostgreSQL `video_chunks` table.
    """
    if not records:
        raise VectorStoreError("No chunk records provided to store in pgvector.")

    try:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM video_chunks WHERE video_id = %s", (video_id,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO video_chunks (
                        id, video_id, chunk_index, start_time, end_time, content, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            str(rec["chunk_id"]),
                            str(rec["video_id"]),
                            int(rec["chunk_index"]),
                            float(rec["start_time"]),
                            float(rec["end_time"]),
                            str(rec["text"]),
                            rec["embedding"],
                        )
                        for rec in records
                    ],
                )
            conn.commit()
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM video_chunks WHERE video_id = %s AND embedding IS NOT NULL",
                (video_id,),
            ).fetchone()
        return int(row["cnt"]) if row else 0
    except Exception as exc:
        raise VectorStoreError(f"Failed to store chunks in pgvector: {exc}") from exc


def delete_video_from_pgvector(video_id: str) -> None:
    """Remove all stored chunks for a video from `video_chunks`."""
    try:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM video_chunks WHERE video_id = %s", (video_id,))
            conn.commit()
    except Exception as exc:
        logger.warning("Failed to delete pgvector chunks for %s: %s", video_id, exc)


def search_similar_chunks(
    query: str,
    video_id: Optional[str] = None,
    top_k: int = 4,
) -> list[dict]:
    """
    Embed the query with FastEmbed and query Supabase `video_chunks` using
    pgvector cosine distance (`<=>`), filtered by `video_id` when provided.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        raise VectorStoreError("Search query cannot be empty.")

    query_vector = generate_embedding(clean_query)
    limit = max(1, top_k)

    try:
        with get_db_connection() as conn:
            if video_id:
                rows = conn.execute(
                    """
                    SELECT
                        id,
                        video_id,
                        chunk_index,
                        start_time,
                        end_time,
                        content,
                        (embedding <=> %s::vector) AS distance
                    FROM video_chunks
                    WHERE video_id = %s AND embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    (query_vector, video_id, query_vector, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT
                        id,
                        video_id,
                        chunk_index,
                        start_time,
                        end_time,
                        content,
                        (embedding <=> %s::vector) AS distance
                    FROM video_chunks
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    (query_vector, query_vector, limit),
                ).fetchall()
    except Exception as exc:
        raise VectorStoreError(f"pgvector similarity search failed: {exc}") from exc

    matches: list[dict] = []
    for row in rows:
        dist = float(row["distance"]) if row["distance"] is not None else 1.0
        matches.append(
            {
                "chunk_id": row["id"],
                "video_id": row["video_id"],
                "chunk_index": row["chunk_index"],
                "text": row["content"],
                "content": row["content"],
                "start_time": float(row["start_time"]),
                "end_time": float(row["end_time"]),
                "distance": round(dist, 4),
                "similarity_score": round(1.0 - dist, 4),
            }
        )

    return matches
