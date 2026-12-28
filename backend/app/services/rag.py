import logging
import re
from typing import Iterator, Optional

from groq import Groq

from app.config import settings
from app.services.retriever import search_similar_chunks

logger = logging.getLogger(__name__)

ANSWER_MODEL = settings.groq_chat_model
MIN_RELEVANCE_SCORE = settings.rag_min_similarity
LLM_MAX_TOKENS = settings.llm_max_tokens

NOT_FOUND_MESSAGE = (
    "I could not find this information in the uploaded video content."
)

_VIDEO_INTENT_RE = re.compile(
    r"\b(this video|the video|uploaded video|this lecture|the lecture|recording|transcript|timestamp|in the video|from the video)\b",
    re.IGNORECASE,
)
_FOLLOWUP_HINT_RE = re.compile(
    r"\b(it|this|that|those|these|they|them|more|detail|example|elaborate|clarify|above|previous|why|how)\b",
    re.IGNORECASE,
)
_TOPIC_PDF_PATTERNS = (
    re.compile(
        r"(?:extract|generate|create|export|download|make|build|prepare|give\s+me)\s+(?:a\s+|an\s+|the\s+)?(?:notes?\s+|study\s+|topic\s+)?pdf\s+(?:for|on|about|of)\s+(.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:export|extract|convert|save|turn)\s+(?:this|above|answer|topic|it)\s+(?:to|into|in|as)\s+(?:a\s+)?pdf(?:\s*(?:for|on|about|:|-)\s*(.+))?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^topic\s*pdf\s*[:\-]\s*(.+)$",
        re.IGNORECASE,
    ),
)


def detect_topic_pdf_request(question: str) -> Optional[str]:
    """
    Detect explicit commands asking to extract/export a topic into a downloadable PDF
    directly inside chat (while ignoring questions merely asking *about* an attached PDF).
    """
    clean = (question or "").strip()
    if not clean:
        return None
    for pat in _TOPIC_PDF_PATTERNS:
        m = pat.search(clean)
        if m:
            topic = (m.group(1) or "").strip(" .?!\"'") if m.lastindex else ""
            topic = re.sub(
                r"\s+(?:from|in)\s+(?:the\s+|this\s+)?(?:video|lecture|reference|pdf|chat).*$",
                "",
                topic,
                flags=re.IGNORECASE,
            ).strip(" .?!\"'")
            return topic or "Current Lecture & Discussion Topic"
    return None


class GroqConnectionError(Exception):
    """Raised when GROQ_API_KEY is missing or Groq API is unreachable."""


class RAGGenerationError(Exception):
    """Raised when Groq LLM answer generation fails."""


def _get_groq_client() -> Groq:
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise GroqConnectionError(
            "GROQ_API_KEY is not configured. Set it in your environment variables."
        )
    return Groq(api_key=api_key)


def _format_ts(seconds: Optional[float]) -> str:
    if seconds is None:
        return "00:00"
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def _normalize_text(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def match_casual_conversation(question: str, user_name: Optional[str] = None) -> Optional[str]:
    """
    Detect greetings, thanks, goodbyes, and assistant identity questions
    and return a personalized conversational response without requiring retrieval.
    """
    norm = _normalize_text(question)
    if not norm:
        return None

    name_prefix = f" {user_name.split()[0]}" if user_name and user_name.strip() else ""

    greeting_replies = {
        "hi": f"Hi{name_prefix}! I'm LectureAI, your RAG-Based Teaching Assistant. You can ask questions about your uploaded lecture videos (with source timestamps) or ask general academic questions. How can I help you today?",
        "hello": f"Hello{name_prefix}! How can I help you with your studies or uploaded lecture videos today?",
        "hey": f"Hey{name_prefix}! What topic or lecture video would you like to explore today?",
        "gm": f"Good morning{name_prefix}! Ready to help with your studies or uploaded lecture videos. What would you like to learn today?",
        "good morning": f"Good morning{name_prefix}! What topic or lecture video can I help you with today?",
        "good afternoon": f"Good afternoon{name_prefix}! How can I assist you with your coursework or lecture videos?",
        "good evening": f"Good evening{name_prefix}! Feel free to ask any educational question or query your uploaded lectures.",
        "good night": f"Good night{name_prefix}! Let me know anytime if you need help reviewing your lectures.",
        "how are you": "I'm doing great and ready to help you learn! Ask me any educational question or select a completed lecture video to ask questions with source timestamps.",
        "how are u": "I'm doing great and ready to help! What would you like to learn today?",
        "who are you": "I am LectureAI, your personal RAG-Based AI Teaching Assistant. I answer general educational questions as well as questions strictly grounded in your uploaded lecture videos with timestamps and PDF study notes.",
        "what are you": "I am an AI Teaching Assistant powered by Groq Whisper, FastEmbed, Supabase pgvector, and Groq LLM. I help you understand both general academic concepts and your uploaded lecture videos.",
        "what can you do": "I can help you in three ways:\n1. **Video-Based Q&A:** Ask questions about your uploaded lecture videos and get grounded answers with clickable source timestamps.\n2. **PDF Study Notes & Diagrams:** Extract lecture facts, slide keyframes, and visual concept diagrams into a downloadable PDF.\n3. **General Educational Help:** Ask multi-part questions across Computer Science, Math, Engineering, and more.",
        "thanks": "You're welcome! Let me know if you have any more questions.",
        "thank you": "You're welcome! Happy studying, and feel free to ask anything else.",
        "thx": "You're welcome! Let me know if you need anything else.",
        "bye": "Goodbye! Feel free to come back anytime you want to study or review your lectures.",
        "goodbye": "Goodbye! Best of luck with your studies.",
        "see you": "See you later! Happy learning.",
    }

    if norm in greeting_replies:
        return greeting_replies[norm]

    if re.fullmatch(r"(hi+|hello+|hey+)\s*(there|assistant|ai)?", norm):
        return greeting_replies["hello"]

    return None


def is_explicit_video_question(question: str) -> bool:
    return bool(_VIDEO_INTENT_RE.search(question))


def _build_contextual_query(question: str, history: Optional[list[dict]]) -> str:
    """Enrich short or pronoun-heavy follow-up questions with recent user context."""
    if not history:
        return question
    is_short_or_followup = len(question.split()) <= 6 or bool(_FOLLOWUP_HINT_RE.search(question))
    if not is_short_or_followup:
        return question

    recent_users = [
        t["content"].strip()
        for t in history[-4:]
        if t.get("role") == "user" and (t.get("content") or "").strip()
    ]
    if not recent_users:
        return question
    return f"{' '.join(recent_users[-2:])} {question}"


def _retrieve_relevant_video_matches(
    video_id: str,
    question: str,
    top_k: int,
    history: Optional[list[dict]] = None,
    user_id: Optional[str] = None,
) -> list[dict]:
    """Retrieve and similarity-filter chunks for a video using hybrid search + context."""
    effective_query = _build_contextual_query(question, history)
    matches = search_similar_chunks(
        query=effective_query,
        video_id=video_id,
        user_id=user_id,
        top_k=top_k,
    )
    logger.info(
        "RAG retrieval for video %s: %d chunks returned (top_score=%s)",
        video_id,
        len(matches),
        matches[0].get("similarity_score") if matches else None,
    )

    relevant_matches = [
        m for m in matches if m.get("similarity_score", 0.0) >= MIN_RELEVANCE_SCORE
    ]

    if not relevant_matches and effective_query != question:
        matches = search_similar_chunks(
            query=question,
            video_id=video_id,
            user_id=user_id,
            top_k=top_k,
        )
        relevant_matches = [
            m
            for m in matches
            if m.get("similarity_score", 0.0) >= MIN_RELEVANCE_SCORE
        ]

    return relevant_matches


def _build_video_messages(
    video_title: str,
    relevant_matches: list[dict],
    question: str,
    history: Optional[list[dict]] = None,
    user_name: Optional[str] = None,
    video_description: Optional[str] = None,
    references_context: Optional[str] = None,
) -> list[dict]:
    """Build grounded RAG system/history/user chat messages with full user & reference context."""
    context_blocks = []
    for idx, m in enumerate(relevant_matches, start=1):
        start_str = _format_ts(m.get("start_time"))
        end_str = _format_ts(m.get("end_time"))
        context_blocks.append(
            f"[Excerpt {idx} | {start_str} - {end_str}]\n{m['text']}"
        )
    context_text = "\n\n".join(context_blocks)
    ref_section = (
        f"\n\nAttached Reference Material:\n{references_context}"
        if references_context and references_context.strip()
        else ""
    )

    student_line = f"You are assisting student {user_name}. " if user_name else ""
    desc_line = (
        f"Lecture Description: {video_description}\n"
        if video_description and video_description.strip()
        else ""
    )

    system_prompt = (
        f"You are LectureAI, a precise and helpful AI Teaching Assistant. {student_line}"
        "Answer the student's question using the provided lecture transcript excerpts, "
        "any attached reference documents, and the ongoing conversation context below.\n"
        "Rules:\n"
        "1. Rely strictly on the retrieved lecture excerpts and/or attached reference documents. "
        "Cite video timestamps in brackets like [00:39] when referencing video points, and cite "
        "reference filenames when referencing attached documents.\n"
        "2. Use conversation history to resolve follow-up pronouns ('it', 'that', 'second point').\n"
        "3. If neither the excerpts nor attached references cover the question at all, reply clearly: "
        f'"{NOT_FOUND_MESSAGE}"\n'
        "4. If transcript segments contain non-English phrasing, summarize the concept cleanly in English.\n"
        "5. Format answers cleanly using clear headings, concise paragraphs, and numbered or bulleted lists without cluttering text with raw asterisks.\n"
        "6. Only include a Mermaid diagram when the student explicitly asks for a diagram/flowchart/mindmap; when included, wrap it in ```mermaid using flowchart TD, plain ASCII arrows (-->), and quoted labels like A[\"Concept\"] without HTML tags like <b> or <br/>.\n"
        "7. Do not invent facts, external claims, or fake sources."
    )

    user_prompt = (
        f"Lecture Title: {video_title}\n"
        f"{desc_line}\n"
        f"Retrieved Transcript Excerpts:\n{context_text}{ref_section}\n\n"
        f"Student Question: {question}\n\n"
        "Answer:"
    )

    messages = [{"role": "system", "content": system_prompt}]
    if history:
        for turn in history[-8:]:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": user_prompt})
    return messages


def _build_general_messages(
    question: str,
    history: Optional[list[dict]] = None,
    user_name: Optional[str] = None,
    references_context: Optional[str] = None,
) -> list[dict]:
    """Build system/history/user chat messages for general Q&A and attached reference chat."""
    student_line = f"You are tutoring student {user_name}. " if user_name else ""
    has_refs = bool(references_context and references_context.strip())
    ref_rule = (
        "4. When Attached Reference Documents are provided below, ground your answer primarily in them and cite filenames/pages clearly.\n"
        if has_refs
        else "4. Do not claim to reference an uploaded lecture video or invent video timestamps.\n"
    )
    system_prompt = (
        f"You are LectureAI, an expert, friendly AI Teaching Assistant. {student_line}"
        "Help students across subjects such as Python, Java, DBMS, AI, Machine Learning, "
        "Computer Networks, Data Structures, and Mathematics.\n"
        "Guidelines:\n"
        "1. Use prior conversation turns to keep full context across follow-up questions.\n"
        "2. Explain concepts clearly with concrete examples, clean headings, and bulleted/numbered lists without cluttering text with raw asterisks.\n"
        "3. Only include a Mermaid diagram when the student explicitly asks for a diagram/flowchart/visual map; when included, wrap it in ```mermaid using flowchart TD, plain ASCII arrows (-->), and quoted labels like A[\"Concept\"] without HTML tags like <b> or <br/>.\n"
        f"{ref_rule}"
    )

    user_content = (
        f"Attached Reference Documents:\n{references_context}\n\nStudent Question: {question}"
        if has_refs
        else question
    )

    messages = [{"role": "system", "content": system_prompt}]
    if history:
        for turn in history[-8:]:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": user_content})
    return messages


def _format_sources(video_title: str, relevant_matches: list[dict]) -> list[dict]:
    return [
        {
            "chunk_id": m["chunk_id"],
            "video_id": m["video_id"],
            "video_title": video_title,
            "text": m["text"],
            "start_time": m["start_time"],
            "end_time": m["end_time"],
            "similarity_score": m["similarity_score"],
            "relevance_pct": m.get("relevance_pct"),
        }
        for m in relevant_matches
    ]


def _call_groq_chat(messages: list[dict], temperature: float) -> str:
    """Invoke Groq chat completions without streaming and return the full answer text."""
    client = _get_groq_client()
    try:
        completion = client.chat.completions.create(
            model=ANSWER_MODEL,
            messages=messages,
            temperature=temperature,
            max_tokens=LLM_MAX_TOKENS,
            stream=False,
        )
    except Exception as exc:
        raise RAGGenerationError(f"Groq answer generation failed: {exc}") from exc

    choices = getattr(completion, "choices", None) or []
    if not choices:
        raise RAGGenerationError("Groq returned no completion choices.")

    answer_text = (choices[0].message.content or "").strip()
    if not answer_text:
        raise RAGGenerationError("Groq answer model returned an empty response.")
    return answer_text


def _stream_groq_chat(messages: list[dict], temperature: float) -> Iterator[str]:
    """Stream token deltas from Groq chat completions."""
    client = _get_groq_client()
    try:
        stream = client.chat.completions.create(
            model=ANSWER_MODEL,
            messages=messages,
            temperature=temperature,
            max_tokens=LLM_MAX_TOKENS,
            stream=True,
        )
        emitted_any = False
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            token = getattr(delta, "content", None) if delta else None
            if token:
                emitted_any = True
                yield token
        if not emitted_any:
            raise RAGGenerationError("Groq answer model returned an empty stream.")
    except RAGGenerationError:
        raise
    except Exception as exc:
        raise RAGGenerationError(f"Groq streaming generation failed: {exc}") from exc


def generate_rag_answer(
    video_id: str,
    video_title: str,
    question: str,
    top_k: int = 5,
    history: Optional[list[dict]] = None,
    allow_general_fallback: bool = False,
    user_id: Optional[str] = None,
    user_name: Optional[str] = None,
    video_description: Optional[str] = None,
    references_context: Optional[str] = None,
) -> dict:
    """
    Execute the RAG pipeline for a single user-owned video + attached references
    using FastEmbed + Supabase pgvector hybrid search and Groq LLM.
    """
    casual_reply = match_casual_conversation(question, user_name=user_name)
    if casual_reply is not None:
        return {
            "mode": "general",
            "answer": casual_reply,
            "source_video_title": None,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }

    relevant_matches = _retrieve_relevant_video_matches(
        video_id=video_id,
        question=question,
        top_k=top_k,
        history=history,
        user_id=user_id,
    )

    has_refs = bool(references_context and references_context.strip())
    if not relevant_matches:
        if has_refs or (allow_general_fallback and not is_explicit_video_question(question)):
            return generate_general_educational_answer(
                question=question,
                history=history,
                user_name=user_name,
                references_context=references_context,
            )
        return {
            "mode": "video",
            "answer": NOT_FOUND_MESSAGE,
            "source_video_title": video_title,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }

    messages = _build_video_messages(
        video_title=video_title,
        relevant_matches=relevant_matches,
        question=question,
        history=history,
        user_name=user_name,
        video_description=video_description,
        references_context=references_context,
    )
    answer_text = _call_groq_chat(messages, temperature=0.1)

    top_match = relevant_matches[0]
    if NOT_FOUND_MESSAGE.lower() in answer_text.lower():
        if has_refs or (allow_general_fallback and not is_explicit_video_question(question)):
            return generate_general_educational_answer(
                question=question,
                history=history,
                user_name=user_name,
                references_context=references_context,
            )
        return {
            "mode": "video",
            "answer": NOT_FOUND_MESSAGE,
            "source_video_title": video_title,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }

    return {
        "mode": "video",
        "answer": answer_text,
        "source_video_title": video_title,
        "relevant_transcript": top_match["text"],
        "start_timestamp": top_match["start_time"],
        "end_timestamp": top_match["end_time"],
        "model": ANSWER_MODEL,
        "sources": _format_sources(video_title, relevant_matches),
    }


def generate_general_educational_answer(
    question: str,
    history: Optional[list[dict]] = None,
    user_name: Optional[str] = None,
    references_context: Optional[str] = None,
) -> dict:
    """Answer greetings, attached reference queries, and general educational questions."""
    casual_reply = (
        None
        if (references_context and references_context.strip())
        else match_casual_conversation(question, user_name=user_name)
    )
    if casual_reply is not None:
        return {
            "mode": "general",
            "answer": casual_reply,
            "source_video_title": None,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }

    messages = _build_general_messages(
        question=question,
        history=history,
        user_name=user_name,
        references_context=references_context,
    )
    answer_text = _call_groq_chat(messages, temperature=0.3)

    return {
        "mode": "general",
        "answer": answer_text,
        "source_video_title": None,
        "relevant_transcript": "",
        "start_timestamp": None,
        "end_timestamp": None,
        "model": ANSWER_MODEL,
        "sources": [],
    }


def stream_general_educational_answer(
    question: str,
    history: Optional[list[dict]] = None,
    user_name: Optional[str] = None,
    references_context: Optional[str] = None,
) -> Iterator[dict]:
    """Stream general / reference-grounded answer events (meta, token..., done) from Groq."""
    casual_reply = (
        None
        if (references_context and references_context.strip())
        else match_casual_conversation(question, user_name=user_name)
    )
    if casual_reply is not None:
        yield {
            "event": "meta",
            "mode": "general",
            "model": ANSWER_MODEL,
            "sources": [],
        }
        yield {"event": "token", "text": casual_reply}
        yield {
            "event": "done",
            "mode": "general",
            "answer": casual_reply,
            "source_video_title": None,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }
        return

    messages = _build_general_messages(
        question=question,
        history=history,
        user_name=user_name,
        references_context=references_context,
    )

    yield {
        "event": "meta",
        "mode": "general",
        "model": ANSWER_MODEL,
        "sources": [],
    }

    chunks_acc: list[str] = []
    for token in _stream_groq_chat(messages, temperature=0.3):
        chunks_acc.append(token)
        yield {"event": "token", "text": token}

    answer_text = "".join(chunks_acc).strip()
    if not answer_text:
        raise RAGGenerationError("Groq answer model returned an empty response.")

    yield {
        "event": "done",
        "mode": "general",
        "answer": answer_text,
        "source_video_title": None,
        "relevant_transcript": "",
        "start_timestamp": None,
        "end_timestamp": None,
        "model": ANSWER_MODEL,
        "sources": [],
    }


def stream_rag_answer(
    video_id: str,
    video_title: str,
    question: str,
    top_k: int = 5,
    history: Optional[list[dict]] = None,
    allow_general_fallback: bool = False,
    user_id: Optional[str] = None,
    user_name: Optional[str] = None,
    video_description: Optional[str] = None,
    references_context: Optional[str] = None,
) -> Iterator[dict]:
    """Stream RAG answer events while strictly preserving context, references, and anti-hallucination."""
    casual_reply = match_casual_conversation(question, user_name=user_name)
    if casual_reply is not None:
        yield {
            "event": "meta",
            "mode": "general",
            "model": ANSWER_MODEL,
            "sources": [],
        }
        yield {"event": "token", "text": casual_reply}
        yield {
            "event": "done",
            "mode": "general",
            "answer": casual_reply,
            "source_video_title": None,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }
        return

    relevant_matches = _retrieve_relevant_video_matches(
        video_id=video_id,
        question=question,
        top_k=top_k,
        history=history,
        user_id=user_id,
    )

    has_refs = bool(references_context and references_context.strip())
    if not relevant_matches:
        if has_refs or (allow_general_fallback and not is_explicit_video_question(question)):
            yield from stream_general_educational_answer(
                question=question,
                history=history,
                user_name=user_name,
                references_context=references_context,
            )
            return
        yield {
            "event": "meta",
            "mode": "video",
            "source_video_title": video_title,
            "model": ANSWER_MODEL,
            "sources": [],
        }
        yield {"event": "token", "text": NOT_FOUND_MESSAGE}
        yield {
            "event": "done",
            "mode": "video",
            "answer": NOT_FOUND_MESSAGE,
            "source_video_title": video_title,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }
        return

    sources = _format_sources(video_title, relevant_matches)
    top_match = relevant_matches[0]
    messages = _build_video_messages(
        video_title=video_title,
        relevant_matches=relevant_matches,
        question=question,
        history=history,
        user_name=user_name,
        video_description=video_description,
        references_context=references_context,
    )

    yield {
        "event": "meta",
        "mode": "video",
        "source_video_title": video_title,
        "model": ANSWER_MODEL,
        "sources": sources,
    }

    chunks_acc: list[str] = []
    for token in _stream_groq_chat(messages, temperature=0.1):
        chunks_acc.append(token)
        yield {"event": "token", "text": token}

    answer_text = "".join(chunks_acc).strip()
    if not answer_text:
        raise RAGGenerationError("Groq answer model returned an empty response.")

    if NOT_FOUND_MESSAGE.lower() in answer_text.lower():
        if has_refs or (allow_general_fallback and not is_explicit_video_question(question)):
            yield {"event": "reset", "mode": "general", "sources": []}
            yield from stream_general_educational_answer(
                question=question,
                history=history,
                user_name=user_name,
                references_context=references_context,
            )
            return
        yield {
            "event": "replace",
            "mode": "video",
            "answer": NOT_FOUND_MESSAGE,
            "sources": [],
        }
        yield {
            "event": "done",
            "mode": "video",
            "answer": NOT_FOUND_MESSAGE,
            "source_video_title": video_title,
            "relevant_transcript": "",
            "start_timestamp": None,
            "end_timestamp": None,
            "model": ANSWER_MODEL,
            "sources": [],
        }
        return

    yield {
        "event": "done",
        "mode": "video",
        "answer": answer_text,
        "source_video_title": video_title,
        "relevant_transcript": top_match["text"],
        "start_timestamp": top_match["start_time"],
        "end_timestamp": top_match["end_time"],
        "model": ANSWER_MODEL,
        "sources": sources,
    }
