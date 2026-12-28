import json
import re
from pathlib import Path


class PreprocessingError(Exception):
    """Raised when transcript preprocessing or chunking fails."""


def clean_text(text: str) -> str:
    """Normalize whitespace while preserving meaningful educational content."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def clean_transcript_segments(segments: list[dict]) -> list[dict]:
    """
    Clean segment text, drop empty segments, and keep valid start/end timestamps.
    """
    cleaned = []
    for seg in segments:
        text = clean_text(seg.get("text", ""))
        if not text:
            continue
        start = round(float(seg.get("start", 0.0)), 2)
        end = round(float(seg.get("end", start)), 2)
        if end < start:
            end = start
        cleaned.append(
            {
                "start": start,
                "end": end,
                "text": text,
            }
        )
    return cleaned


def chunk_transcript_segments(
    video_id: str,
    segments: list[dict],
    max_chars: int = 1100,
    overlap_segments: int = 1,
) -> list[dict]:
    """
    Group cleaned Whisper segments into overlapping text chunks while preserving
    each chunk's exact start and end timestamps from its constituent segments.
    """
    if not segments:
        return []

    chunks: list[dict] = []
    n = len(segments)
    idx = 0
    chunk_index = 0

    while idx < n:
        current_segs = []
        current_len = 0
        cursor = idx

        while cursor < n:
            seg = segments[cursor]
            seg_len = len(seg["text"])
            projected = current_len + (1 if current_segs else 0) + seg_len

            if current_segs and projected > max_chars:
                break

            current_segs.append(seg)
            current_len = projected
            cursor += 1

        chunk_text = " ".join(s["text"] for s in current_segs)
        chunks.append(
            {
                "video_id": video_id,
                "chunk_id": f"{video_id}_chunk_{chunk_index}",
                "chunk_index": chunk_index,
                "text": chunk_text,
                "start_time": current_segs[0]["start"],
                "end_time": current_segs[-1]["end"],
            }
        )
        chunk_index += 1

        if cursor >= n:
            break

        step = max(1, len(current_segs) - overlap_segments)
        idx += step

    return chunks


def preprocess_and_chunk_transcript_data(
    video_id: str,
    transcript_data: dict,
    max_chars: int = 1100,
    overlap_segments: int = 1,
) -> list[dict]:
    """
    Clean and chunk an in-memory transcript dictionary (e.g. from PostgreSQL JSONB),
    preserving segment start/end timestamps.
    """
    if not transcript_data:
        raise PreprocessingError("Transcript data is empty or missing.")

    raw_segments = transcript_data.get("segments") or []
    cleaned_segments = clean_transcript_segments(raw_segments)
    if not cleaned_segments:
        fallback_text = clean_text(transcript_data.get("text", ""))
        if not fallback_text:
            raise PreprocessingError(
                "Transcript contains no meaningful text segments to chunk."
            )
        cleaned_segments = [{"start": 0.0, "end": 0.0, "text": fallback_text}]

    return chunk_transcript_segments(
        video_id=video_id,
        segments=cleaned_segments,
        max_chars=max_chars,
        overlap_segments=overlap_segments,
    )


def preprocess_and_chunk_transcript(
    video_id: str,
    transcript_path: Path,
    output_chunks_path: Path | None = None,
    max_chars: int = 1100,
    overlap_segments: int = 1,
) -> list[dict]:
    """File-based compatibility wrapper around preprocess_and_chunk_transcript_data."""
    if not transcript_path.exists():
        raise PreprocessingError(f"Transcript file not found: {transcript_path}")

    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            transcript_data = json.load(f)
    except Exception as exc:
        raise PreprocessingError(f"Failed to read transcript JSON: {exc}") from exc

    chunks = preprocess_and_chunk_transcript_data(
        video_id=video_id,
        transcript_data=transcript_data,
        max_chars=max_chars,
        overlap_segments=overlap_segments,
    )

    if output_chunks_path is not None:
        output_chunks_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_chunks_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "video_id": video_id,
                    "chunk_count": len(chunks),
                    "max_chars": max_chars,
                    "overlap_segments": overlap_segments,
                    "chunks": chunks,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )

    return chunks
