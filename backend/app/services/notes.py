import base64
import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from fpdf import FPDF
from groq import Groq

from app.config import settings
from app.services.storage import get_playable_video_url

logger = logging.getLogger(__name__)


class NotesGenerationError(Exception):
    """Raised when study notes or PDF generation fails."""


def _pdf_safe(text: str) -> str:
    """Normalize common Unicode punctuation to Latin-1 safe characters for built-in FPDF fonts."""
    if not text:
        return ""
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "--",
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", "replace").decode("latin-1")


def _format_ts(seconds: Optional[float]) -> str:
    total = max(0, int(seconds or 0))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def _condense_transcript(transcript_data: dict, max_chars: int = 5500) -> str:
    """Sample transcript segments evenly across the lecture to fit LLM context/rate limits."""
    segments = transcript_data.get("segments") or []
    if not segments:
        return str(transcript_data.get("text") or "")[:max_chars]

    full_lines = [
        f"[{_format_ts(s.get('start'))}] {str(s.get('text') or '').strip()}"
        for s in segments
        if str(s.get("text") or "").strip()
    ]
    joined = "\n".join(full_lines)
    if len(joined) <= max_chars:
        return joined

    step = max(1, len(full_lines) // 35)
    sampled = full_lines[::step]
    result = "\n".join(sampled)
    return result[:max_chars]


def _parse_notes_json(raw_text: str, video_title: str) -> dict:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return {
                "summary": str(parsed.get("summary") or "").strip(),
                "key_concepts": [
                    str(x).strip()
                    for x in (parsed.get("key_concepts") or [])
                    if str(x).strip()
                ],
                "takeaways": [
                    str(x).strip()
                    for x in (parsed.get("takeaways") or [])
                    if str(x).strip()
                ],
                "mermaid_diagram": str(parsed.get("mermaid_diagram") or "").strip(),
            }
    except Exception:
        pass

    safe_title = re.sub(r'["\[\]]', "", video_title)[:40] or "Lecture"
    return {
        "summary": raw_text.strip(),
        "key_concepts": [],
        "takeaways": [],
        "mermaid_diagram": f'flowchart TD\n  A["{safe_title}"] --> B["Key Concepts"]\n  B --> C["Summary & Review"]',
    }


def generate_structured_study_notes(video_title: str, transcript_data: dict) -> dict:
    """Use Groq LLM to generate concise structured study notes + a Mermaid concept diagram."""
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    condensed = _condense_transcript(transcript_data)
    if not condensed.strip():
        raise NotesGenerationError("Transcript is empty; cannot generate notes.")

    system_prompt = (
        "You are an expert AI Teaching Assistant creating concise study notes from a lecture transcript. "
        "Return ONLY valid JSON with keys: "
        '"summary" (2-3 sentences), '
        '"key_concepts" (array of 4-5 short bullet strings), '
        '"takeaways" (array of 3-4 short exam/study takeaways), and '
        '"mermaid_diagram" (valid Mermaid flowchart TD string using simple alphanumeric node IDs like A, B, C and double-quoted labels, no parentheses inside unquoted labels).'
    )
    user_prompt = (
        f"Lecture Title: {video_title}\n\n"
        f"Transcript Excerpts:\n{condensed}\n\n"
        "Respond with JSON only:"
    )

    client = Groq(api_key=api_key)
    try:
        completion = client.chat.completions.create(
            model=settings.groq_chat_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=min(480, settings.llm_max_tokens),
            stream=False,
        )
    except Exception as exc:
        raise NotesGenerationError(f"Groq study notes generation failed: {exc}") from exc

    choices = getattr(completion, "choices", None) or []
    if not choices or not (choices[0].message.content or "").strip():
        raise NotesGenerationError("Groq returned empty study notes.")

    return _parse_notes_json(choices[0].message.content, video_title)


def extract_lecture_keyframes(
    storage_path: str,
    video_url: str,
    duration: Optional[float],
    transcript_data: Optional[dict] = None,
    count: int = 3,
) -> list[dict]:
    """
    Extract `count` lightweight JPEG keyframes directly via FFmpeg HTTP range seeking
    without downloading the full video file.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    stream_url = get_playable_video_url(storage_path or "", video_url or "")
    if not ffmpeg_bin or not stream_url:
        return []

    total_dur = float(duration or 0.0)
    if total_dur <= 0 and transcript_data:
        segs = transcript_data.get("segments") or []
        if segs:
            total_dur = float(segs[-1].get("end") or 0.0)

    if total_dur <= 2:
        timestamps = [1.0]
    else:
        fractions = [0.15, 0.5, 0.85][: max(1, count)]
        timestamps = [round(max(1.0, total_dur * frac), 1) for frac in fractions]

    keyframes: list[dict] = []
    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "keyframes"
    temp_dir.mkdir(parents=True, exist_ok=True)

    for idx, ts in enumerate(timestamps):
        out_jpg = temp_dir / f"frame_{idx}_{int(ts)}.jpg"
        try:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-ss",
                str(ts),
                "-i",
                stream_url,
                "-frames:v",
                "1",
                "-vf",
                "scale=640:-1",
                "-q:v",
                "4",
                str(out_jpg),
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if result.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 0:
                img_b64 = base64.b64encode(out_jpg.read_bytes()).decode("ascii")
                keyframes.append(
                    {
                        "timestamp": ts,
                        "label": _format_ts(ts),
                        "image_base64": img_b64,
                    }
                )
        except Exception as exc:
            logger.debug("Keyframe extraction skipped at %.1fs: %s", ts, exc)
        finally:
            out_jpg.unlink(missing_ok=True)

    return keyframes


def build_study_notes_pdf(
    video_title: str,
    notes: dict,
    keyframes: Optional[list[dict]] = None,
) -> bytes:
    """Render structured study notes and embedded lecture keyframes into a lightweight PDF."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header banner
    pdf.set_fill_color(13, 27, 42)
    pdf.rect(0, 0, 210, 28, "F")
    pdf.set_text_color(0, 224, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(14, 7)
    pdf.cell(0, 5, "RAG-BASED AI TEACHING ASSISTANT  |  STUDY NOTES", ln=1)

    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_x(14)
    pdf.cell(0, 9, _pdf_safe(video_title[:80]), ln=1)

    pdf.set_y(35)
    pdf.set_text_color(13, 27, 42)

    def section_heading(title: str) -> None:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(27, 38, 59)
        pdf.cell(0, 8, _pdf_safe(title), ln=1)
        pdf.set_draw_color(0, 224, 255)
        pdf.line(14, pdf.get_y(), 65, pdf.get_y())
        pdf.ln(3)
        pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "", 10.5)

    # Summary
    if notes.get("summary"):
        section_heading("Executive Summary")
        pdf.multi_cell(0, 6, _pdf_safe(notes["summary"]))

    # Key Concepts
    concepts = notes.get("key_concepts") or []
    if concepts:
        section_heading("Key Concepts")
        for item in concepts:
            pdf.multi_cell(0, 6, _pdf_safe(f"* {item}"))
            pdf.ln(1)

    # Takeaways
    takeaways = notes.get("takeaways") or []
    if takeaways:
        section_heading("Study Takeaways")
        for idx, item in enumerate(takeaways, start=1):
            pdf.multi_cell(0, 6, _pdf_safe(f"{idx}. {item}"))
            pdf.ln(1)

    # Lecture Keyframes
    frames = keyframes or []
    if frames:
        section_heading("Lecture Slide Keyframes")
        temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "pdf_imgs"
        temp_dir.mkdir(parents=True, exist_ok=True)
        for idx, kf in enumerate(frames):
            b64 = kf.get("image_base64") or ""
            if not b64:
                continue
            img_path = temp_dir / f"pdf_kf_{idx}.jpg"
            try:
                img_path.write_bytes(base64.b64decode(b64))
                if pdf.get_y() > 215:
                    pdf.add_page()
                pdf.set_font("Helvetica", "B", 9.5)
                pdf.cell(0, 6, _pdf_safe(f"Timestamp: {kf.get('label', '00:00')}"), ln=1)
                pdf.image(str(img_path), w=130)
                pdf.ln(4)
            except Exception as exc:
                logger.debug("Skipping keyframe image in PDF: %s", exc)
            finally:
                img_path.unlink(missing_ok=True)

    # Concept Flow (Mermaid source)
    mermaid_code = (notes.get("mermaid_diagram") or "").strip()
    if mermaid_code:
        section_heading("Concept Flow Diagram (Mermaid)")
        pdf.set_font("Courier", "", 9)
        pdf.set_fill_color(244, 247, 251)
        pdf.multi_cell(0, 5, _pdf_safe(mermaid_code), fill=True)

    return bytes(pdf.output())
