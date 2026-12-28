import base64
import io
import json
import logging
import re
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Optional

from fpdf import FPDF
from groq import Groq
from PIL import Image, ImageDraw, ImageFont

from app.config import settings
from app.services.storage import get_playable_video_url
from app.services.video_processor import get_ffmpeg_bin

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
        "\u2192": "->",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", "replace").decode("latin-1")


def _format_ts(seconds: Optional[float]) -> str:
    total = max(0, int(seconds or 0))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def _condense_transcript(transcript_data: dict, max_chars: int = 5800) -> str:
    """Sample transcript segments evenly across the lecture with [MM:SS] timestamps."""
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

    step = max(1, len(full_lines) // 40)
    sampled = full_lines[::step]
    return "\n".join(sampled)[:max_chars]


def _find_transcript_caption(transcript_data: Optional[dict], timestamp: float) -> str:
    """Return the spoken lecture snippet closest to `timestamp`."""
    if not transcript_data:
        return ""
    segments = transcript_data.get("segments") or []
    if not segments:
        return ""
    best = min(
        segments,
        key=lambda s: abs(float(s.get("start") or 0.0) - timestamp),
    )
    return str(best.get("text") or "").strip()


def _parse_notes_json(raw_text: str, video_title: str) -> dict:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            raw_steps = parsed.get("diagram_steps") or []
            steps: list[dict] = []
            for item in raw_steps:
                if isinstance(item, dict) and (item.get("title") or item.get("label")):
                    steps.append(
                        {
                            "title": str(item.get("title") or item.get("label")).strip()[:45],
                            "detail": str(item.get("detail") or item.get("description") or "").strip()[:110],
                        }
                    )
                elif isinstance(item, str) and item.strip():
                    steps.append({"title": item.strip()[:45], "detail": ""})

            return {
                "summary": str(parsed.get("summary") or "").strip(),
                "facts_from_video": [
                    str(x).strip()
                    for x in (parsed.get("facts_from_video") or parsed.get("key_concepts") or [])
                    if str(x).strip()
                ],
                "takeaways": [
                    str(x).strip()
                    for x in (parsed.get("takeaways") or [])
                    if str(x).strip()
                ],
                "diagram_title": str(parsed.get("diagram_title") or f"{video_title} — Concept Flow").strip(),
                "diagram_steps": steps[:5],
            }
    except Exception:
        pass

    return {
        "summary": raw_text.strip(),
        "facts_from_video": [],
        "takeaways": [],
        "diagram_title": f"{video_title} — Lecture Flow",
        "diagram_steps": [
            {"title": "Introduction", "detail": "Core topic overview from lecture"},
            {"title": "Key Concepts", "detail": "Definitions and mechanisms explained"},
            {"title": "Applications", "detail": "Examples and key takeaways"},
        ],
    }


def render_concept_diagram_png(
    video_title: str,
    diagram_title: str,
    diagram_steps: list[dict],
) -> str:
    """
    Render a real, crisp PNG flowchart/concept diagram using Pillow (`PIL`)
    and return its base64-encoded PNG string (used in UI preview AND embedded in PDF).
    """
    steps = diagram_steps or [
        {"title": video_title[:36] or "Lecture Overview", "detail": "Core concepts extracted from video"},
        {"title": "Core Mechanism", "detail": "Primary definitions and steps covered"},
        {"title": "Summary & Review", "detail": "Practical takeaways from the lecture"},
    ]
    steps = steps[:5]

    width = 880
    card_x = 60
    card_w = width - 120
    card_h = 92
    gap_h = 38
    header_h = 74
    bottom_pad = 32
    height = header_h + len(steps) * card_h + max(0, len(steps) - 1) * gap_h + bottom_pad

    img = Image.new("RGB", (width, height), (244, 247, 251))
    draw = ImageDraw.Draw(img)

    title_font = ImageFont.load_default(size=20)
    node_title_font = ImageFont.load_default(size=17)
    detail_font = ImageFont.load_default(size=14)
    badge_font = ImageFont.load_default(size=14)

    # Top header bar
    draw.rectangle([0, 0, width, 56], fill=(13, 27, 42))
    draw.text((28, 17), _pdf_safe(diagram_title[:68]), fill=(0, 224, 255), font=title_font)

    y = header_h
    for idx, step in enumerate(steps):
        is_last = idx == len(steps) - 1
        card_fill = (13, 27, 42) if is_last else (255, 255, 255)
        border_col = (0, 224, 255) if idx == 0 or is_last else (203, 213, 225)
        title_col = (255, 255, 255) if is_last else (13, 27, 42)
        detail_col = (203, 213, 225) if is_last else (71, 85, 105)

        draw.rounded_rectangle(
            [card_x, y, card_x + card_w, y + card_h],
            radius=12,
            fill=card_fill,
            outline=border_col,
            width=2,
        )

        # Step badge pill
        badge_x = card_x + 18
        badge_y = y + 24
        badge_bg = (0, 224, 255) if is_last else (13, 27, 42)
        badge_fg = (13, 27, 42) if is_last else (0, 224, 255)
        draw.rounded_rectangle(
            [badge_x, badge_y, badge_x + 42, badge_y + 42],
            radius=10,
            fill=badge_bg,
        )
        draw.text((badge_x + 11, badge_y + 12), f"{idx + 1:02d}", fill=badge_fg, font=badge_font)

        # Node title & wrapped detail
        text_x = badge_x + 58
        draw.text(
            (text_x, y + 16),
            _pdf_safe(step.get("title") or f"Step {idx + 1}"),
            fill=title_col,
            font=node_title_font,
        )
        detail_text = _pdf_safe(step.get("detail") or "")
        if detail_text:
            wrapped = textwrap.wrap(detail_text, width=72)[:2]
            for line_idx, line in enumerate(wrapped):
                draw.text(
                    (text_x, y + 43 + line_idx * 18),
                    line,
                    fill=detail_col,
                    font=detail_font,
                )

        # Arrow connector to next box
        if not is_last:
            cx = width // 2
            arrow_top = y + card_h + 2
            arrow_bot = y + card_h + gap_h - 4
            draw.line([(cx, arrow_top), (cx, arrow_bot - 6)], fill=(0, 168, 204), width=3)
            draw.polygon(
                [(cx - 7, arrow_bot - 8), (cx + 7, arrow_bot - 8), (cx, arrow_bot)],
                fill=(0, 168, 204),
            )

        y += card_h + gap_h

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generate_structured_study_notes(
    video_title: str,
    transcript_data: dict,
    video_description: str = "",
) -> dict:
    """
    Extract concrete timestamped facts, concepts, and a structured concept flow
    directly from the video transcript, and render a real PNG diagram image.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    condensed = _condense_transcript(transcript_data)
    if not condensed.strip():
        raise NotesGenerationError("Transcript is empty; cannot generate notes.")

    desc_line = f"Description: {video_description}\n" if video_description else ""
    system_prompt = (
        "You are an expert AI Teaching Assistant extracting study notes STRICTLY from a lecture transcript. "
        "Every fact and diagram step MUST come directly from the video transcript.\n"
        "Return ONLY valid JSON with these exact keys:\n"
        '- "summary": 2-3 sentence overview grounded in the video\n'
        '- "facts_from_video": array of 5-6 concrete facts, definitions, formulas, or examples from the video, prefixed with timestamp e.g. "[02:15] ..."\n'
        '- "takeaways": array of 3-4 concise exam/study takeaways from the video\n'
        '- "diagram_title": short title for the visual lecture flow diagram\n'
        '- "diagram_steps": array of 4-5 objects {"title": "...", "detail": "..."} representing the logical concept flow explained in the video'
    )
    user_prompt = (
        f"Lecture Title: {video_title}\n"
        f"{desc_line}\n"
        f"Timestamped Transcript:\n{condensed}\n\n"
        "Respond with valid JSON only:"
    )

    client = Groq(api_key=api_key)
    try:
        completion = client.chat.completions.create(
            model=settings.groq_chat_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.15,
            max_tokens=min(490, settings.llm_max_tokens),
            stream=False,
        )
    except Exception as exc:
        raise NotesGenerationError(f"Groq study notes generation failed: {exc}") from exc

    choices = getattr(completion, "choices", None) or []
    if not choices or not (choices[0].message.content or "").strip():
        raise NotesGenerationError("Groq returned empty study notes.")

    notes = _parse_notes_json(choices[0].message.content, video_title)
    notes["diagram_image_base64"] = render_concept_diagram_png(
        video_title=video_title,
        diagram_title=notes.get("diagram_title") or f"{video_title} — Concept Flow",
        diagram_steps=notes.get("diagram_steps") or [],
    )
    return notes


def extract_lecture_keyframes(
    storage_path: str,
    video_url: str,
    duration: Optional[float],
    transcript_data: Optional[dict] = None,
    count: int = 4,
) -> list[dict]:
    """
    Extract `count` real video slide/diagram keyframes directly via FFmpeg HTTP
    byte-range seeking, pairing each screenshot with the spoken transcript caption
    at that exact moment.
    """
    ffmpeg_bin = get_ffmpeg_bin()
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
        fractions = [0.12, 0.36, 0.62, 0.86][: max(1, count)]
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
                "scale=720:-1",
                "-q:v",
                "3",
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
                        "caption": _find_transcript_caption(transcript_data, ts),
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
    """
    Render structured video-extracted facts, real PNG concept diagram, and
    video slide/diagram keyframes into a clean PDF (with zero Mermaid code).
    """
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header banner
    pdf.set_fill_color(13, 27, 42)
    pdf.rect(0, 0, 210, 28, "F")
    pdf.set_text_color(0, 224, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(14, 7)
    pdf.cell(0, 5, "LECTUREAI  |  VIDEO-EXTRACTED STUDY NOTES & DIAGRAMS", ln=1)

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
        pdf.line(14, pdf.get_y(), 75, pdf.get_y())
        pdf.ln(3)
        pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "", 10.5)

    # Summary
    if notes.get("summary"):
        section_heading("Executive Summary")
        pdf.multi_cell(0, 6, _pdf_safe(notes["summary"]))

    # Facts extracted from video
    facts = notes.get("facts_from_video") or notes.get("key_concepts") or []
    if facts:
        section_heading("Key Facts Extracted From Video")
        for item in facts:
            pdf.multi_cell(0, 6, _pdf_safe(f"* {item}"))
            pdf.ln(1)

    # Real rendered concept diagram image (never raw Mermaid text)
    diagram_b64 = notes.get("diagram_image_base64") or ""
    if not diagram_b64 and notes.get("diagram_steps"):
        diagram_b64 = render_concept_diagram_png(
            video_title=video_title,
            diagram_title=notes.get("diagram_title") or f"{video_title} — Concept Flow",
            diagram_steps=notes.get("diagram_steps") or [],
        )

    if diagram_b64:
        temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "pdf_imgs"
        temp_dir.mkdir(parents=True, exist_ok=True)
        diag_path = temp_dir / "concept_diagram.png"
        try:
            diag_path.write_bytes(base64.b64decode(diagram_b64))
            if pdf.get_y() > 165:
                pdf.add_page()
            section_heading("Lecture Concept Flow Diagram")
            pdf.image(str(diag_path), w=175)
            pdf.ln(4)
        except Exception as exc:
            logger.debug("Skipping concept diagram image in PDF: %s", exc)
        finally:
            diag_path.unlink(missing_ok=True)

    # Video Slide / Diagram Keyframes
    frames = keyframes or []
    if frames:
        section_heading("Visual Slides & Frames Extracted From Video")
        temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "pdf_imgs"
        temp_dir.mkdir(parents=True, exist_ok=True)
        for idx, kf in enumerate(frames):
            b64 = kf.get("image_base64") or ""
            if not b64:
                continue
            img_path = temp_dir / f"pdf_kf_{idx}.jpg"
            try:
                img_path.write_bytes(base64.b64decode(b64))
                if pdf.get_y() > 195:
                    pdf.add_page()
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_text_color(13, 27, 42)
                pdf.cell(0, 6, _pdf_safe(f"Timestamp: {kf.get('label', '00:00')}"), ln=1)
                pdf.image(str(img_path), w=138)
                pdf.ln(2)
                caption = (kf.get("caption") or "").strip()
                if caption:
                    pdf.set_font("Helvetica", "I", 9.5)
                    pdf.set_text_color(71, 85, 105)
                    pdf.multi_cell(0, 5, _pdf_safe(f'"{caption}"'))
                pdf.ln(4)
            except Exception as exc:
                logger.debug("Skipping keyframe image in PDF: %s", exc)
            finally:
                img_path.unlink(missing_ok=True)

    # Takeaways
    takeaways = notes.get("takeaways") or []
    if takeaways:
        section_heading("Study Takeaways")
        for idx, item in enumerate(takeaways, start=1):
            pdf.multi_cell(0, 6, _pdf_safe(f"{idx}. {item}"))
            pdf.ln(1)

    return bytes(pdf.output())
