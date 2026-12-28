import json
import re
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Optional

import requests
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.database import ACTIVE_PROCESSING_STATUSES, get_db_connection
from app.services.auth import get_current_user
from app.services.embedder import (
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    EmbeddingError,
    generate_embeddings_for_chunks,
)
from app.services.notes import (
    NotesGenerationError,
    build_audio_target_moments,
    build_study_notes_pdf,
    extract_lecture_keyframes,
    generate_structured_study_notes,
    generate_study_materials,
)
from app.services.pipeline import run_full_video_pipeline
from app.services.preprocessor import (
    PreprocessingError,
    preprocess_and_chunk_transcript_data,
)
from app.services.retriever import (
    VectorStoreError,
    search_similar_chunks,
    store_video_chunks_in_pgvector,
)
from app.services.storage import (
    StorageError,
    delete_video_from_supabase,
    download_video_to_temp,
    get_local_video_path,
    get_playable_video_url,
    get_playable_video_urls_batch,
    upload_video_to_supabase,
)
from app.services.transcriber import transcribe_audio_with_whisper
from app.services.video_processor import (
    AudioExtractionError,
    ensure_browser_playable_mp4,
    extract_audio_for_whisper,
)

router = APIRouter(prefix="/api/videos", tags=["Videos"])
_STREAM_CACHE_LOCKS: dict[str, threading.Lock] = {}
_STREAM_LOCKS_GUARD = threading.Lock()


def _get_stream_lock(video_id: str) -> threading.Lock:
    with _STREAM_LOCKS_GUARD:
        lock = _STREAM_CACHE_LOCKS.get(video_id)
        if lock is None:
            lock = threading.Lock()
            _STREAM_CACHE_LOCKS[video_id] = lock
        return lock


def _parse_range_header(range_header: Optional[str], file_size: int) -> tuple[int, int]:
    """Parse HTTP `Range: bytes=start-end` header cleanly into inclusive (start, end)."""
    if not range_header or not range_header.lower().startswith("bytes="):
        return 0, max(0, file_size - 1)
    spec = range_header[6:].split(",")[0].strip()
    if "-" not in spec:
        return 0, max(0, file_size - 1)
    start_str, end_str = spec.split("-", 1)
    if start_str == "":
        suffix_len = int(end_str) if end_str.isdigit() else file_size
        start = max(0, file_size - suffix_len)
        end = max(0, file_size - 1)
    else:
        start = max(0, int(start_str)) if start_str.isdigit() else 0
        end = int(end_str) if end_str.isdigit() else max(0, file_size - 1)
        end = min(end, max(0, file_size - 1))
    if start > end:
        start = 0
    return start, end

ALLOWED_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB for 1-2+ hour lectures
CHUNK_SIZE = 1024 * 1024  # 1 MB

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


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    video_id: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=20)


class NotesPdfRequest(BaseModel):
    notes: Optional[dict] = None
    keyframes: Optional[list[dict]] = None
    study_materials: Optional[dict] = None
    slides_only: bool = False
    include_keyframes: bool = True


def _parse_json_field(raw) -> Optional[dict]:
    if not raw:
        return None
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


def _row_to_dict(row, stream_url: Optional[str] = None) -> dict:
    created = row.get("created_at")
    upload_date = (
        created.isoformat() if hasattr(created, "isoformat") else str(created or "")
    )
    resolved_stream = stream_url
    if not resolved_stream and row.get("storage_path"):
        resolved_stream = get_playable_video_url(
            row.get("storage_path") or "",
            row.get("video_url") or "",
        )
    return {
        "id": row["id"],
        "user_id": row.get("user_id"),
        "title": row["title"],
        "description": row.get("description") or "",
        "filename": row["filename"],
        "upload_date": upload_date,
        "video_url": row["video_url"],
        "stream_url": resolved_stream or row["video_url"],
        "file_path": row["video_url"],
        "storage_path": row.get("storage_path"),
        "processing_status": row["status"],
        "status": row["status"],
        "duration": row.get("duration"),
        "error_message": row.get("error_message"),
    }


def _run_transcription_task(video_id: str) -> None:
    """Background task to extract /tmp MP3 and transcribe via Groq Whisper."""
    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant"
    temp_dir.mkdir(parents=True, exist_ok=True)
    temp_video_path: Optional[Path] = None
    temp_audio_path: Optional[Path] = None

    try:
        with get_db_connection() as conn:
            row = conn.execute(
                "SELECT filename, storage_path, video_url, duration FROM videos WHERE id = %s",
                (video_id,),
            ).fetchone()

        if not row:
            return

        ext = Path(row["filename"]).suffix.lower() or ".mp4"
        temp_video_path = temp_dir / f"{video_id}_transcribe{ext}"
        download_video_to_temp(
            storage_path=row["storage_path"],
            video_url=row["video_url"],
            destination_path=temp_video_path,
        )

        temp_audio_path, duration = extract_audio_for_whisper(
            video_path=temp_video_path,
            video_id=video_id,
        )
        payload = transcribe_audio_with_whisper(
            video_id=video_id,
            audio_path=temp_audio_path,
        )

        with get_db_connection() as conn:
            conn.execute(
                """
                UPDATE videos
                SET status = %s,
                    transcript_json = %s::jsonb,
                    duration = COALESCE(%s, duration),
                    error_message = NULL
                WHERE id = %s
                """,
                (
                    STATUS_TRANSCRIPTION_COMPLETED,
                    json.dumps(payload, ensure_ascii=False),
                    duration,
                    video_id,
                ),
            )
            conn.commit()
    except Exception as exc:
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
                (STATUS_FAILED, str(exc), video_id),
            )
            conn.commit()
    finally:
        if temp_audio_path and temp_audio_path.exists():
            temp_audio_path.unlink(missing_ok=True)
        if temp_video_path and temp_video_path.exists():
            temp_video_path.unlink(missing_ok=True)


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(...),
    description: Optional[str] = Form(None),
    auto_process: bool = Query(default=True),
    current_user: dict = Depends(get_current_user),
):
    clean_title = title.strip()
    if not clean_title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video title is required.",
        )

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No video file provided.",
        )

    original_filename = Path(file.filename).name
    ext = Path(original_filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Allowed formats: MP4, AVI, MOV, MKV.",
        )

    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant"
    temp_dir.mkdir(parents=True, exist_ok=True)
    video_id = str(uuid.uuid4())
    user_id = current_user["id"]
    temp_video_path = temp_dir / f"{video_id}{ext}"

    total_size = 0
    try:
        with open(temp_video_path, "wb") as buffer:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > MAX_FILE_SIZE_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="File size exceeds the maximum allowed limit of 2 GB.",
                    )
                buffer.write(chunk)

        if total_size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded video file is empty.",
            )
    except HTTPException:
        temp_video_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temp_video_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to receive uploaded video: {exc}",
        ) from exc
    finally:
        await file.close()

    # Fast remux (zero slow re-encode) during HTTP upload so 1-2 hr uploads return promptly
    playable_local = ensure_browser_playable_mp4(temp_video_path, fast_remux_only=True)
    if playable_local != temp_video_path:
        temp_video_path.unlink(missing_ok=True)
        temp_video_path = playable_local
        upload_filename = f"{Path(original_filename).stem}.mp4"
    else:
        upload_filename = original_filename

    try:
        storage_path, video_url = upload_video_to_supabase(
            local_file_path=temp_video_path,
            video_id=video_id,
            original_filename=upload_filename,
            user_id=user_id,
        )
    except StorageError as exc:
        temp_video_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    clean_description = description.strip() if description else ""

    try:
        with get_db_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO videos (
                    id, user_id, title, description, filename, video_url, storage_path, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    video_id,
                    user_id,
                    clean_title,
                    clean_description,
                    original_filename,
                    video_url,
                    storage_path,
                    STATUS_UPLOADED,
                ),
            ).fetchone()
            conn.commit()
    except Exception as exc:
        delete_video_from_supabase(storage_path)
        temp_video_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save video metadata to database: {exc}",
        ) from exc

    if auto_process:
        background_tasks.add_task(
            run_full_video_pipeline,
            video_id,
            False,
            temp_video_path,
        )
    else:
        temp_video_path.unlink(missing_ok=True)

    return {
        "status": "success",
        "message": "Video uploaded to your personal cloud storage. Automatic processing started."
        if auto_process
        else "Video uploaded to your personal cloud storage successfully.",
        "video": _row_to_dict(row),
    }


@router.post("/{video_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_video_pipeline(
    video_id: str,
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        current_status = row["status"]
        if current_status in ACTIVE_PROCESSING_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Video is already being processed ('{current_status}').",
            )

        if current_status == STATUS_COMPLETED and not force:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Video is already Completed. Pass force=true to reprocess.",
            )

        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_UPLOADED, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    background_tasks.add_task(run_full_video_pipeline, video_id, force)

    return {
        "status": "accepted",
        "message": "Video processing restarted in background.",
        "video": _row_to_dict(updated_row),
    }


@router.post("/{video_id}/process")
def process_video(
    video_id: str,
    force: bool = Query(
        default=False,
        description="Set to true to re-extract audio even if already extracted.",
    ),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        current_status = row["status"]
        if current_status in ACTIVE_PROCESSING_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Video is currently in '{current_status}' state.",
            )

        if (
            current_status
            in (
                STATUS_EXTRACTED,
                STATUS_TRANSCRIPTION_COMPLETED,
                STATUS_CHUNKING_COMPLETED,
                STATUS_EMBEDDINGS_GENERATED,
                STATUS_COMPLETED,
            )
            and not force
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Audio has already been extracted for this video. Pass force=true to reprocess.",
            )

        conn.execute(
            "UPDATE videos SET status = %s, error_message = NULL WHERE id = %s AND user_id = %s",
            (STATUS_EXTRACTING, video_id, current_user["id"]),
        )
        conn.commit()

    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant"
    temp_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(row["filename"]).suffix.lower() or ".mp4"
    temp_video_path = temp_dir / f"{video_id}_process{ext}"
    temp_audio_path: Optional[Path] = None

    try:
        download_video_to_temp(
            storage_path=row["storage_path"],
            video_url=row["video_url"],
            destination_path=temp_video_path,
        )
        temp_audio_path, duration = extract_audio_for_whisper(
            video_path=temp_video_path,
            video_id=video_id,
        )
    except (AudioExtractionError, StorageError) as exc:
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
                (STATUS_FAILED, str(exc), video_id),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
                (STATUS_FAILED, str(exc), video_id),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unexpected error during audio extraction: {exc}",
        ) from exc
    finally:
        if temp_audio_path and temp_audio_path.exists():
            temp_audio_path.unlink(missing_ok=True)
        temp_video_path.unlink(missing_ok=True)

    with get_db_connection() as conn:
        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, duration = COALESCE(%s, duration), error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_EXTRACTED, duration, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    return {
        "status": "success",
        "message": "Audio verified and extracted successfully",
        "video": _row_to_dict(updated_row),
    }


@router.post("/{video_id}/transcribe", status_code=status.HTTP_202_ACCEPTED)
def transcribe_video(
    video_id: str,
    background_tasks: BackgroundTasks,
    force: bool = Query(
        default=False,
        description="Set to true to re-transcribe even if already completed.",
    ),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        current_status = row["status"]
        if current_status == STATUS_TRANSCRIBING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Transcription is already in progress for this video.",
            )

        if (
            current_status
            in (
                STATUS_TRANSCRIPTION_COMPLETED,
                STATUS_CHUNKING_COMPLETED,
                STATUS_EMBEDDINGS_GENERATED,
                STATUS_COMPLETED,
            )
            and not force
            and row.get("transcript_json")
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Transcription is already completed for this video. Pass force=true to re-transcribe.",
            )

        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_TRANSCRIBING, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    background_tasks.add_task(_run_transcription_task, video_id)

    return {
        "status": "accepted",
        "message": "Groq Whisper transcription started in background.",
        "video": _row_to_dict(updated_row),
    }


@router.get("/{video_id}/transcript")
def get_video_transcript(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    current_status = row["status"]
    if current_status == STATUS_TRANSCRIBING:
        return {
            "status": "processing",
            "video_id": video_id,
            "title": row["title"],
            "processing_status": current_status,
            "message": "Transcription is currently in progress. Please check back shortly.",
            "segments": [],
        }

    if current_status == STATUS_FAILED:
        return {
            "status": "failed",
            "video_id": video_id,
            "title": row["title"],
            "processing_status": current_status,
            "message": row.get("error_message") or "Transcription failed.",
            "segments": [],
        }

    transcript_data = _parse_json_field(row.get("transcript_json"))
    if not transcript_data:
        return {
            "status": "not_ready",
            "video_id": video_id,
            "title": row["title"],
            "processing_status": current_status,
            "message": "Transcript is not available yet. Run transcription first.",
            "segments": [],
        }

    return {
        "status": "success",
        "video_id": video_id,
        "title": row["title"],
        "processing_status": current_status,
        "model": transcript_data.get("model"),
        "language": transcript_data.get("language"),
        "text": transcript_data.get("text", ""),
        "segments": transcript_data.get("segments", []),
    }


@router.post("/{video_id}/chunk")
def chunk_video_transcript(
    video_id: str,
    max_chars: int = Query(default=1100, ge=100, le=4000),
    overlap_segments: int = Query(default=1, ge=0, le=5),
    force: bool = Query(default=False),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        current_status = row["status"]
        if current_status == STATUS_PREPROCESSING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Transcript preprocessing is already in progress.",
            )

        chunk_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM video_chunks WHERE video_id = %s",
            (video_id,),
        ).fetchone()["cnt"]

        if (
            current_status
            in (
                STATUS_CHUNKING_COMPLETED,
                STATUS_EMBEDDINGS_GENERATED,
                STATUS_COMPLETED,
            )
            and not force
            and chunk_count > 0
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Transcript has already been chunked. Pass force=true to reprocess.",
            )

        transcript_data = _parse_json_field(row.get("transcript_json"))
        if not transcript_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Transcript must be generated before preprocessing and chunking.",
            )

        conn.execute(
            "UPDATE videos SET status = %s, error_message = NULL WHERE id = %s AND user_id = %s",
            (STATUS_PREPROCESSING, video_id, current_user["id"]),
        )
        conn.commit()

    try:
        chunks = preprocess_and_chunk_transcript_data(
            video_id=video_id,
            transcript_data=transcript_data,
            max_chars=max_chars,
            overlap_segments=overlap_segments,
        )
    except PreprocessingError as exc:
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
                (STATUS_FAILED, str(exc), video_id),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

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
                        chunk["chunk_id"],
                        chunk["video_id"],
                        chunk["chunk_index"],
                        chunk["start_time"],
                        chunk["end_time"],
                        chunk["text"],
                    )
                    for chunk in chunks
                ],
            )
        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_CHUNKING_COMPLETED, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    return {
        "status": "success",
        "message": "Transcript preprocessed and chunked successfully",
        "chunk_count": len(chunks),
        "video": _row_to_dict(updated_row),
        "chunks": chunks,
    }


@router.get("/{video_id}/chunks")
def get_video_chunks(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT id, title, status FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        rows = conn.execute(
            """
            SELECT id, video_id, chunk_index, content, start_time, end_time, created_at
            FROM video_chunks
            WHERE video_id = %s
            ORDER BY chunk_index ASC
            """,
            (video_id,),
        ).fetchall()

    return {
        "status": "success",
        "video_id": video_id,
        "title": video_row["title"],
        "processing_status": video_row["status"],
        "chunk_count": len(rows),
        "chunks": [
            {
                "chunk_id": r["id"],
                "video_id": r["video_id"],
                "chunk_index": r["chunk_index"],
                "text": r["content"],
                "start_time": float(r["start_time"]),
                "end_time": float(r["end_time"]),
                "created_at": r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"]),
            }
            for r in rows
        ],
    }


@router.post("/{video_id}/embed")
def embed_video_chunks(
    video_id: str,
    force: bool = Query(default=False),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        if video_row["status"] == STATUS_EMBEDDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Embedding generation is already in progress.",
            )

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

        if not chunk_rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No transcript chunks found. Preprocess and chunk the transcript first.",
            )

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
                "embedding": list(r["embedding"]),
            }
            for r in chunk_rows
            if r["embedding"] is not None
        }

        if (
            not force
            and len(existing_embeddings) == len(chunks)
            and video_row["status"] in (STATUS_EMBEDDINGS_GENERATED, STATUS_COMPLETED)
        ):
            return {
                "status": "success",
                "message": "Embeddings already generated; skipped duplicate generation.",
                "model": EMBEDDING_MODEL,
                "chunk_count": len(chunks),
                "newly_generated": 0,
                "embedding_dim": EMBEDDING_DIM,
                "video": _row_to_dict(video_row),
            }

        conn.execute(
            "UPDATE videos SET status = %s, error_message = NULL WHERE id = %s AND user_id = %s",
            (STATUS_EMBEDDING, video_id, current_user["id"]),
        )
        conn.commit()

    try:
        records, newly_generated = generate_embeddings_for_chunks(
            video_id=video_id,
            chunks=chunks,
            existing_embeddings=existing_embeddings,
            force=force,
        )
        store_video_chunks_in_pgvector(video_id, records)
    except (EmbeddingError, VectorStoreError) as exc:
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE videos SET status = %s, error_message = %s WHERE id = %s",
                (STATUS_FAILED, str(exc), video_id),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    with get_db_connection() as conn:
        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_EMBEDDINGS_GENERATED, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    return {
        "status": "success",
        "message": "FastEmbed vectors generated and stored in pgvector successfully",
        "model": EMBEDDING_MODEL,
        "chunk_count": len(records),
        "newly_generated": newly_generated,
        "embedding_dim": EMBEDDING_DIM,
        "video": _row_to_dict(updated_row),
    }


@router.get("/{video_id}/embeddings")
def get_video_embeddings(
    video_id: str,
    include_vectors: bool = Query(default=False),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT id, title, status FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        rows = conn.execute(
            """
            SELECT id, video_id, chunk_index, content, start_time, end_time, embedding, created_at
            FROM video_chunks
            WHERE video_id = %s AND embedding IS NOT NULL
            ORDER BY chunk_index ASC
            """,
            (video_id,),
        ).fetchall()

    items = []
    for r in rows:
        item = {
            "chunk_id": r["id"],
            "video_id": r["video_id"],
            "chunk_index": r["chunk_index"],
            "text": r["content"],
            "start_time": float(r["start_time"]),
            "end_time": float(r["end_time"]),
            "model_name": EMBEDDING_MODEL,
            "embedding_dim": EMBEDDING_DIM,
            "created_at": r["created_at"].isoformat()
            if hasattr(r["created_at"], "isoformat")
            else str(r["created_at"]),
        }
        if include_vectors and r["embedding"] is not None:
            item["embedding"] = [float(x) for x in r["embedding"]]
        items.append(item)

    return {
        "status": "success",
        "video_id": video_id,
        "title": video_row["title"],
        "processing_status": video_row["status"],
        "embedding_count": len(items),
        "embeddings": items,
    }


@router.post("/{video_id}/index")
def index_video_in_pgvector(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        total_chunks = conn.execute(
            "SELECT COUNT(*) AS cnt FROM video_chunks WHERE video_id = %s",
            (video_id,),
        ).fetchone()["cnt"]
        indexed_chunks = conn.execute(
            "SELECT COUNT(*) AS cnt FROM video_chunks WHERE video_id = %s AND embedding IS NOT NULL",
            (video_id,),
        ).fetchone()["cnt"]

        if total_chunks == 0 or indexed_chunks != total_chunks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing pgvector embeddings: expected {total_chunks} chunks, found {indexed_chunks}.",
            )

        updated_row = conn.execute(
            """
            UPDATE videos
            SET status = %s, error_message = NULL
            WHERE id = %s AND user_id = %s
            RETURNING *
            """,
            (STATUS_COMPLETED, video_id, current_user["id"]),
        ).fetchone()
        conn.commit()

    return {
        "status": "success",
        "message": "Video chunks indexed in Supabase pgvector successfully",
        "indexed_count": indexed_chunks,
        "video": _row_to_dict(updated_row),
    }


@router.post("/search")
def search_videos(
    payload: SearchRequest,
    current_user: dict = Depends(get_current_user),
):
    if payload.video_id:
        with get_db_connection() as conn:
            exists = conn.execute(
                "SELECT id FROM videos WHERE id = %s AND user_id = %s",
                (payload.video_id, current_user["id"]),
            ).fetchone()
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

    try:
        matches = search_similar_chunks(
            query=payload.query,
            video_id=payload.video_id,
            user_id=current_user["id"],
            top_k=payload.top_k,
        )
    except (VectorStoreError, EmbeddingError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return {
        "status": "success",
        "query": payload.query,
        "video_id": payload.video_id,
        "result_count": len(matches),
        "results": matches,
    }


@router.post("/{video_id}/notes")
def generate_video_notes(
    video_id: str,
    include_keyframes: bool = Query(default=True),
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, description, duration, storage_path, video_url, transcript_json
            FROM videos
            WHERE id = %s AND user_id = %s
            """,
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    transcript_data = _parse_json_field(row.get("transcript_json"))
    if not transcript_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Transcript is not available yet. Complete transcription first.",
        )

    try:
        notes = generate_structured_study_notes(
            video_title=row["title"],
            transcript_data=transcript_data,
            video_description=row.get("description") or "",
        )
    except NotesGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    target_moments = build_audio_target_moments(
        notes=notes,
        transcript_data=transcript_data,
        count=4,
    )
    keyframes = (
        extract_lecture_keyframes(
            storage_path=row.get("storage_path") or "",
            video_url=row.get("video_url") or "",
            duration=row.get("duration"),
            transcript_data=transcript_data,
            target_moments=target_moments,
            count=4,
        )
        if include_keyframes
        else []
    )

    return {
        "status": "success",
        "video_id": video_id,
        "title": row["title"],
        "notes": notes,
        "keyframes": keyframes,
    }


@router.post("/{video_id}/notes/pdf")
def export_video_notes_pdf(
    video_id: str,
    payload: Optional[NotesPdfRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, description, duration, storage_path, video_url, transcript_json
            FROM videos
            WHERE id = %s AND user_id = %s
            """,
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    notes = payload.notes if payload and payload.notes else None
    keyframes = payload.keyframes if payload and payload.keyframes is not None else None

    if notes is None:
        transcript_data = _parse_json_field(row.get("transcript_json"))
        if not transcript_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Transcript is not available yet. Complete transcription first.",
            )
        try:
            notes = generate_structured_study_notes(
                video_title=row["title"],
                transcript_data=transcript_data,
                video_description=row.get("description") or "",
            )
        except NotesGenerationError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        if keyframes is None and (not payload or payload.include_keyframes):
            target_moments = build_audio_target_moments(
                notes=notes,
                transcript_data=transcript_data,
                count=4,
            )
            keyframes = extract_lecture_keyframes(
                storage_path=row.get("storage_path") or "",
                video_url=row.get("video_url") or "",
                duration=row.get("duration"),
                transcript_data=transcript_data,
                target_moments=target_moments,
                count=4,
            )

    pdf_bytes = build_study_notes_pdf(
        video_title=row["title"],
        notes=notes,
        keyframes=keyframes or [],
        study_materials=payload.study_materials if payload else None,
        slides_only=bool(payload.slides_only) if payload else False,
    )
    safe_filename = (
        "".join(ch if ch.isalnum() or ch in (" ", "-", "_") else "_" for ch in row["title"])
        .strip()
        .replace(" ", "_")
        or "lecture_notes"
    )
    suffix = "_slides.pdf" if (payload and payload.slides_only) else "_notes.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename}{suffix}"'
        },
    )


@router.post("/{video_id}/study-materials")
def generate_video_study_materials(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Extract glossary key terms, revision flashcards, and practice quiz from the lecture."""
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, description, transcript_json
            FROM videos
            WHERE id = %s AND user_id = %s
            """,
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    transcript_data = _parse_json_field(row.get("transcript_json"))
    if not transcript_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Transcript is not available yet. Complete transcription first.",
        )

    try:
        study_materials = generate_study_materials(
            video_title=row["title"],
            transcript_data=transcript_data,
            video_description=row.get("description") or "",
        )
    except NotesGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {
        "status": "success",
        "video_id": video_id,
        "title": row["title"],
        "study_materials": study_materials,
    }


@router.get("")
def list_videos(current_user: dict = Depends(get_current_user)):
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM videos WHERE user_id = %s ORDER BY created_at DESC",
            (current_user["id"],),
        ).fetchall()

    signed_map = get_playable_video_urls_batch(
        [r.get("storage_path") or "" for r in rows]
    )

    return {
        "status": "success",
        "videos": [
            _row_to_dict(row, stream_url=signed_map.get(row.get("storage_path") or ""))
            for row in rows
        ],
    }


@router.get("/{video_id}")
def get_video(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    return {
        "status": "success",
        "video": _row_to_dict(row),
    }


@router.get("/{video_id}/stream")
def stream_video(
    video_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """
    Live direct HTTP streaming endpoint (NO redirects) with full RFC-7233 Byte-Range
    (206 Partial Content) support and automatic remuxing for non-MP4 / MPEG-TS uploads.
    """
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT storage_path, video_url, filename FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found.",
        )

    storage_path = row.get("storage_path") or ""
    stored_url = row.get("video_url") or ""
    playable_url = get_playable_video_url(storage_path=storage_path, stored_url=stored_url)
    if not playable_url:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video URL is missing from storage.",
        )

    cache_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "stream_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_mp4 = cache_dir / f"{video_id}.mp4"
    range_header = request.headers.get("range")

    def _serve_local_file_range(file_path: Path):
        file_size = file_path.stat().st_size
        start, end = _parse_range_header(range_header, file_size)
        chunk_len = end - start + 1

        def iter_file():
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    data = f.read(min(256 * 1024, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
            "Content-Type": "video/mp4",
            "Cache-Control": "private, max-age=300",
        }
        if range_header:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            return StreamingResponse(
                iter_file(),
                status_code=status.HTTP_206_PARTIAL_CONTENT,
                media_type="video/mp4",
                headers=headers,
            )
        return StreamingResponse(
            iter_file(),
            status_code=status.HTTP_200_OK,
            media_type="video/mp4",
            headers=headers,
        )

    if cached_mp4.exists() and cached_mp4.stat().st_size > 0:
        return _serve_local_file_range(cached_mp4)

    local_source = get_local_video_path(storage_path)
    if local_source and local_source.exists():
        playable_local = ensure_browser_playable_mp4(local_source, output_path=cached_mp4)
        return _serve_local_file_range(playable_local)

    # Peek at first 16 bytes to verify if remote file is already a valid ISO MP4 (`ftyp`)
    try:
        peek = requests.get(
            playable_url,
            headers={"Range": "bytes=0-15"},
            timeout=15,
        )
        head_bytes = peek.content or b""
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to reach video storage stream: {exc}",
        ) from exc

    is_native_mp4 = (
        len(head_bytes) >= 8
        and head_bytes[4:8] == b"ftyp"
        and (row.get("filename") or "").lower().endswith(".mp4")
    )

    if not is_native_mp4:
        # Remux MPEG-TS / MKV / AVI to cached faststart .mp4 once so browser seeks cleanly
        lock = _get_stream_lock(video_id)
        with lock:
            if not (cached_mp4.exists() and cached_mp4.stat().st_size > 0):
                raw_tmp = cache_dir / f"{video_id}_raw"
                try:
                    download_video_to_temp(
                        storage_path=storage_path,
                        video_url=stored_url,
                        destination_path=raw_tmp,
                    )
                    converted = ensure_browser_playable_mp4(raw_tmp, output_path=cached_mp4)
                    if converted != cached_mp4 and converted.exists():
                        converted.replace(cached_mp4)
                finally:
                    raw_tmp.unlink(missing_ok=True)
        if cached_mp4.exists() and cached_mp4.stat().st_size > 0:
            return _serve_local_file_range(cached_mp4)

    # Native faststart MP4: proxy live byte-range stream directly from FastAPI (zero redirect)
    upstream_headers = {"Range": range_header} if range_header else {}
    try:
        upstream = requests.get(
            playable_url,
            headers=upstream_headers,
            stream=True,
            timeout=30,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Video streaming proxy failed: {exc}",
        ) from exc

    if upstream.status_code not in (200, 206):
        upstream.close()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream video returned HTTP {upstream.status_code}.",
        )

    def iter_upstream():
        try:
            for chunk in upstream.iter_content(chunk_size=256 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    resp_headers = {
        "Accept-Ranges": "bytes",
        "Content-Type": upstream.headers.get("Content-Type") or "video/mp4",
        "Cache-Control": "private, max-age=300",
    }
    if upstream.headers.get("Content-Length"):
        resp_headers["Content-Length"] = upstream.headers["Content-Length"]
    if upstream.headers.get("Content-Range"):
        resp_headers["Content-Range"] = upstream.headers["Content-Range"]

    return StreamingResponse(
        iter_upstream(),
        status_code=upstream.status_code,
        media_type=resp_headers["Content-Type"],
        headers=resp_headers,
    )


@router.delete("/{video_id}")
def delete_video(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, storage_path FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found.",
            )

        storage_path = row.get("storage_path") or ""
        conn.execute(
            "DELETE FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        )
        conn.commit()

    delete_video_from_supabase(storage_path)

    return {
        "status": "success",
        "message": "Video deleted successfully",
        "id": video_id,
    }
