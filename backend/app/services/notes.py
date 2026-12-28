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

import numpy as np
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
    """Sanitize text to clean Latin-1 for built-in PDF fonts without '?' noise."""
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
        "\u2082": "2",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    # Strip non-Latin characters cleanly instead of turning them into '????'
    ascii_chars = [ch if ord(ch) <= 255 else " " for ch in text]
    cleaned = re.sub(r"\s{2,}", " ", "".join(ascii_chars)).strip()
    return cleaned.encode("latin-1", "ignore").decode("latin-1")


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
    return "\n".join(full_lines[::step])[:max_chars]


def _find_transcript_caption(transcript_data: Optional[dict], timestamp: float) -> str:
    """Return a clean Latin-safe spoken snippet near `timestamp`, or empty if non-Latin."""
    if not transcript_data:
        return ""
    segments = transcript_data.get("segments") or []
    if not segments:
        return ""
    best = min(
        segments,
        key=lambda s: abs(float(s.get("start") or 0.0) - timestamp),
    )
    raw = str(best.get("text") or "").strip()
    letters = [ch for ch in raw if ch.isalpha()]
    if letters and sum(1 for ch in letters if ord(ch) > 127) / len(letters) > 0.2:
        return ""
    return _pdf_safe(raw)


def _salvage_truncated_json(raw: str, video_title: str) -> dict:
    """Extract readable fields via regex if LLM JSON output was ever truncated."""
    summary_m = re.search(r'"summary"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    summary = summary_m.group(1) if summary_m else ""

    factors: list[dict] = []
    for m in re.finditer(
        r'\{\s*"timestamp"\s*:\s*"([^"]*)"\s*,\s*"topic"\s*:\s*"([^"]*)"\s*,\s*"fact"\s*:\s*"((?:[^"\\]|\\.)*)"',
        raw,
    ):
        factors.append(
            {
                "timestamp": m.group(1).strip(),
                "topic": m.group(2).strip(),
                "fact": m.group(3).strip(),
            }
        )

    if not factors:
        facts_block = re.search(r'"(?:facts_from_video|important_factors)"\s*:\s*\[([\s\S]*?)(?:\]|$)', raw)
        if facts_block:
            for item in re.findall(r'"((?:[^"\\]|\\.)*)"', facts_block.group(1)):
                if item.strip():
                    factors.append({"timestamp": "", "topic": "Key Fact", "fact": item.strip()})

    takeaways: list[str] = []
    tk_block = re.search(r'"takeaways"\s*:\s*\[([\s\S]*?)(?:\]|$)', raw)
    if tk_block:
        takeaways = [
            x.strip()
            for x in re.findall(r'"((?:[^"\\]|\\.)*)"', tk_block.group(1))
            if x.strip()
        ]

    steps: list[dict] = []
    for m in re.finditer(
        r'\{\s*"title"\s*:\s*"([^"]*)"\s*,\s*"detail"\s*:\s*"((?:[^"\\]|\\.)*)"',
        raw,
    ):
        steps.append({"title": m.group(1).strip()[:45], "detail": m.group(2).strip()[:110]})

    return {
        "summary": summary or f"Structured study notes extracted from {video_title}.",
        "important_factors": factors,
        "facts_from_video": [
            f"[{f['timestamp']}] {f['topic']}: {f['fact']}" if f.get("timestamp") else f"{f['topic']}: {f['fact']}"
            for f in factors
        ],
        "takeaways": takeaways,
        "diagram_title": f"{video_title} — Concept Flow",
        "diagram_steps": steps[:5],
        "slide_captions": {},
    }


def _parse_notes_json(raw_text: str, video_title: str) -> dict:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            raw_factors = (
                parsed.get("important_factors")
                or parsed.get("facts_from_video")
                or parsed.get("key_concepts")
                or []
            )
            important_factors: list[dict] = []
            facts_flat: list[str] = []
            for item in raw_factors:
                if isinstance(item, dict):
                    ts = str(item.get("timestamp") or "").strip().strip("[]")
                    topic = str(item.get("topic") or "Key Concept").strip()
                    fact = str(item.get("fact") or item.get("detail") or "").strip()
                    if fact:
                        important_factors.append({"timestamp": ts, "topic": topic, "fact": fact})
                        prefix = f"[{ts}] " if ts else ""
                        facts_flat.append(f"{prefix}{topic}: {fact}")
                elif isinstance(item, str) and item.strip():
                    text = item.strip()
                    ts_m = re.match(r"^\[([^\]]+)\]\s*(.*)$", text)
                    ts = ts_m.group(1) if ts_m else ""
                    body = ts_m.group(2) if ts_m else text
                    important_factors.append({"timestamp": ts, "topic": "Key Fact", "fact": body})
                    facts_flat.append(text)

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

            raw_captions = parsed.get("slide_captions") or {}
            slide_captions = (
                {str(k).strip(): str(v).strip() for k, v in raw_captions.items() if str(v).strip()}
                if isinstance(raw_captions, dict)
                else {}
            )

            return {
                "summary": str(parsed.get("summary") or "").strip(),
                "important_factors": important_factors,
                "facts_from_video": facts_flat,
                "takeaways": [
                    str(x).strip()
                    for x in (parsed.get("takeaways") or [])
                    if str(x).strip()
                ],
                "diagram_title": str(parsed.get("diagram_title") or f"{video_title} — Concept Flow").strip(),
                "diagram_steps": steps[:5],
                "slide_captions": slide_captions,
            }
    except Exception:
        pass

    return _salvage_truncated_json(cleaned, video_title)


def render_concept_diagram_png(
    video_title: str,
    diagram_title: str,
    diagram_steps: list[dict],
) -> str:
    """
    Render a real PNG flowchart/concept diagram using Pillow (`PIL`)
    and return its base64-encoded PNG string.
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
    keyframe_labels: Optional[list[str]] = None,
) -> dict:
    """
    Extract formatted important factors, summary, takeaways, English slide captions,
    and a real PNG concept diagram directly from the lecture transcript.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    condensed = _condense_transcript(transcript_data)
    if not condensed.strip():
        raise NotesGenerationError("Transcript is empty; cannot generate notes.")

    desc_line = f"Description: {video_description}\n" if video_description else ""
    slide_hint = ""
    if keyframe_labels:
        slide_hint = (
            f'\nAlso include "slide_captions": object mapping each timestamp in {keyframe_labels} '
            "to a crisp 1-sentence English description of what is taught at that timestamp.\n"
        )

    system_prompt = (
        "You are an expert AI Teaching Assistant. Extract structured, high-accuracy study notes "
        "in clean ENGLISH ONLY directly from the lecture transcript (translate any Hindi/Hinglish into clear English).\n"
        "Return ONLY valid JSON with these exact keys (keep text concise so JSON never truncates):\n"
        '- "summary": 2-3 crisp English sentences summarizing the lecture\n'
        '- "important_factors": array of 5-6 objects {"timestamp": "MM:SS", "topic": "2-4 word title", "fact": "1 concise English sentence"}\n'
        '- "takeaways": array of 3-4 short English study takeaways\n'
        '- "diagram_title": short English title for the concept diagram\n'
        '- "diagram_steps": array of 4 objects {"title": "Short step", "detail": "Concise 6-12 word detail"} showing the lecture flow'
        f"{slide_hint}"
    )
    user_prompt = (
        f"Lecture Title: {video_title}\n"
        f"{desc_line}\n"
        f"Timestamped Transcript:\n{condensed}\n\n"
        "Return complete, valid JSON:"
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
            temperature=0.1,
            max_tokens=850,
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


def _smart_crop_diagram_region(img: Image.Image) -> tuple[Image.Image, float]:
    """
    Crop a lecture video frame tightly around the active diagram/slide content area,
    removing empty margins, corner watermarks, and isolated corner webcam overlays.
    Returns (cropped_image, content_density_score).
    """
    arr = np.asarray(img.convert("RGB"))
    h, w, _ = arr.shape
    if h < 120 or w < 160:
        return img, 0.0

    gray = np.mean(arr, axis=2)
    bg_rgb = np.median(arr, axis=(0, 1))
    color_diff = np.max(np.abs(arr.astype(np.int16) - bg_rgb.astype(np.int16)), axis=2)
    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))

    active = (color_diff > 22) | ((gx + gy) > 28)

    # Ignore tiny outer frame edges and top-right channel watermark
    active[: int(0.04 * h), :] = False
    active[int(0.92 * h) :, :] = False
    active[:, : int(0.02 * w)] = False
    active[:, int(0.97 * w) :] = False
    active[: int(0.14 * h), int(0.82 * w) :] = False

    # If top-right is mostly empty background, mask isolated bottom-right webcam region
    top_right_density = float(active[int(0.14 * h) : int(0.52 * h), int(0.72 * w) : int(0.96 * w)].mean())
    left_center_density = float(active[int(0.10 * h) : int(0.85 * h), int(0.05 * w) : int(0.70 * w)].mean())
    if top_right_density < 0.025 and left_center_density > 0.02:
        active[int(0.54 * h) :, int(0.68 * w) :] = False

    density_score = float(active.mean())
    row_counts = active.sum(axis=1)
    col_counts = active.sum(axis=0)

    active_rows = np.where(row_counts >= max(6, int(0.01 * w)))[0]
    active_cols = np.where(col_counts >= max(6, int(0.01 * h)))[0]

    if len(active_rows) < 10 or len(active_cols) < 10:
        return img, density_score

    pad_x = max(18, int(0.03 * w))
    pad_y = max(18, int(0.03 * h))
    y0 = max(0, int(active_rows[0]) - pad_y)
    y1 = min(h, int(active_rows[-1]) + pad_y)
    x0 = max(0, int(active_cols[0]) - pad_x)
    x1 = min(w, int(active_cols[-1]) + pad_x)

    crop_w = x1 - x0
    crop_h = y1 - y0
    if crop_w < int(0.28 * w) or crop_h < int(0.20 * h):
        return img, density_score

    return img.crop((x0, y0, x1, y1)), density_score


def extract_lecture_keyframes(
    storage_path: str,
    video_url: str,
    duration: Optional[float],
    transcript_data: Optional[dict] = None,
    count: int = 4,
) -> list[dict]:
    """
    Sample candidate frames across the lecture, deduplicate identical slides,
    smart-crop each frame to ONLY its active diagram/slide area (trimming empty margins
    and corner webcam), and return up to `count` clean frames.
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
        fractions = [0.08, 0.20, 0.34, 0.48, 0.62, 0.76, 0.89]
        timestamps = [round(max(1.0, total_dur * frac), 1) for frac in fractions]

    keyframes: list[dict] = []
    seen_hashes: list[np.ndarray] = []
    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "keyframes"
    temp_dir.mkdir(parents=True, exist_ok=True)

    for idx, ts in enumerate(timestamps):
        if len(keyframes) >= max(1, count):
            break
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
                "scale=960:-1",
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
            if result.returncode != 0 or not out_jpg.exists() or out_jpg.stat().st_size == 0:
                continue

            with Image.open(out_jpg) as raw_img:
                cropped_img, density = _smart_crop_diagram_region(raw_img)
                if density < 0.015:
                    continue

                thumb = np.asarray(cropped_img.convert("L").resize((24, 24)), dtype=np.float32)
                if any(np.mean(np.abs(thumb - prev)) < 7.5 for prev in seen_hashes):
                    continue
                seen_hashes.append(thumb)

                buf = io.BytesIO()
                cropped_img.save(buf, format="JPEG", quality=88)
                img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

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
    Render polished, well-formatted study notes, important factors, real PNG concept
    diagram, and cropped video diagram/slide frames into a clean PDF.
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
        pdf.set_font("Helvetica", "B", 12.5)
        pdf.set_text_color(13, 27, 42)
        pdf.cell(0, 8, _pdf_safe(title), ln=1)
        pdf.set_draw_color(0, 224, 255)
        pdf.set_line_width(0.6)
        pdf.line(14, pdf.get_y(), 78, pdf.get_y())
        pdf.set_line_width(0.2)
        pdf.ln(3.5)
        pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "", 10.5)

    # 1. Executive Summary
    summary_text = _pdf_safe(notes.get("summary") or "")
    if summary_text and not summary_text.lstrip().startswith("{"):
        section_heading("Executive Summary")
        pdf.multi_cell(0, 6, summary_text)

    # 2. Important Factors & Facts Extracted From Video
    important_factors = notes.get("important_factors") or []
    if not important_factors and notes.get("facts_from_video"):
        for raw_f in notes["facts_from_video"]:
            m = re.match(r"^\[([^\]]+)\]\s*(.*)$", str(raw_f))
            important_factors.append(
                {
                    "timestamp": m.group(1) if m else "",
                    "topic": "Key Concept",
                    "fact": m.group(2) if m else str(raw_f),
                }
            )

    if important_factors:
        section_heading("Important Factors & Facts From Video")
        for factor in important_factors:
            if pdf.get_y() > 260:
                pdf.add_page()
            ts = _pdf_safe(str(factor.get("timestamp") or ""))
            topic = _pdf_safe(str(factor.get("topic") or "Key Concept"))
            fact = _pdf_safe(str(factor.get("fact") or ""))
            if not fact:
                continue

            pdf.set_fill_color(241, 245, 249)
            pdf.set_font("Helvetica", "B", 10)
            pdf.set_text_color(13, 27, 42)
            header_line = f"[{ts}]  {topic}" if ts else topic
            pdf.cell(0, 6.5, header_line, ln=1, fill=True)
            pdf.set_font("Helvetica", "", 10)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(0, 5.5, fact)
            pdf.ln(2.5)

    # 3. Real Rendered Concept Flow Diagram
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

    # 4. Cropped Diagram & Slide Areas Extracted From Video
    frames = keyframes or []
    slide_captions = notes.get("slide_captions") or {}
    if frames:
        section_heading("Extracted Diagrams & Slides From Video")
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
                ts_label = str(kf.get("label") or "00:00")
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_text_color(13, 27, 42)
                pdf.cell(0, 6, _pdf_safe(f"Slide / Diagram Region at {ts_label}"), ln=1)
                pdf.image(str(img_path), w=142)
                pdf.ln(2)
                caption = _pdf_safe(
                    slide_captions.get(ts_label) or kf.get("caption") or ""
                )
                if caption:
                    pdf.set_font("Helvetica", "I", 9.5)
                    pdf.set_text_color(71, 85, 105)
                    pdf.multi_cell(0, 5, caption)
                pdf.ln(4)
            except Exception as exc:
                logger.debug("Skipping keyframe image in PDF: %s", exc)
            finally:
                img_path.unlink(missing_ok=True)

    # 5. Study Takeaways
    takeaways = notes.get("takeaways") or []
    if takeaways:
        section_heading("Key Study Takeaways")
        for idx, item in enumerate(takeaways, start=1):
            clean_item = _pdf_safe(str(item))
            if clean_item:
                pdf.multi_cell(0, 6, f"{idx}. {clean_item}")
                pdf.ln(1)

    return bytes(pdf.output())
