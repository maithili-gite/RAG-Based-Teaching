import json
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.database import get_db_connection
from app.services.auth import get_current_user
from app.services.embedder import EmbeddingError
from app.services.rag import (
    GroqConnectionError,
    RAGGenerationError,
    generate_general_educational_answer,
    generate_rag_answer,
    match_casual_conversation,
    stream_general_educational_answer,
    stream_rag_answer,
)
from app.services.retriever import VectorStoreError

router = APIRouter(prefix="/api/chat", tags=["Chat"])


class ChatAskRequest(BaseModel):
    mode: Literal["auto", "video", "general"] = "auto"
    video_id: Optional[str] = None
    question: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=10)


def _parse_sources(raw_sources) -> list:
    if not raw_sources:
        return []
    if isinstance(raw_sources, str):
        return json.loads(raw_sources)
    return list(raw_sources)


def _save_chat_turn(
    user_id: str,
    video_id: Optional[str],
    mode: str,
    question: str,
    answer: str,
    sources: list[dict],
) -> None:
    """Persist user question and assistant answer into PostgreSQL `chat_history`."""
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO chat_history (id, user_id, video_id, mode, role, content, sources_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (str(uuid.uuid4()), user_id, video_id, mode, "user", question, "[]"),
        )
        conn.execute(
            """
            INSERT INTO chat_history (id, user_id, video_id, mode, role, content, sources_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                str(uuid.uuid4()),
                user_id,
                video_id,
                mode,
                "assistant",
                answer,
                json.dumps(sources),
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
            SELECT id, video_id, mode, role, content, sources_json, created_at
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
            SELECT id, video_id, mode, role, content, sources_json, created_at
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


@router.post("/ask")
def ask_question(
    payload: ChatAskRequest,
    current_user: dict = Depends(get_current_user),
):
    ctx = _prepare_chat_context(payload, current_user)
    clean_question = ctx["question"]

    try:
        if ctx["kind"] in ("general", "general_with_video_id"):
            result = generate_general_educational_answer(
                question=clean_question,
                history=ctx["history"],
                user_name=ctx["user_name"],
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
    )

    return {
        "status": "success",
        "video_id": ctx["video_id"],
        "question": clean_question,
        **result,
    }


@router.post("/ask/stream")
def ask_question_stream(
    payload: ChatAskRequest,
    current_user: dict = Depends(get_current_user),
):
    """Stream Groq LLM tokens as Server-Sent Events (SSE) with user context & isolation."""
    ctx = _prepare_chat_context(payload, current_user)
    clean_question = ctx["question"]

    def event_stream():
        try:
            if ctx["kind"] in ("general", "general_with_video_id"):
                events = stream_general_educational_answer(
                    question=clean_question,
                    history=ctx["history"],
                    user_name=ctx["user_name"],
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
                    )
                    item = {
                        **item,
                        "status": "success",
                        "video_id": ctx["video_id"],
                        "question": clean_question,
                    }
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        except (
            GroqConnectionError,
            VectorStoreError,
            EmbeddingError,
            RAGGenerationError,
        ) as exc:
            yield f"data: {json.dumps({'event': 'error', 'detail': str(exc)}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'event': 'error', 'detail': f'Streaming failed: {exc}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
