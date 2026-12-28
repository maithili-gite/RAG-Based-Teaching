import json
import logging
import re
from typing import Optional

from groq import Groq

from app.config import settings
from app.services.notes import (
    NotesGenerationError,
    _condense_transcript,
    _filter_transcript_for_topic,
    build_audio_target_moments,
    extract_lecture_keyframes,
    generate_structured_study_notes,
)
from app.services.references import select_relevant_reference_excerpts

logger = logging.getLogger(__name__)


class InteractiveWidgetError(Exception):
    """Raised when in-chat interactive quiz, flashcard, game, or slide generation fails."""


def _clean_text(val: str) -> str:
    return str(val or "").replace("**", "").replace("__", "").strip()


def _extract_topic_phrase(question: str) -> str:
    cleaned = re.sub(
        r"\b(ask me|give me|create|generate|make|start|play|show|extract|some|another|more|new|next|different|again|one more|an?|the|with|about|for|on|of|from|related to|based on|interactive|practice|quick|fun|study|this video|the video|this lecture|the lecture|this pdf|attached|notes|mcqs?|multiple choice|questions?|quiz(?:zes)?|test me|flashcards?|flip cards?|revision cards?|match(?:ing)? game|pair game|true\s*(?:or|/)\s*false|lightning game|game|slides?|slide deck|diagrams?)\b",
        " ",
        question or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ?!.,:-")
    return cleaned[:100]


def detect_chat_activity_request(question: str) -> Optional[dict]:
    """
    Detect requests for playable in-chat learning activities across natural phrasings
    (e.g. 'give me another quiz', 'ask me mcq', 'play a game', 'flashcards', 'true/false').
    """
    q = (question or "").strip()
    if not q:
        return None
    low = q.lower()

    # Do not intercept result-review messages or pure definitional queries
    if re.search(r"\b(quiz result|game result|scored\s+\d+/\d+|explain the concepts i should revise)\b", low):
        return None
    if re.match(r"^(?:what|why|how|define)\s+(?:is|are|does)\s+(?:a\s+)?(?:quiz|mcq|flashcard|game)\b", low):
        return None

    # Do not intercept PDF export commands (handled by detect_topic_pdf_request)
    if "pdf" in low and re.search(
        r"\b(extract|generate|create|export|download|make|build|save)\b", low
    ):
        return None

    topic = _extract_topic_phrase(q)

    if re.search(r"\b(true\s*(?:or|/)\s*false|lightning\s+game|rapid\s*fire|t\s*/\s*f\s+game)\b", low):
        return {"kind": "true_false", "topic": topic}

    if re.search(
        r"\b(match(?:ing)?\s+(?:game|pairs?)|pair\s+game|(?:play|start|another|new|fun)\s+(?:a\s+|an\s+|another\s+)?(?:study\s+|concept\s+|word\s+|learning\s+)?game|let'?s\s+play)\b",
        low,
    ):
        return {"kind": "match_game", "topic": topic}

    if re.search(r"\b(flashcards?|flip\s+cards?|revision\s+cards?)\b", low):
        return {"kind": "flashcards", "topic": topic}

    if re.search(
        r"\b(mcqs?|multiple[\s-]choice|quiz(?:zes)?|test\s+me|practice\s+questions?|(?:ask|give)\s+me\s+(?:\w+\s+){0,3}questions?)\b",
        low,
    ):
        return {"kind": "quiz", "topic": topic}

    if re.search(
        r"\b(extract|show|get|create|generate)\s+(?:\w+\s+){0,2}slides?\b",
        low,
    ):
        return {"kind": "slides_pack", "topic": topic}

    return None


def _build_grounding_material(
    topic: str,
    video_row: Optional[dict],
    references: Optional[list[dict]],
    history: Optional[list[dict]],
) -> tuple[str, str, Optional[dict]]:
    """Collect grounded lecture transcript, reference passages, and recent discussion."""
    title = topic or (video_row.get("title") if video_row else None) or "Study Challenge"
    parts: list[str] = []
    transcript_data = None

    if video_row and video_row.get("transcript_json"):
        raw_tj = video_row["transcript_json"]
        transcript_data = json.loads(raw_tj) if isinstance(raw_tj, str) else raw_tj
        if transcript_data:
            excerpt = (
                _filter_transcript_for_topic(transcript_data, topic, max_chars=4200)
                if topic
                else _condense_transcript(transcript_data, max_chars=4600)
            )
            if excerpt:
                parts.append(
                    f"Lecture Video ({video_row.get('title') or 'Lecture'}) Transcript:\n{excerpt}"
                )

    if references:
        ref_txt = select_relevant_reference_excerpts(
            topic or title, references, max_chars=2200
        )
        if ref_txt:
            parts.append(f"Attached Reference Documents:\n{ref_txt}")

    if not parts and history:
        recent = [
            f"{t['role'].upper()}: {t['content'][:500]}"
            for t in history[-4:]
            if (t.get("content") or "").strip()
        ]
        if recent:
            parts.append("Recent Chat Context:\n" + "\n".join(recent))

    return title, "\n\n".join(parts).strip(), transcript_data


def _parse_json_safe(raw: str) -> dict:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def generate_interactive_chat_widget(
    kind: str,
    topic: str = "",
    video_row: Optional[dict] = None,
    references: Optional[list[dict]] = None,
    history: Optional[list[dict]] = None,
) -> tuple[str, dict]:
    """
    Generate an interactive in-chat activity (MCQ quiz, flashcards, match game,
    true/false challenge, or presentation slide pack) with scoreable metadata.
    """
    title, source_material, transcript_data = _build_grounding_material(
        topic=topic,
        video_row=video_row,
        references=references,
        history=history,
    )

    if kind == "slides_pack":
        if not video_row or not transcript_data:
            raise InteractiveWidgetError(
                "Select a transcribed lecture video first to extract visual slides directly in chat."
            )
        try:
            notes = generate_structured_study_notes(
                video_title=video_row.get("title") or title,
                transcript_data=transcript_data,
                video_description=video_row.get("description") or "",
            )
            moments = build_audio_target_moments(
                notes=notes, transcript_data=transcript_data, count=4
            )
            keyframes = extract_lecture_keyframes(
                storage_path=video_row.get("storage_path") or "",
                video_url=video_row.get("video_url") or "",
                duration=video_row.get("duration"),
                transcript_data=transcript_data,
                target_moments=moments,
                count=4,
            )
        except NotesGenerationError as exc:
            raise InteractiveWidgetError(str(exc)) from exc

        intro = (
            f"### Visual Slides & Concept Diagram: {video_row.get('title') or title}\n\n"
            f"{notes.get('summary') or ''}"
        ).strip()
        widget = {
            "type": "slides_pack",
            "title": f"{video_row.get('title') or title} — Visual Slides",
            "diagram_title": notes.get("diagram_title") or "Concept Flow",
            "diagram_image_base64": notes.get("diagram_image_base64") or "",
            "keyframes": keyframes,
        }
        return intro, {"interactive_widget": widget}

    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise InteractiveWidgetError("GROQ_API_KEY is not configured.")

    prompts = {
        "quiz": (
            'Return ONLY valid JSON: {"title": "short quiz title", "questions": [4-5 objects '
            '{"question": "clear question in English", "options": ["opt A", "opt B", "opt C", "opt D"], '
            '"correct_index": 0, "explanation": "1 concise sentence", "timestamp": "MM:SS or empty"}]}'
        ),
        "flashcards": (
            'Return ONLY valid JSON: {"title": "short deck title", "cards": [5 objects '
            '{"front": "concise active-recall prompt", "back": "1-2 clear English sentences", "timestamp": "MM:SS or empty"}]}'
        ),
        "match_game": (
            'Return ONLY valid JSON: {"title": "Match the Concept Pairs", "pairs": [5 objects '
            '{"id": "p1", "term": "2-4 word concept or tag", "match": "5-12 word concise definition"}]}'
        ),
        "true_false": (
            'Return ONLY valid JSON: {"title": "True or False Challenge", "rounds": [5 objects '
            '{"statement": "clear 1-sentence claim (mix true and false)", "is_true": true, '
            '"explanation": "1 concise sentence", "timestamp": "MM:SS or empty"}]}'
        ),
    }

    system_prompt = (
        "You are LectureAI creating a fun, accurate interactive study activity in clean ENGLISH ONLY "
        "(translate any Hindi/Hinglish speech cleanly into English, never use markdown stars **).\n"
        + prompts[kind]
    )
    recent_history_hint = ""
    if history:
        prior_qs = [
            f"- {t['content'][:160]}"
            for t in history[-4:]
            if t.get("role") in ("user", "assistant") and (t.get("content") or "").strip()
        ]
        if prior_qs:
            recent_history_hint = (
                "\nGenerate fresh questions/items (do not repeat identical questions from recent turns).\n"
            )

    user_prompt = (
        f"Topic: {title}\n"
        f"{recent_history_hint}\n"
        + (
            f"Grounded Source Material (use ONLY accurate facts & timestamps from this):\n{source_material}\n\n"
            if source_material
            else "No video/reference attached; create an accurate educational challenge on this topic.\n\n"
        )
        + "Return valid complete JSON:"
    )

    client = Groq(api_key=api_key)
    try:
        completion = client.chat.completions.create(
            model=settings.groq_chat_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=850,
            stream=False,
        )
    except Exception as exc:
        raise InteractiveWidgetError(f"Groq activity generation failed: {exc}") from exc

    raw_content = (
        completion.choices[0].message.content
        if getattr(completion, "choices", None)
        else ""
    ) or ""
    parsed = _parse_json_safe(raw_content)

    if kind == "quiz":
        questions = []
        for q in parsed.get("questions") or []:
            opts = [_clean_text(o)[:120] for o in (q.get("options") or []) if _clean_text(o)]
            if isinstance(q, dict) and q.get("question") and len(opts) >= 2:
                try:
                    c_idx = max(0, min(len(opts) - 1, int(q.get("correct_index", 0))))
                except Exception:
                    c_idx = 0
                questions.append(
                    {
                        "question": _clean_text(q["question"]),
                        "options": opts[:4],
                        "correct_index": c_idx,
                        "explanation": _clean_text(q.get("explanation") or ""),
                        "timestamp": _clean_text(q.get("timestamp") or ""),
                    }
                )
        if not questions:
            raise InteractiveWidgetError("Could not generate valid MCQ questions. Try again.")
        widget = {
            "type": "quiz",
            "title": _clean_text(parsed.get("title") or f"{title} — MCQ Quiz"),
            "questions": questions[:5],
        }
        intro = f"Interactive MCQ Quiz ready ({len(widget['questions'])} questions). Select options below to check answers and see your score!"
        return intro, {"interactive_widget": widget}

    if kind == "flashcards":
        cards = []
        for c in parsed.get("cards") or []:
            if isinstance(c, dict) and c.get("front") and c.get("back"):
                cards.append(
                    {
                        "front": _clean_text(c["front"]),
                        "back": _clean_text(c["back"]),
                        "timestamp": _clean_text(c.get("timestamp") or ""),
                    }
                )
        if not cards:
            raise InteractiveWidgetError("Could not generate flashcards. Try again.")
        widget = {
            "type": "flashcards",
            "title": _clean_text(parsed.get("title") or f"{title} — Flashcards"),
            "cards": cards[:6],
        }
        intro = f"Interactive Flashcard Deck ready ({len(widget['cards'])} cards). Click a card to flip and track mastery!"
        return intro, {"interactive_widget": widget}

    if kind == "match_game":
        pairs = []
        for idx, p in enumerate(parsed.get("pairs") or [], start=1):
            if isinstance(p, dict) and p.get("term") and p.get("match"):
                pairs.append(
                    {
                        "id": str(p.get("id") or f"p{idx}"),
                        "term": _clean_text(p["term"])[:55],
                        "match": _clean_text(p["match"])[:130],
                    }
                )
        if len(pairs) < 2:
            raise InteractiveWidgetError("Could not generate Match Game pairs. Try again.")
        widget = {
            "type": "match_game",
            "title": _clean_text(parsed.get("title") or f"{title} — Match Pairs Game"),
            "pairs": pairs[:6],
        }
        intro = "Play Match the Pairs below! Click a term on the left, then click its matching definition on the right."
        return intro, {"interactive_widget": widget}

    # true_false
    rounds = []
    for r in parsed.get("rounds") or []:
        if isinstance(r, dict) and r.get("statement"):
            rounds.append(
                {
                    "statement": _clean_text(r["statement"]),
                    "is_true": bool(r.get("is_true")),
                    "explanation": _clean_text(r.get("explanation") or ""),
                    "timestamp": _clean_text(r.get("timestamp") or ""),
                }
            )
    if not rounds:
        raise InteractiveWidgetError("Could not generate True/False game rounds. Try again.")
    widget = {
        "type": "true_false",
        "title": _clean_text(parsed.get("title") or f"{title} — True or False Game"),
        "rounds": rounds[:6],
    }
    intro = "Play the True or False Lightning Challenge below! Score points for each correct answer."
    return intro, {"interactive_widget": widget}
