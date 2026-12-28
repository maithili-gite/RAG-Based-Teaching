import logging
from pathlib import Path
from typing import Any

from groq import Groq

from app.config import settings

logger = logging.getLogger(__name__)


class TranscriptionError(Exception):
    """Raised when Groq Whisper speech-to-text transcription fails."""


def _get_groq_client() -> Groq:
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise TranscriptionError(
            "GROQ_API_KEY is not configured. Set it in your environment variables."
        )
    return Groq(api_key=api_key)


def _extract_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def transcribe_audio_with_whisper(
    video_id: str,
    audio_path: Path,
) -> dict:
    """
    Transcribe an extracted 16 kHz mono MP3 file via Groq Whisper
    (`whisper-large-v3-turbo`), returning timestamped segments in the format:
    {"video_id", "model", "language", "text", "segments": [{"id", "start", "end", "text"}]}.
    """
    if not audio_path.exists():
        raise TranscriptionError(f"Extracted audio file not found: {audio_path}")

    model_name = settings.groq_whisper_model
    client = _get_groq_client()

    try:
        logger.info(
            "Sending audio for video %s to Groq Whisper (%s)",
            video_id,
            model_name,
        )
        with open(audio_path, "rb") as audio_file:
            response = client.audio.transcriptions.create(
                file=(audio_path.name, audio_file),
                model=model_name,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
    except Exception as exc:
        logger.exception("Groq Whisper transcription failed for video %s", video_id)
        raise TranscriptionError(f"Groq Whisper transcription failed: {exc}") from exc

    raw_segments = _extract_attr(response, "segments") or []
    segments: list[dict] = []
    full_text_parts: list[str] = []

    for idx, seg in enumerate(raw_segments):
        clean_seg_text = str(_extract_attr(seg, "text", "") or "").strip()
        if not clean_seg_text:
            continue
        start_val = float(_extract_attr(seg, "start", 0.0) or 0.0)
        end_val = float(_extract_attr(seg, "end", start_val) or start_val)
        if end_val < start_val:
            end_val = start_val
        segments.append(
            {
                "id": idx,
                "start": round(start_val, 2),
                "end": round(end_val, 2),
                "text": clean_seg_text,
            }
        )
        full_text_parts.append(clean_seg_text)

    full_text = (
        str(_extract_attr(response, "text", "") or "").strip()
        or " ".join(full_text_parts).strip()
    )
    language = str(_extract_attr(response, "language", "unknown") or "unknown")

    transcript_payload = {
        "video_id": video_id,
        "model": model_name,
        "language": language,
        "text": full_text,
        "segments": segments,
    }

    logger.info(
        "Completed Groq Whisper %s transcription for video %s: %d segments (lang=%s)",
        model_name,
        video_id,
        len(segments),
        language,
    )
    return transcript_payload
