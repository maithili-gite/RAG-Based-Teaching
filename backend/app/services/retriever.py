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
    user_id: Optional[str] = None,
    top_k: int = 5,
) -> list[dict]:
    """
    Hybrid search combining FastEmbed + Supabase pgvector cosine similarity (`<=>`)
    with PostgreSQL full-text search (`tsvector` + `websearch_to_tsquery`),
    strictly scoped to `video_id` and/or `user_id`.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        raise VectorStoreError("Search query cannot be empty.")

    query_vector = generate_embedding(clean_query)
    limit = max(1, top_k)
    candidate_limit = max(15, limit * 3)

    where_clauses = ["vc.embedding IS NOT NULL"]
    vec_params_tail: list = []

    if video_id:
        where_clauses.append("vc.video_id = %s")
        vec_params_tail.append(video_id)
    if user_id:
        where_clauses.append("v.user_id = %s")
        vec_params_tail.append(user_id)

    where_sql = " AND ".join(where_clauses)

    try:
        with get_db_connection() as conn:
            vec_rows = conn.execute(
                f"""
                SELECT
                    vc.id,
                    vc.video_id,
                    vc.chunk_index,
                    vc.start_time,
                    vc.end_time,
                    vc.content,
                    (vc.embedding <=> %s::vector) AS distance
                FROM video_chunks vc
                JOIN videos v ON v.id = vc.video_id
                WHERE {where_sql}
                ORDER BY vc.embedding <=> %s::vector ASC
                LIMIT %s
                """,
                [query_vector, *vec_params_tail, query_vector, candidate_limit],
            ).fetchall()

            fts_scores: dict[str, float] = {}
            try:
                fts_where = [
                    "to_tsvector('english', vc.content) @@ websearch_to_tsquery('english', %s)"
                ]
                fts_params: list = [clean_query, clean_query]
                if video_id:
                    fts_where.append("vc.video_id = %s")
                    fts_params.append(video_id)
                if user_id:
                    fts_where.append("v.user_id = %s")
                    fts_params.append(user_id)
                fts_params.append(candidate_limit)

                fts_rows = conn.execute(
                    f"""
                    SELECT
                        vc.id,
                        ts_rank_cd(
                            to_tsvector('english', vc.content),
                            websearch_to_tsquery('english', %s)
                        ) AS kw_rank
                    FROM video_chunks vc
                    JOIN videos v ON v.id = vc.video_id
                    WHERE {' AND '.join(fts_where)}
                    ORDER BY kw_rank DESC
                    LIMIT %s
                    """,
                    fts_params,
                ).fetchall()
                if fts_rows:
                    max_rank = max(float(r["kw_rank"] or 0.0) for r in fts_rows) or 1.0
                    for r in fts_rows:
                        fts_scores[r["id"]] = float(r["kw_rank"] or 0.0) / max_rank
            except Exception as fts_exc:
                logger.debug("Full-text keyword boost skipped: %s", fts_exc)
    except Exception as exc:
        raise VectorStoreError(f"pgvector similarity search failed: {exc}") from exc

    scored_matches: list[tuple[float, dict]] = []
    for row in vec_rows:
        dist = float(row["distance"]) if row["distance"] is not None else 1.0
        sim = 1.0 - dist
        kw_boost = 0.15 * fts_scores.get(row["id"], 0.0)
        combined = sim + kw_boost
        scored_matches.append(
            (
                combined,
                {
                    "chunk_id": row["id"],
                    "video_id": row["video_id"],
                    "chunk_index": row["chunk_index"],
                    "text": row["content"],
                    "content": row["content"],
                    "start_time": float(row["start_time"]),
                    "end_time": float(row["end_time"]),
                    "distance": round(dist, 4),
                    "similarity_score": round(sim, 4),
                    "hybrid_score": round(combined, 4),
                },
            )
        )

    scored_matches.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored_matches[:limit]]
