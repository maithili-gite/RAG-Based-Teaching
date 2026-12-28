import json
import uuid
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.database import get_db_connection
from app.services.auth import get_current_user
from app.services.embedder import EmbeddingError
from app.services.interactive import (
    InteractiveWidgetError,
    detect_chat_activity_request,
    generate_interactive_chat_widget,
)
from app.services.notes import NotesGenerationError, generate_topic_notes_and_pdf
from app.services.rag import (
    GroqConnectionError,
    RAGGenerationError,
    detect_topic_pdf_request,
    generate_general_educational_answer,
    generate_rag_answer,
    match_casual_conversation,
    stream_general_educational_answer,
    stream_rag_answer,
)
from app.services.references import (
    ReferenceExtractionError,
    extract_reference_content,
    select_relevant_reference_excerpts,
)
from app.services.retriever import VectorStoreError

router = APIRouter(prefix="/api/chat", tags=["Chat"])


class ChatAskRequest(BaseModel):
    mode: Literal["auto", "video", "general"] = "auto"
    video_id: Optional[str] = None
    question: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=10)
    reference_ids: list[str] = Field(default_factory=list)


class TopicPdfRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=200)
    video_id: Optional[str] = None
    reference_ids: list[str] = Field(default_factory=list)
    source_text: str = ""
    include_keyframes: bool = True


def _parse_sources(raw_sources) -> list:
    if not raw_sources:
        return []
    if isinstance(raw_sources, str):
        return json.loads(raw_sources)
    return list(raw_sources)


def _parse_metadata(raw_meta) -> dict:
    if not raw_meta:
        return {}
    if isinstance(raw_meta, str):
        try:
            parsed = json.loads(raw_meta)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return dict(raw_meta) if isinstance(raw_meta, dict) else {}


def _load_user_references(user_id: str, reference_ids: list[str]) -> list[dict]:
    clean_ids = [str(rid).strip() for rid in (reference_ids or []) if str(rid).strip()]
    if not clean_ids:
        return []
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, video_id, filename, file_type, extracted_text, image_base64, created_at
            FROM chat_references
            WHERE user_id = %s AND id = ANY(%s)
            ORDER BY created_at ASC
            """,
            (user_id, clean_ids),
        ).fetchall()
    return [dict(r) for r in rows]


def _save_chat_turn(
    user_id: str,
    video_id: Optional[str],
    mode: str,
    question: str,
    answer: str,
    sources: list[dict],
    user_metadata: Optional[dict] = None,
    assistant_metadata: Optional[dict] = None,
) -> None:
    """Persist user question and assistant answer into PostgreSQL `chat_history`."""
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO chat_history (id, user_id, video_id, mode, role, content, sources_json, metadata_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            """,
            (
                str(uuid.uuid4()),
                user_id,
                video_id,
                mode,
                "user",
                question,
                "[]",
                json.dumps(user_metadata or {}),
            ),
        )
        conn.execute(
            """
            INSERT INTO chat_history (id, user_id, video_id, mode, role, content, sources_json, metadata_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            """,
            (
                str(uuid.uuid4()),
                user_id,
                video_id,
                mode,
                "assistant",
                answer,
                json.dumps(sources),
                json.dumps(assistant_metadata or {}),
            ),
        )
        conn.commit()


def _prepare_chat_context(payload: ChatAskRequest, current_user: dict) -> dict:
    """Validate chat request, enforce user ownership, and load conversation context."""
    clean_question = payload.question.strip()
    if not clean_question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question cannot be empty.",
        )

    user_id = current_user["id"]
    user_name = current_user.get("full_name")
    is_casual = match_casual_conversation(clean_question, user_name=user_name) is not None
    effective_mode = payload.mode

    if effective_mode == "auto":
        if is_casual or not payload.video_id:
            effective_mode = "general"
        else:
            effective_mode = "auto_video"

    if effective_mode == "general":
        with get_db_connection() as conn:
            history_rows = conn.execute(
                """
                SELECT role, content
                FROM chat_history
                WHERE mode = 'general' AND video_id IS NULL AND user_id = %s
                ORDER BY created_at ASC
                """,
                (user_id,),
            ).fetchall()
        return {
            "user_id": user_id,
            "user_name": user_name,
            "question": clean_question,
            "kind": "general",
            "video_id": None,
            "video_title": None,
            "video_description": None,
            "history": [{"role": r["role"], "content": r["content"]} for r in history_rows],
            "allow_general_fallback": False,
        }

    if not payload.video_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select a completed lecture video for Video-based RAG mode.",
        )

    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT id, title, description, status FROM videos WHERE id = %s AND user_id = %s",
            (payload.video_id, user_id),
        ).fetchone()

        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected video not found.",
            )

        if video_row["status"] != "Completed":
            if effective_mode == "auto_video":
                return {
                    "user_id": user_id,
                    "user_name": user_name,
                    "question": clean_question,
                    "kind": "general_with_video_id",
                    "video_id": payload.video_id,
                    "video_title": video_row["title"],
                    "video_description": video_row.get("description") or "",
                    "history": [],
                    "allow_general_fallback": False,
                }
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Video '{video_row['title']}' is not ready for Q&A yet "
                    f"(current status: '{video_row['status']}'). "
                    "Wait until processing and pgvector indexing reach Completed."
                ),
            )

        history_rows = conn.execute(
            """
            SELECT role, content
            FROM chat_history
            WHERE video_id = %s AND user_id = %s
            ORDER BY created_at ASC
            """,
            (payload.video_id, user_id),
        ).fetchall()

    return {
        "user_id": user_id,
        "user_name": user_name,
        "question": clean_question,
        "kind": "video",
        "video_id": payload.video_id,
        "video_title": video_row["title"],
        "video_description": video_row.get("description") or "",
        "history": [{"role": r["role"], "content": r["content"]} for r in history_rows],
        "allow_general_fallback": effective_mode == "auto_video",
    }


@router.post("/references/upload")
async def upload_chat_references(
    files: list[UploadFile] = File(...),
    video_id: Optional[str] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Upload PDF, DOCX, PPTX, TXT/code, or image references to discuss in AI Chat."""
    user_id = current_user["id"]
    clean_video_id = (video_id or "").strip() or None

    if clean_video_id:
        with get_db_connection() as conn:
            exists = conn.execute(
                "SELECT id FROM videos WHERE id = %s AND user_id = %s",
                (clean_video_id, user_id),
            ).fetchone()
        if not exists:
            clean_video_id = None

    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one reference file to upload.",
        )

    saved_items: list[dict] = []
    for file in files[:5]:
        raw_bytes = await file.read()
        filename = (file.filename or "reference.txt").strip()
        try:
            parsed = extract_reference_content(filename, raw_bytes)
        except ReferenceExtractionError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{filename}: {exc}",
            ) from exc

        ref_id = str(uuid.uuid4())
        with get_db_connection() as conn:
            conn.execute(
                """
                INSERT INTO chat_references (
                    id, user_id, video_id, filename, file_type, extracted_text, image_base64
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    ref_id,
                    user_id,
                    clean_video_id,
                    filename,
                    parsed["file_type"],
                    parsed["extracted_text"],
                    parsed.get("image_base64"),
                ),
            )
            conn.commit()

        saved_items.append(
            {
                "id": ref_id,
                "video_id": clean_video_id,
                "filename": filename,
                "file_type": parsed["file_type"],
                "char_count": len(parsed["extracted_text"]),
                "has_image": bool(parsed.get("image_base64")),
                "preview": parsed["extracted_text"][:160],
            }
        )

    return {"status": "success", "references": saved_items}


@router.get("/references")
def list_chat_references(
    video_id: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    """List user's uploaded chat reference files."""
    user_id = current_user["id"]
    clean_video_id = (video_id or "").strip() or None
    with get_db_connection() as conn:
        if clean_video_id:
            rows = conn.execute(
                """
                SELECT id, video_id, filename, file_type,
                       LENGTH(extracted_text) AS char_count,
                       (image_base64 IS NOT NULL) AS has_image,
                       LEFT(extracted_text, 160) AS preview,
                       created_at
                FROM chat_references
                WHERE user_id = %s AND (video_id = %s OR video_id IS NULL)
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (user_id, clean_video_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, video_id, filename, file_type,
                       LENGTH(extracted_text) AS char_count,
                       (image_base64 IS NOT NULL) AS has_image,
                       LEFT(extracted_text, 160) AS preview,
                       created_at
                FROM chat_references
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (user_id,),
            ).fetchall()

    return {
        "status": "success",
        "references": [
            {
                "id": r["id"],
                "video_id": r["video_id"],
                "filename": r["filename"],
                "file_type": r["file_type"],
                "char_count": r["char_count"],
                "has_image": bool(r["has_image"]),
                "preview": r["preview"] or "",
                "created_at": r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"]),
            }
            for r in rows
        ],
    }


@router.delete("/references/{ref_id}")
def delete_chat_reference(
    ref_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        deleted = conn.execute(
            "DELETE FROM chat_references WHERE id = %s AND user_id = %s RETURNING id",
            (ref_id, current_user["id"]),
        ).fetchone()
        conn.commit()
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reference not found.",
        )
    return {"status": "success", "id": ref_id}


@router.post("/topic-pdf")
def export_topic_pdf(
    payload: TopicPdfRequest,
    current_user: dict = Depends(get_current_user),
):
    """Extract formatted study notes, diagrams, and keyframes for any specific topic into a PDF."""
    user_id = current_user["id"]
    clean_topic = payload.topic.strip()
    if not clean_topic:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a topic name for PDF extraction.",
        )

    video_row = None
    if payload.video_id:
        with get_db_connection() as conn:
            row = conn.execute(
                """
                SELECT id, title, description, duration, storage_path, video_url, transcript_json
                FROM videos
                WHERE id = %s AND user_id = %s
                """,
                (payload.video_id, user_id),
            ).fetchone()
        if row:
            video_row = dict(row)

    references = _load_user_references(user_id, payload.reference_ids)

    try:
        _, _, pdf_bytes = generate_topic_notes_and_pdf(
            topic=clean_topic,
            video_row=video_row,
            references=references,
            source_text=payload.source_text or "",
            include_keyframes=payload.include_keyframes,
        )
    except NotesGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    safe_name = (
        "".join(ch if ch.isalnum() or ch in (" ", "-", "_") else "_" for ch in clean_topic)
        .strip()
        .replace(" ", "_")[:60]
        or "topic_notes"
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}_notes.pdf"'
        },
    )


@router.get("/stats")
def get_chat_stats(current_user: dict = Depends(get_current_user)):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total_questions FROM chat_history WHERE role = 'user' AND user_id = %s",
            (current_user["id"],),
        ).fetchone()
    return {
        "status": "success",
        "total_questions": row["total_questions"] if row else 0,
    }


@router.get("/history/general")
def get_general_chat_history(current_user: dict = Depends(get_current_user)):
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, video_id, mode, role, content, sources_json, metadata_json, created_at
            FROM chat_history
            WHERE mode = 'general' AND video_id IS NULL AND user_id = %s
            ORDER BY created_at ASC
            """,
            (current_user["id"],),
        ).fetchall()

    return {
        "status": "success",
        "mode": "general",
        "messages": [
            {
                "id": r["id"],
                "video_id": None,
                "mode": "general",
                "role": r["role"],
                "content": r["content"],
                "sources": [],
                "metadata": _parse_metadata(r.get("metadata_json")),
                "created_at": r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"]),
            }
            for r in rows
        ],
    }


@router.get("/history/{video_id}")
def get_chat_history(
    video_id: str,
    current_user: dict = Depends(get_current_user),
):
    with get_db_connection() as conn:
        video_row = conn.execute(
            "SELECT id, title FROM videos WHERE id = %s AND user_id = %s",
            (video_id, current_user["id"]),
        ).fetchone()
        if not video_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected video not found.",
            )

        rows = conn.execute(
            """
            SELECT id, video_id, mode, role, content, sources_json, metadata_json, created_at
            FROM chat_history
            WHERE video_id = %s AND user_id = %s
            ORDER BY created_at ASC
            """,
            (video_id, current_user["id"]),
        ).fetchall()

    messages = []
    for r in rows:
        messages.append(
            {
                "id": r["id"],
                "video_id": r["video_id"],
                "mode": r["mode"] or "video",
                "role": r["role"],
                "content": r["content"],
                "sources": _parse_sources(r["sources_json"]),
                "metadata": _parse_metadata(r.get("metadata_json")),
                "created_at": r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"]),
            }
        )

    return {
        "status": "success",
        "mode": "video",
        "video_id": video_id,
        "video_title": video_row["title"],
        "messages": messages,
    }


def _build_topic_pdf_chat_response(
    topic: str,
    ctx: dict,
    reference_ids: list[str],
    references: list[dict],
) -> tuple[str, dict]:
    """Generate focused topic study notes + return structured chat summary and PDF action metadata."""
    recent_assistant = [
        t["content"] for t in (ctx.get("history") or [])[-4:] if t.get("role") == "assistant"
    ]
    source_text = "\n\n".join(recent_assistant[-2:])

    video_row = None
    if ctx.get("video_id"):
        with get_db_connection() as conn:
            row = conn.execute(
                """
                SELECT id, title, description, duration, storage_path, video_url, transcript_json
                FROM videos
                WHERE id = %s AND user_id = %s
                """,
                (ctx["video_id"], ctx["user_id"]),
            ).fetchone()
        if row:
            video_row = dict(row)

    notes, keyframes, _ = generate_topic_notes_and_pdf(
        topic=topic,
        video_row=video_row,
        references=references,
        source_text=source_text,
        include_keyframes=False,
    )

    factors_lines = "\n".join(
        f"- {f.get('topic') or 'Key Point'}: {f.get('fact')}"
        for f in (notes.get("important_factors") or [])[:5]
        if f.get("fact")
    )
    takeaway_lines = "\n".join(
        f"- {t}" for t in (notes.get("takeaways") or [])[:4] if t
    )
    summary_body = (
        f"### PDF Notes Prepared: {topic}\n\n"
        f"{notes.get('summary') or ''}\n\n"
        + (f"### Important Factors\n{factors_lines}\n\n" if factors_lines else "")
        + (f"### Key Takeaways\n{takeaway_lines}\n\n" if takeaway_lines else "")
        + "Click the Download Topic PDF button below to save the formatted PDF with concept diagrams and extracted slides."
    )
    assistant_meta = {
        "topic_pdf": {
            "topic": topic,
            "video_id": ctx.get("video_id"),
            "reference_ids": reference_ids,
            "source_text": source_text[:2000],
        }
    }
    return summary_body.strip(), assistant_meta


@router.post("/ask")
def ask_question(
    payload: ChatAskRequest,
    current_user: dict = Depends(get_current_user),
):
    ctx = _prepare_chat_context(payload, current_user)
    clean_question = ctx["question"]
    references = _load_user_references(ctx["user_id"], payload.reference_ids)
    references_context = select_relevant_reference_excerpts(
        clean_question, references
    )
    user_meta = (
        {
            "attachments": [
                {"id": r["id"], "filename": r["filename"], "file_type": r["file_type"]}
                for r in references
            ]
        }
        if references
        else {}
    )

    topic_pdf_name = detect_topic_pdf_request(clean_question)
    if topic_pdf_name:
        try:
            answer_text, assistant_meta = _build_topic_pdf_chat_response(
                topic=topic_pdf_name,
                ctx=ctx,
                reference_ids=payload.reference_ids,
                references=references,
            )
        except NotesGenerationError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        stored_mode = (
            "video"
            if ctx.get("video_id") and ctx.get("kind") == "video"
            else "general"
        )
        _save_chat_turn(
            user_id=ctx["user_id"],
            video_id=ctx["video_id"],
            mode=stored_mode,
            question=clean_question,
            answer=answer_text,
            sources=[],
            user_metadata=user_meta,
            assistant_metadata=assistant_meta,
        )
        return {
            "status": "success",
            "video_id": ctx["video_id"],
            "question": clean_question,
            "mode": stored_mode,
            "answer": answer_text,
            "sources": [],
            "metadata": assistant_meta,
        }

    activity_req = detect_chat_activity_request(clean_question)
    if activity_req:
        video_row = None
        if ctx.get("video_id"):
            with get_db_connection() as conn:
                vrow = conn.execute(
                    """
                    SELECT id, title, description, duration, storage_path, video_url, transcript_json
                    FROM videos
                    WHERE id = %s AND user_id = %s
                    """,
                    (ctx["video_id"], ctx["user_id"]),
                ).fetchone()
            if vrow:
                video_row = dict(vrow)
        try:
            answer_text, assistant_meta = generate_interactive_chat_widget(
                kind=activity_req["kind"],
                topic=activity_req.get("topic") or "",
                video_row=video_row,
                references=references,
                history=ctx["history"],
            )
        except InteractiveWidgetError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        stored_mode = (
            "video"
            if ctx.get("video_id") and ctx.get("kind") == "video"
            else "general"
        )
        _save_chat_turn(
            user_id=ctx["user_id"],
            video_id=ctx["video_id"],
            mode=stored_mode,
            question=clean_question,
            answer=answer_text,
            sources=[],
            user_metadata=user_meta,
            assistant_metadata=assistant_meta,
        )
        return {
            "status": "success",
            "video_id": ctx["video_id"],
            "question": clean_question,
            "mode": stored_mode,
            "answer": answer_text,
            "sources": [],
            "metadata": assistant_meta,
        }

    try:
        if ctx["kind"] in ("general", "general_with_video_id"):
            result = generate_general_educational_answer(
                question=clean_question,
                history=ctx["history"],
                user_name=ctx["user_name"],
                references_context=references_context,
            )
            stored_mode = "general"
        else:
            result = generate_rag_answer(
                video_id=ctx["video_id"],
                video_title=ctx["video_title"],
                question=clean_question,
                top_k=payload.top_k,
                history=ctx["history"],
                allow_general_fallback=ctx["allow_general_fallback"],
                user_id=ctx["user_id"],
                user_name=ctx["user_name"],
                video_description=ctx["video_description"],
                references_context=references_context,
            )
            stored_mode = result.get("mode", "video")
    except GroqConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (VectorStoreError, EmbeddingError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except RAGGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    _save_chat_turn(
        user_id=ctx["user_id"],
        video_id=ctx["video_id"],
        mode=stored_mode,
        question=clean_question,
        answer=result["answer"],
        sources=result.get("sources", []),
        user_metadata=user_meta,
        assistant_metadata={},
    )

    return {
        "status": "success",
        "video_id": ctx["video_id"],
        "question": clean_question,
        "metadata": {},
        **result,
    }


@router.post("/ask/stream")
def ask_question_stream(
    payload: ChatAskRequest,
    current_user: dict = Depends(get_current_user),
):
    """Stream Groq LLM tokens as SSE with attached references & in-chat topic PDF support."""
    ctx = _prepare_chat_context(payload, current_user)
    clean_question = ctx["question"]
    references = _load_user_references(ctx["user_id"], payload.reference_ids)
    references_context = select_relevant_reference_excerpts(
        clean_question, references
    )
    user_meta = (
        {
            "attachments": [
                {"id": r["id"], "filename": r["filename"], "file_type": r["file_type"]}
                for r in references
            ]
        }
        if references
        else {}
    )
    topic_pdf_name = detect_topic_pdf_request(clean_question)
    activity_req = None if topic_pdf_name else detect_chat_activity_request(clean_question)

    def event_stream():
        try:
            if topic_pdf_name:
                mode_out = (
                    "video"
                    if ctx.get("video_id") and ctx.get("kind") == "video"
                    else "general"
                )
                yield {
                    "event": "meta",
                    "mode": mode_out,
                    "sources": [],
                }
                answer_text, assistant_meta = _build_topic_pdf_chat_response(
                    topic=topic_pdf_name,
                    ctx=ctx,
                    reference_ids=payload.reference_ids,
                    references=references,
                )
                _save_chat_turn(
                    user_id=ctx["user_id"],
                    video_id=ctx["video_id"],
                    mode=mode_out,
                    question=clean_question,
                    answer=answer_text,
                    sources=[],
                    user_metadata=user_meta,
                    assistant_metadata=assistant_meta,
                )
                yield {
                    "event": "replace",
                    "mode": mode_out,
                    "answer": answer_text,
                    "sources": [],
                    "metadata": assistant_meta,
                }
                yield {
                    "event": "done",
                    "status": "success",
                    "video_id": ctx["video_id"],
                    "question": clean_question,
                    "mode": mode_out,
                    "answer": answer_text,
                    "sources": [],
                    "metadata": assistant_meta,
                }
                return

            if activity_req:
                mode_out = (
                    "video"
                    if ctx.get("video_id") and ctx.get("kind") == "video"
                    else "general"
                )
                yield {
                    "event": "meta",
                    "mode": mode_out,
                    "sources": [],
                }
                video_row = None
                if ctx.get("video_id"):
                    with get_db_connection() as conn:
                        vrow = conn.execute(
                            """
                            SELECT id, title, description, duration, storage_path, video_url, transcript_json
                            FROM videos
                            WHERE id = %s AND user_id = %s
                            """,
                            (ctx["video_id"], ctx["user_id"]),
                        ).fetchone()
                    if vrow:
                        video_row = dict(vrow)

                answer_text, assistant_meta = generate_interactive_chat_widget(
                    kind=activity_req["kind"],
                    topic=activity_req.get("topic") or "",
                    video_row=video_row,
                    references=references,
                    history=ctx["history"],
                )
                _save_chat_turn(
                    user_id=ctx["user_id"],
                    video_id=ctx["video_id"],
                    mode=mode_out,
                    question=clean_question,
                    answer=answer_text,
                    sources=[],
                    user_metadata=user_meta,
                    assistant_metadata=assistant_meta,
                )
                yield {
                    "event": "replace",
                    "mode": mode_out,
                    "answer": answer_text,
                    "sources": [],
                    "metadata": assistant_meta,
                }
                yield {
                    "event": "done",
                    "status": "success",
                    "video_id": ctx["video_id"],
                    "question": clean_question,
                    "mode": mode_out,
                    "answer": answer_text,
                    "sources": [],
                    "metadata": assistant_meta,
                }
                return

            if ctx["kind"] in ("general", "general_with_video_id"):
                events = stream_general_educational_answer(
                    question=clean_question,
                    history=ctx["history"],
                    user_name=ctx["user_name"],
                    references_context=references_context,
                )
            else:
                events = stream_rag_answer(
                    video_id=ctx["video_id"],
                    video_title=ctx["video_title"],
                    question=clean_question,
                    top_k=payload.top_k,
                    history=ctx["history"],
                    allow_general_fallback=ctx["allow_general_fallback"],
                    user_id=ctx["user_id"],
                    user_name=ctx["user_name"],
                    video_description=ctx["video_description"],
                    references_context=references_context,
                )

            for item in events:
                if item.get("event") == "done":
                    stored_mode = (
                        "general"
                        if ctx["kind"] in ("general", "general_with_video_id")
                        else item.get("mode", "video")
                    )
                    _save_chat_turn(
                        user_id=ctx["user_id"],
                        video_id=ctx["video_id"],
                        mode=stored_mode,
                        question=clean_question,
                        answer=item.get("answer", ""),
                        sources=item.get("sources", []),
                        user_metadata=user_meta,
                        assistant_metadata={},
                    )
                    item = {
                        **item,
                        "status": "success",
                        "video_id": ctx["video_id"],
                        "question": clean_question,
                        "metadata": {},
                    }
                yield item
        except (
            GroqConnectionError,
            VectorStoreError,
            EmbeddingError,
            RAGGenerationError,
            NotesGenerationError,
            InteractiveWidgetError,
        ) as exc:
            yield {"event": "error", "detail": str(exc)}
        except Exception as exc:
            yield {"event": "error", "detail": f"Streaming failed: {exc}"}

    def sse_lines():
        for evt in event_stream():
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse_lines(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
