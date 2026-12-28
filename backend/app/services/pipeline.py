import json
import logging
import tempfile
import threading
from pathlib import Path
from typing import Optional

from app.database import get_db_connection
from app.services.embedder import generate_embeddings_for_chunks, get_embedding_model
from app.services.preprocessor import preprocess_and_chunk_transcript_data
from app.services.retriever import store_video_chunks_in_pgvector
from app.services.storage import download_video_to_temp
from app.services.transcriber import transcribe_audio_with_whisper
from app.services.video_processor import extract_audio_for_whisper

logger = logging.getLogger(__name__)

STATUS_UPLOADED = "Uploaded"
STATUS_EXTRACTING = "Extracting audio"
STATUS_EXTRACTED = "Audio extracted"
STATUS_TRANSCRIBING = "Transcribing"
STATUS_TRANSCRIPTION_COMPLETED = "Transcription Completed"
STATUS_PREPROCESSING = "Preprocessing"
STATUS_CHUNKING_COMPLETED = "Chunking completed"
STATUS_EMBEDDING = "Generating embeddings"
STATUS_EMBEDDINGS_GENERATED = "Embeddings generated"
STATUS_INDEXING = "Indexing"
STATUS_COMPLETED = "Completed"
STATUS_FAILED = "Failed"


def _set_status(video_id: str, status: str, error_message: str | None = None) -> None:
    logger.info("Video %s status -> %s", video_id, status)
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
            (status, error_message, video_id),
        )
        conn.commit()


def run_full_video_pipeline(
    video_id: str,
    force: bool = False,
    local_video_path: Optional[Path] = None,
) -> None:
    """
    Execute the cloud-native processing pipeline in the background:
    Supabase Storage Video -> /tmp MP3 Extraction (FFmpeg) ->
    Groq Whisper Transcription -> PostgreSQL JSONB ->
    Text Preprocessing & Chunking -> FastEmbed CPU Embeddings ->
    Supabase pgvector Indexing -> Completed.
    Cleans up any temporary files in /tmp after completion or failure.
    """
    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant"
    temp_dir.mkdir(parents=True, exist_ok=True)
    temp_video_path: Optional[Path] = local_video_path
    downloaded_temp_video = False
    temp_audio_path: Optional[Path] = None

    try:
        with get_db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM videos WHERE id = %s",
                (video_id,),
            ).fetchone()

        if not row:
            logger.error("Pipeline aborted: video %s not found.", video_id)
            return

        transcript_data = row.get("transcript_json")
        if isinstance(transcript_data, str):
            transcript_data = json.loads(transcript_data)

        need_transcription = force or not transcript_data

        # Stage 1 & 2: FFmpeg MP3 Extraction + Groq Whisper Transcription
        if need_transcription:
            if temp_video_path is None or not temp_video_path.exists():
                ext = Path(row["filename"]).suffix.lower() or ".mp4"
                temp_video_path = temp_dir / f"{video_id}_source{ext}"
                downloaded_temp_video = True
                download_video_to_temp(
                    storage_path=row["storage_path"],
                    video_url=row["video_url"],
                    destination_path=temp_video_path,
                )

            logger.info("[Pipeline %s] Stage 1/5: FFmpeg 16kHz MP3 extraction", video_id)
            _set_status(video_id, STATUS_EXTRACTING)
            temp_audio_path, duration = extract_audio_for_whisper(
                video_path=temp_video_path,
                video_id=video_id,
            )
            with get_db_connection() as conn:
                conn.execute(
                    """
                    UPDATE videos
                    SET status = %s, duration = COALESCE(%s, duration), error_message = NULL
                    WHERE id = %s
                    """,
                    (STATUS_EXTRACTED, duration, video_id),
                )
                conn.commit()

            logger.info("[Pipeline %s] Stage 2/5: Groq Whisper transcription", video_id)
            _set_status(video_id, STATUS_TRANSCRIBING)
            # Pre-warm FastEmbed in parallel while Groq transcribes audio
            threading.Thread(target=get_embedding_model, daemon=True).start()
            transcript_data = transcribe_audio_with_whisper(
                video_id=video_id,
                audio_path=temp_audio_path,
            )
            with get_db_connection() as conn:
                conn.execute(
                    """
                    UPDATE videos
                    SET status = %s, transcript_json = %s::jsonb, error_message = NULL
                    WHERE id = %s
                    """,
                    (
                        STATUS_TRANSCRIPTION_COMPLETED,
                        json.dumps(transcript_data, ensure_ascii=False),
                        video_id,
                    ),
                )
                conn.commit()

            # Clean up temporary audio & downloaded video immediately after transcription
            if temp_audio_path and temp_audio_path.exists():
                temp_audio_path.unlink(missing_ok=True)
                temp_audio_path = None
            if downloaded_temp_video and temp_video_path and temp_video_path.exists():
                temp_video_path.unlink(missing_ok=True)
                temp_video_path = None
        else:
            logger.info("[Pipeline %s] Reusing existing transcript_json from PostgreSQL", video_id)

        # Stage 3: Preprocessing & Chunking
        with get_db_connection() as conn:
            chunk_rows = conn.execute(
                """
                SELECT id AS chunk_id, video_id, chunk_index, content AS text,
                       start_time, end_time, embedding
                FROM video_chunks
                WHERE video_id = %s
                ORDER BY chunk_index ASC
                """,
                (video_id,),
            ).fetchall()

        if force or not chunk_rows:
            logger.info("[Pipeline %s] Stage 3/5: Preprocessing and chunking", video_id)
            _set_status(video_id, STATUS_PREPROCESSING)
            chunks = preprocess_and_chunk_transcript_data(
                video_id=video_id,
                transcript_data=transcript_data,
            )
            with get_db_connection() as conn:
                conn.execute("DELETE FROM video_chunks WHERE video_id = %s", (video_id,))
                with conn.cursor() as cur:
                    cur.executemany(
                        """
                        INSERT INTO video_chunks (
                            id, video_id, chunk_index, start_time, end_time, content
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                c["chunk_id"],
                                c["video_id"],
                                c["chunk_index"],
                                c["start_time"],
                                c["end_time"],
                                c["text"],
                            )
                            for c in chunks
                        ],
                    )
                conn.execute(
                    "UPDATE videos SET status = %s, error_message = NULL WHERE id = %s",
                    (STATUS_CHUNKING_COMPLETED, video_id),
                )
                conn.commit()
            existing_embeddings = {}
        else:
            chunks = [
                {
                    "chunk_id": r["chunk_id"],
                    "video_id": r["video_id"],
                    "chunk_index": r["chunk_index"],
                    "text": r["text"],
                    "start_time": float(r["start_time"]),
                    "end_time": float(r["end_time"]),
                }
                for r in chunk_rows
            ]
            existing_embeddings = {
                r["chunk_id"]: {
                    "chunk_id": r["chunk_id"],
                    "video_id": r["video_id"],
                    "chunk_index": r["chunk_index"],
                    "text": r["text"],
                    "start_time": float(r["start_time"]),
                    "end_time": float(r["end_time"]),
                    "embedding": list(r["embedding"]) if r["embedding"] is not None else None,
                }
                for r in chunk_rows
                if r["embedding"] is not None
            }

        # Stage 4: FastEmbed CPU Embeddings
        logger.info("[Pipeline %s] Stage 4/5: Generating FastEmbed vectors", video_id)
        _set_status(video_id, STATUS_EMBEDDING)
        records, _ = generate_embeddings_for_chunks(
            video_id=video_id,
            chunks=chunks,
            existing_embeddings=existing_embeddings,
            force=force,
        )
        _set_status(video_id, STATUS_EMBEDDINGS_GENERATED)

        # Stage 5: Supabase pgvector Indexing
        logger.info("[Pipeline %s] Stage 5/5: Storing vectors in Supabase pgvector", video_id)
        _set_status(video_id, STATUS_INDEXING)
        stored_count = store_video_chunks_in_pgvector(video_id, records)
        if stored_count != len(records):
            raise RuntimeError(
                f"pgvector indexing mismatch: expected {len(records)}, stored {stored_count}."
            )

        _set_status(video_id, STATUS_COMPLETED, None)
        logger.info("Pipeline completed successfully for video %s", video_id)

    except Exception as exc:
        logger.exception("Pipeline failed for video %s: %s", video_id, exc)
        _set_status(video_id, STATUS_FAILED, str(exc))
    finally:
        if temp_audio_path and temp_audio_path.exists():
            temp_audio_path.unlink(missing_ok=True)
        if temp_video_path and temp_video_path.exists():
            temp_video_path.unlink(missing_ok=True)
