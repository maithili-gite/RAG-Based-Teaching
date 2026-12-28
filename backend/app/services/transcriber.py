import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from groq import Groq

from app.config import settings
from app.services.video_processor import split_audio_for_groq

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


def _has_significant_non_latin(text: str) -> bool:
    """Return True if text contains substantial non-Latin script (e.g. Devanagari)."""
    if not text:
        return False
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    non_latin = sum(1 for ch in letters if ord(ch) > 127)
    return (non_latin / len(letters)) > 0.12


def _parse_segments(
    raw_segments: list[Any],
    offset_seconds: float = 0.0,
) -> tuple[list[dict], list[str]]:
    segments: list[dict] = []
    full_text_parts: list[str] = []
    for idx, seg in enumerate(raw_segments):
        clean_seg_text = str(_extract_attr(seg, "text", "") or "").strip()
        if not clean_seg_text:
            continue
        start_val = float(_extract_attr(seg, "start", 0.0) or 0.0) + offset_seconds
        end_val = float(_extract_attr(seg, "end", 0.0) or 0.0) + offset_seconds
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
    return segments, full_text_parts


def _transcribe_single_chunk(
    chunk_idx: int,
    offset_seconds: float,
    chunk_path: Path,
) -> dict:
    """Transcribe (and auto-translate if non-English) a single audio chunk via Groq."""
    model_name = settings.groq_whisper_model
    client = _get_groq_client()

    with open(chunk_path, "rb") as audio_file:
        response = client.audio.transcriptions.create(
            file=(chunk_path.name, audio_file),
            model=model_name,
            response_format="verbose_json",
            timestamp_granularities=["segment"],
        )

    raw_segments = _extract_attr(response, "segments") or []
    segments, full_text_parts = _parse_segments(raw_segments, offset_seconds=offset_seconds)
    full_text = (
        str(_extract_attr(response, "text", "") or "").strip()
        or " ".join(full_text_parts).strip()
    )
    language = str(_extract_attr(response, "language", "unknown") or "unknown")
    is_english_lang = language.lower() in ("en", "english")

    if not is_english_lang or _has_significant_non_latin(full_text):
        try:
            with open(chunk_path, "rb") as audio_file:
                trans_resp = client.audio.translations.create(
                    file=(chunk_path.name, audio_file),
                    model="whisper-large-v3",
                    response_format="verbose_json",
                )
            trans_raw_segs = _extract_attr(trans_resp, "segments") or []
            trans_segs, trans_parts = _parse_segments(
                trans_raw_segs, offset_seconds=offset_seconds
            )
            trans_text = (
                str(_extract_attr(trans_resp, "text", "") or "").strip()
                or " ".join(trans_parts).strip()
            )
            if trans_segs and trans_text:
                segments = trans_segs
                full_text = trans_text
                model_name = f"{model_name} + whisper-large-v3 (en)"
        except Exception as trans_exc:
            logger.warning(
                "English translation fallback skipped for chunk %d: %s",
                chunk_idx,
                trans_exc,
            )

    return {
        "chunk_idx": chunk_idx,
        "model": model_name,
        "language": language,
        "text": full_text,
        "segments": segments,
    }


def transcribe_audio_with_whisper(
    video_id: str,
    audio_path: Path,
) -> dict:
    """
    Transcribe short or 1-2+ hour lecture audio via Groq Whisper:
    - Splits lectures > 15 minutes into stream-copied 15-min MP3 chunks (~2.7 MB each).
    - Transcribes up to 3 chunks concurrently via ThreadPoolExecutor (3x faster).
    - Automatically shifts timestamps per chunk and translates non-English lectures to English.
    """
    if not audio_path.exists():
        raise TranscriptionError(f"Extracted audio file not found: {audio_path}")

    chunks, temp_part_files = split_audio_for_groq(audio_path, segment_seconds=900)

    try:
        logger.info(
            "Transcribing video %s across %d audio chunk(s) with Groq Whisper",
            video_id,
            len(chunks),
        )
        if len(chunks) == 1:
            chunk_results = [_transcribe_single_chunk(0, chunks[0][0], chunks[0][1])]
        else:
            max_workers = min(3, len(chunks))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [
                    pool.submit(_transcribe_single_chunk, idx, offset, path)
                    for idx, (offset, path) in enumerate(chunks)
                ]
                chunk_results = [f.result() for f in futures]
    except Exception as exc:
        logger.exception("Groq Whisper transcription failed for video %s", video_id)
        raise TranscriptionError(f"Groq Whisper transcription failed: {exc}") from exc
    finally:
        if temp_part_files:
            shutil.rmtree(temp_part_files[0].parent, ignore_errors=True)

    chunk_results.sort(key=lambda r: r["chunk_idx"])
    merged_segments: list[dict] = []
    merged_texts: list[str] = []
    seg_id = 0
    for res in chunk_results:
        if res["text"]:
            merged_texts.append(res["text"])
        for seg in res["segments"]:
            merged_segments.append(
                {
                    "id": seg_id,
                    "start": seg["start"],
                    "end": seg["end"],
                    "text": seg["text"],
                }
            )
            seg_id += 1

    primary = chunk_results[0]
    transcript_payload = {
        "video_id": video_id,
        "model": primary["model"],
        "language": primary["language"],
        "text": " ".join(merged_texts).strip(),
        "segments": merged_segments,
    }

    logger.info(
        "Completed Groq Whisper %s transcription for video %s: %d segments across %d chunks (lang=%s)",
        primary["model"],
        video_id,
        len(merged_segments),
        len(chunks),
        primary["language"],
    )
    return transcript_payload
