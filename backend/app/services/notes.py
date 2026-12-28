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
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from app.config import settings
from app.services.references import select_relevant_reference_excerpts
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
    text = text.replace("**", "").replace("__", "")
    # Strip non-Latin characters cleanly instead of turning them into '????'
    ascii_chars = [ch if ord(ch) <= 255 else " " for ch in text]
    cleaned = re.sub(r"\s{2,}", " ", "".join(ascii_chars)).strip()
    return cleaned.encode("latin-1", "ignore").decode("latin-1")


def _format_ts(seconds: Optional[float]) -> str:
    total = max(0, int(seconds or 0))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def _parse_ts_to_seconds(ts_str: str) -> Optional[float]:
    """Convert 'MM:SS' or 'HH:MM:SS' timestamp string to seconds."""
    cleaned = str(ts_str or "").strip().strip("[]")
    if not cleaned:
        return None
    parts = cleaned.split(":")
    try:
        if len(parts) == 1:
            val = float(parts[0])
            return val if val >= 0 else None
        if len(parts) == 2:
            mins, secs = int(parts[0]), float(parts[1])
            return max(0.0, mins * 60 + secs)
        if len(parts) == 3:
            hrs, mins, secs = int(parts[0]), int(parts[1]), float(parts[2])
            return max(0.0, hrs * 3600 + mins * 60 + secs)
    except ValueError:
        return None
    return None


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

    visual_moments: list[dict] = []
    for m in re.finditer(
        r'\{\s*"timestamp"\s*:\s*"([^"]*)"\s*,\s*"focus"\s*:\s*"([^"]*)"\s*,\s*"caption"\s*:\s*"((?:[^"\\]|\\.)*)"',
        raw,
    ):
        ts_val = m.group(1).strip().strip("[]")
        cap = m.group(3).strip()
        if ts_val and cap:
            visual_moments.append(
                {
                    "timestamp": ts_val,
                    "focus": (m.group(2).strip().lower() or "slide"),
                    "caption": cap,
                }
            )

    if not visual_moments:
        visual_moments = [
            {
                "timestamp": f["timestamp"],
                "focus": "slide",
                "caption": f"{f['topic']}: {f['fact']}",
            }
            for f in factors
            if f.get("timestamp")
        ][:4]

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
        "visual_moments": visual_moments,
        "slide_captions": {vm["timestamp"]: vm["caption"] for vm in visual_moments if vm.get("timestamp")},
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

            raw_visual = parsed.get("visual_moments") or []
            visual_moments: list[dict] = []
            for item in raw_visual:
                if isinstance(item, dict):
                    ts = str(item.get("timestamp") or "").strip().strip("[]")
                    focus = str(item.get("focus") or "slide").strip().lower()
                    if focus not in {"diagram", "slide", "code"}:
                        focus = "slide"
                    caption = str(item.get("caption") or "").strip()
                    if ts and caption and _parse_ts_to_seconds(ts) is not None:
                        visual_moments.append(
                            {
                                "timestamp": ts,
                                "focus": focus,
                                "caption": caption,
                            }
                        )
                        slide_captions.setdefault(ts, caption)

            if not visual_moments:
                for factor in important_factors:
                    ts = str(factor.get("timestamp") or "").strip()
                    if ts and _parse_ts_to_seconds(ts) is not None:
                        cap = f"{factor['topic']}: {factor['fact']}"
                        visual_moments.append(
                            {
                                "timestamp": ts,
                                "focus": "slide",
                                "caption": cap,
                            }
                        )
                        slide_captions.setdefault(ts, cap)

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
                "visual_moments": visual_moments[:6],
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
    Analyze the timestamped lecture audio transcript FIRST to extract:
    - formatted important factors
    - audio-anchored visual moments (only timestamps where diagrams/slides/code are taught)
    - summary, takeaways, and a real PNG concept diagram.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    condensed = _condense_transcript(transcript_data)
    if not condensed.strip():
        raise NotesGenerationError("Transcript is empty; cannot generate notes.")

    desc_line = f"Description: {video_description}\n" if video_description else ""

    system_prompt = (
        "You are an expert AI Teaching Assistant. Analyze the timestamped lecture audio transcript "
        "and return structured study notes in clean ENGLISH ONLY (translate any Hindi/Hinglish into clear English).\n"
        "Return ONLY valid JSON with these exact keys (keep text concise so JSON stays complete):\n"
        '- "summary": 2 crisp English sentences summarizing the lecture\n'
        '- "important_factors": array of 5 objects {"timestamp": "MM:SS", "topic": "2-4 word title", "fact": "1 concise English sentence"}\n'
        '- "visual_moments": array of 3-4 objects {"timestamp": "MM:SS", "focus": "diagram|slide|code", "caption": "1 concise English sentence explaining the concept/diagram/code taught at that audio moment"}. '
        "Pick ONLY timestamps where the speaker actively teaches a diagram, comparison, formula, concept slide, or code breakdown — SKIP greetings, intros, browser new-tab setup, or filler chatter!\n"
        '- "takeaways": array of 3 short English study takeaways\n'
        '- "diagram_title": short English title for the concept diagram\n'
        '- "diagram_steps": array of 4 objects {"title": "Short step", "detail": "6-10 word detail"} showing the core concept flow'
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


def _has_corner_webcam(region_rgb: np.ndarray) -> bool:
    """Detect skin-tone presenter webcam overlay in a frame corner region."""
    if region_rgb.size == 0:
        return False
    r = region_rgb[:, :, 0].astype(np.int16)
    g = region_rgb[:, :, 1].astype(np.int16)
    b = region_rgb[:, :, 2].astype(np.int16)
    max_c = np.maximum(np.maximum(r, g), b)
    min_c = np.minimum(np.minimum(r, g), b)
    skin_mask = (
        (r > 90)
        & (g > 40)
        & (b > 20)
        & ((max_c - min_c) > 15)
        & (np.abs(r - g) > 12)
        & (r > g)
        & (r > b)
    )
    return float(skin_mask.mean()) > 0.03


def _smart_crop_diagram_region(
    img: Image.Image,
    focus: str = "slide",
) -> tuple[Image.Image, float]:
    """
    Crop a lecture video frame tightly around ONLY the active diagram/slide/code pane,
    removing outer window/browser chrome, watermarks, blank background margins, and
    corner presenter webcam overlays.
    Returns (cropped_image, educational_visual_score).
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

    active = (color_diff > 20) | ((gx + gy) > 26)

    # Mask top window edge & bottom edge & corner channel watermark
    active[: int(0.04 * h), :] = False
    active[int(0.93 * h) :, :] = False
    active[:, : int(0.02 * w)] = False
    active[:, int(0.98 * w) :] = False
    active[: int(0.14 * h), int(0.84 * w) :] = False

    # Mask corner presenter webcam overlay ONLY when skin-tone portrait is detected
    br_box = arr[int(0.52 * h) :, int(0.66 * w) :]
    bl_box = arr[int(0.52 * h) :, : int(0.34 * w)]

    if _has_corner_webcam(br_box):
        active[int(0.54 * h) :, int(0.66 * w) :] = False
    if _has_corner_webcam(bl_box):
        active[int(0.54 * h) :, : int(0.34 * w)] = False

    # Trim outer Chrome tabs / URL / bookmarks bar when inspecting screen-recorded code/DOM UI
    if focus == "code":
        active[: int(0.118 * h), :] = False

    # Only apply left/right split-screen crop when one half is genuinely blank/sparse (< 0.04)
    # and the opposite half holds dense code or diagram content (> 0.14).
    left_active = float(active[int(0.12 * h) : int(0.88 * h), int(0.03 * w) : int(0.50 * w)].mean())
    right_active = float(active[int(0.12 * h) : int(0.88 * h), int(0.52 * w) : int(0.97 * w)].mean())
    if right_active > 0.14 and left_active < 0.04:
        active[: int(0.118 * h), :] = False
        active[:, : int(0.50 * w)] = False
    elif left_active > 0.14 and right_active < 0.04:
        active[:, int(0.58 * w) :] = False

    row_counts = active.sum(axis=1)
    col_counts = active.sum(axis=0)
    active_rows = np.where(row_counts >= max(6, int(0.01 * w)))[0]
    active_cols = np.where(col_counts >= max(6, int(0.01 * h)))[0]

    if len(active_rows) < 10 or len(active_cols) < 10:
        return img, 0.0

    pad_x = max(14, int(0.025 * w))
    pad_y = max(14, int(0.025 * h))
    y0 = max(0, int(active_rows[0]) - pad_y)
    y1 = min(h, int(active_rows[-1]) + pad_y)
    x0 = max(0, int(active_cols[0]) - pad_x)
    x1 = min(w, int(active_cols[-1]) + pad_x)

    crop_w = x1 - x0
    crop_h = y1 - y0
    if crop_w < int(0.20 * w) or crop_h < int(0.20 * h):
        return img, 0.0

    cropped = img.crop((x0, y0, x1, y1))
    cropped_active = active[y0:y1, x0:x1]
    crop_density = float(cropped_active.mean())
    edge_density = float(((gx[y0:y1, x0:x1] + gy[y0:y1, x0:x1]) > 32).mean())
    accent_density = float((color_diff[y0:y1, x0:x1] > 45).mean())
    visual_score = round(crop_density * 0.55 + edge_density * 0.35 + accent_density * 0.25, 4)

    return cropped, visual_score


def build_audio_target_moments(
    notes: Optional[dict],
    transcript_data: Optional[dict] = None,
    count: int = 4,
) -> list[dict]:
    """
    Build ordered, deduplicated target timestamps strictly anchored to the audio
    transcript's `visual_moments` (with fallback to `important_factors`).
    """
    moments: list[dict] = []
    seen_secs: list[float] = []

    def _add(ts_str: str, caption: str, focus: str = "slide") -> None:
        sec = _parse_ts_to_seconds(ts_str)
        if sec is None:
            return
        if any(abs(sec - prev) < 10.0 for prev in seen_secs):
            return
        seen_secs.append(sec)
        moments.append(
            {
                "timestamp": max(1.0, sec),
                "label": _format_ts(sec),
                "focus": focus,
                "caption": caption.strip(),
            }
        )

    if notes:
        for vm in notes.get("visual_moments") or []:
            _add(
                str(vm.get("timestamp") or ""),
                str(vm.get("caption") or ""),
                str(vm.get("focus") or "slide"),
            )
            if len(moments) >= count:
                return moments

        for factor in notes.get("important_factors") or []:
            _add(
                str(factor.get("timestamp") or ""),
                f"{factor.get('topic') or 'Concept'}: {factor.get('fact') or ''}",
                "slide",
            )
            if len(moments) >= count:
                return moments

    if not moments and transcript_data:
        segs = [s for s in (transcript_data.get("segments") or []) if str(s.get("text") or "").strip()]
        if segs:
            step = max(1, len(segs) // (count + 1))
            for seg in segs[step::step][:count]:
                sec = float(seg.get("start") or 1.0)
                cap = _find_transcript_caption(transcript_data, sec) or "Concept explanation from lecture audio."
                moments.append(
                    {
                        "timestamp": max(1.0, sec),
                        "label": _format_ts(sec),
                        "focus": "slide",
                        "caption": cap,
                    }
                )

    return moments[:count]


def extract_lecture_keyframes(
    storage_path: str,
    video_url: str,
    duration: Optional[float],
    transcript_data: Optional[dict] = None,
    target_moments: Optional[list[dict]] = None,
    count: int = 4,
) -> list[dict]:
    """
    Audio-driven visual frame extraction:
    - Uses `target_moments` identified from the spoken transcript (`visual_moments` / `important_factors`).
    - Probes shortly after each audio cue (+1.5s, and +4.5s if needed) so slides/diagrams have appeared.
    - Filters out low-value / blank browser screens and deduplicates slides.
    - Smart-crops each frame to ONLY the diagram/slide/code region (removing webcam/chrome).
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

    moments = list(target_moments or [])
    if not moments:
        moments = build_audio_target_moments(None, transcript_data=transcript_data, count=count)
    if not moments:
        return []

    keyframes: list[dict] = []
    seen_hashes: list[np.ndarray] = []
    temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "keyframes"
    temp_dir.mkdir(parents=True, exist_ok=True)

    def _probe_frame(probe_ts: float, tag: str, focus: str) -> Optional[tuple[Image.Image, float, np.ndarray]]:
        out_jpg = temp_dir / f"frame_{tag}_{int(probe_ts)}.jpg"
        try:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-ss",
                str(round(probe_ts, 1)),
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
                return None

            with Image.open(out_jpg) as raw_img:
                cropped_img, score = _smart_crop_diagram_region(raw_img, focus=focus)
                thumb = np.asarray(cropped_img.convert("L").resize((24, 24)), dtype=np.float32)
                return cropped_img.copy(), score, thumb
        except Exception as exc:
            logger.debug("Keyframe probe failed at %.1fs: %s", probe_ts, exc)
            return None
        finally:
            out_jpg.unlink(missing_ok=True)

    max_ts = max(1.0, total_dur - 1.0) if total_dur > 2 else 1.0
    for idx, moment in enumerate(moments):
        if len(keyframes) >= max(1, count):
            break

        base_ts = float(moment.get("timestamp") or 1.0)
        focus = str(moment.get("focus") or "slide")
        caption = str(moment.get("caption") or "").strip() or _find_transcript_caption(transcript_data, base_ts)
        label = str(moment.get("label") or _format_ts(base_ts))

        probe_offsets = [1.5, 4.5, 8.0] if total_dur > 10 else [0.5]
        best_candidate: Optional[tuple[Image.Image, float, np.ndarray, float]] = None

        for p_idx, offset in enumerate(probe_offsets):
            probe_ts = min(max_ts, max(1.0, base_ts + offset))
            probed = _probe_frame(probe_ts, f"{idx}_{p_idx}", focus)
            if probed is None:
                continue
            cropped_img, score, thumb = probed
            is_dup = any(np.mean(np.abs(thumb - prev)) < 6.5 for prev in seen_hashes)
            if is_dup:
                continue
            if best_candidate is None or score > best_candidate[1]:
                best_candidate = (cropped_img, score, thumb, probe_ts)
            # Accept immediately if frame has rich slide/diagram content
            if score >= 0.085:
                break

        if best_candidate is None or best_candidate[1] < 0.032:
            continue

        cropped_img, _, thumb, _ = best_candidate
        seen_hashes.append(thumb)

        # Enhance visual sharpness and contrast for clearer lecture text & diagrams
        enhanced_img = ImageEnhance.Sharpness(cropped_img).enhance(1.28)
        enhanced_img = ImageEnhance.Contrast(enhanced_img).enhance(1.1)

        buf = io.BytesIO()
        enhanced_img.save(buf, format="JPEG", quality=90)
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        keyframes.append(
            {
                "timestamp": base_ts,
                "label": label,
                "focus": focus,
                "caption": caption,
                "image_base64": img_b64,
            }
        )

    keyframes.sort(key=lambda item: float(item.get("timestamp") or 0.0))
    for slide_idx, kf in enumerate(keyframes, start=1):
        kf["slide_number"] = slide_idx
        kf["slide_card_base64"] = _render_presentation_slide_card(
            raw_jpg_b64=kf["image_base64"],
            slide_num=slide_idx,
            ts_label=kf.get("label") or "00:00",
            focus=kf.get("focus") or "slide",
            caption=kf.get("caption") or "",
        )
    return keyframes


def _render_presentation_slide_card(
    raw_jpg_b64: str,
    slide_num: int,
    ts_label: str,
    focus: str,
    caption: str,
) -> str:
    """
    Compose a polished, 16:9 Academic-Tech presentation slide card wrapping the
    smart-cropped visual region with crisp header, clean stage, and audio caption.
    """
    width, height = 960, 600
    header_h = 54
    footer_h = 74
    stage_pad = 18

    canvas = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(canvas)

    title_font = ImageFont.load_default(size=16)
    badge_font = ImageFont.load_default(size=14)
    caption_font = ImageFont.load_default(size=14)

    # Top Academic-Tech slide header
    draw.rectangle([0, 0, width, header_h], fill=(13, 27, 42))
    draw.rounded_rectangle([16, 12, 114, 42], radius=8, fill=(0, 224, 255))
    draw.text((28, 19), f"SLIDE {slide_num:02d}", fill=(13, 27, 42), font=badge_font)

    focus_label = {"diagram": "DIAGRAM", "code": "CODE", "slide": "CONCEPT SLIDE"}.get(
        (focus or "").lower(), "SLIDE"
    )
    draw.text(
        (132, 18),
        _pdf_safe(f"{focus_label}  |  Timestamp {ts_label}"),
        fill=(255, 255, 255),
        font=title_font,
    )

    # Inset stage card for crisp contrast around the cropped visual
    stage_x0, stage_y0 = stage_pad, header_h + 12
    stage_x1, stage_y1 = width - stage_pad, height - footer_h - 10
    draw.rounded_rectangle(
        [stage_x0, stage_y0, stage_x1, stage_y1],
        radius=12,
        fill=(15, 23, 42),
        outline=(203, 213, 225),
        width=2,
    )

    try:
        with Image.open(io.BytesIO(base64.b64decode(raw_jpg_b64))) as crop_img:
            rgb_crop = crop_img.convert("RGB")
            avail_w = (stage_x1 - stage_x0) - 24
            avail_h = (stage_y1 - stage_y0) - 20
            scale = min(avail_w / max(1, rgb_crop.width), avail_h / max(1, rgb_crop.height))
            new_w = max(1, int(rgb_crop.width * scale))
            new_h = max(1, int(rgb_crop.height * scale))
            resized = rgb_crop.resize((new_w, new_h), Image.Resampling.LANCZOS)
            paste_x = stage_x0 + ((stage_x1 - stage_x0) - new_w) // 2
            paste_y = stage_y0 + ((stage_y1 - stage_y0) - new_h) // 2
            canvas.paste(resized, (paste_x, paste_y))
    except Exception as exc:
        logger.debug("Presentation slide framing fallback: %s", exc)
        return raw_jpg_b64

    # Bottom clean caption strip
    draw.rectangle([0, height - footer_h, width, height], fill=(255, 255, 255))
    draw.line([(0, height - footer_h), (width, height - footer_h)], fill=(203, 213, 225), width=2)
    clean_cap = _pdf_safe(caption or f"Visual slide extracted at {ts_label}")
    wrapped = textwrap.wrap(clean_cap, width=96)[:2]
    for line_idx, line in enumerate(wrapped):
        draw.text(
            (22, height - footer_h + 15 + line_idx * 22),
            line,
            fill=(30, 41, 59),
            font=caption_font,
        )

    out_buf = io.BytesIO()
    canvas.save(out_buf, format="JPEG", quality=90)
    return base64.b64encode(out_buf.getvalue()).decode("ascii")


def _parse_study_materials_json(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()

    def _clean_item(txt: str) -> str:
        return str(txt or "").replace("**", "").replace("__", "").strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            key_terms = []
            for kt in parsed.get("key_terms") or []:
                if isinstance(kt, dict) and kt.get("term") and kt.get("definition"):
                    key_terms.append(
                        {
                            "term": _clean_item(kt["term"])[:60],
                            "definition": _clean_item(kt["definition"])[:220],
                        }
                    )

            flashcards = []
            for fc in parsed.get("flashcards") or []:
                if isinstance(fc, dict) and fc.get("question") and fc.get("answer"):
                    flashcards.append(
                        {
                            "timestamp": _clean_item(fc.get("timestamp") or ""),
                            "question": _clean_item(fc["question"])[:180],
                            "answer": _clean_item(fc["answer"])[:260],
                        }
                    )

            quiz = []
            for q in parsed.get("quiz") or []:
                opts = [
                    _clean_item(opt)[:120]
                    for opt in (q.get("options") or [])
                    if _clean_item(opt)
                ]
                if isinstance(q, dict) and q.get("question") and len(opts) >= 2:
                    idx = q.get("correct_index", 0)
                    try:
                        idx = max(0, min(len(opts) - 1, int(idx)))
                    except Exception:
                        idx = 0
                    quiz.append(
                        {
                            "question": _clean_item(q["question"])[:200],
                            "options": opts[:4],
                            "correct_index": idx,
                            "explanation": _clean_item(q.get("explanation") or "")[:200],
                        }
                    )

            return {
                "key_terms": key_terms[:6],
                "flashcards": flashcards[:6],
                "quiz": quiz[:5],
            }
    except Exception:
        pass

    return {"key_terms": [], "flashcards": [], "quiz": []}


def generate_study_materials(
    video_title: str,
    transcript_data: dict,
    video_description: str = "",
) -> dict:
    """
    Generate active study materials (glossary terms, active-recall flashcards,
    and MCQ self-test quiz) strictly from the lecture transcript.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    condensed = _condense_transcript(transcript_data, max_chars=5200)
    if not condensed.strip():
        raise NotesGenerationError("Transcript is empty; cannot generate study materials.")

    desc_line = f"Description: {video_description}\n" if video_description else ""
    system_prompt = (
        "You are an expert AI Teaching Assistant. Build practical revision study materials "
        "in clean ENGLISH ONLY directly from the lecture transcript (translate Hindi/Hinglish into clear English, no markdown stars).\n"
        "Return ONLY valid JSON with these exact keys (keep every sentence crisp and <=18 words so JSON stays complete):\n"
        '- "key_terms": array of 5 objects {"term": "short term", "definition": "1 concise English sentence"}\n'
        '- "flashcards": array of 4 objects {"timestamp": "MM:SS", "question": "concise question", "answer": "1 concise answer"}\n'
        '- "quiz": array of 4 MCQs {"question": "clear question", "options": ["opt A", "opt B", "opt C", "opt D"], "correct_index": 0, "explanation": "1 short sentence"}'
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
            temperature=0.15,
            max_tokens=850,
            stream=False,
        )
    except Exception as exc:
        raise NotesGenerationError(f"Groq study materials generation failed: {exc}") from exc

    choices = getattr(completion, "choices", None) or []
    if not choices or not (choices[0].message.content or "").strip():
        raise NotesGenerationError("Groq returned empty study materials.")

    return _parse_study_materials_json(choices[0].message.content)


def build_study_notes_pdf(
    video_title: str,
    notes: dict,
    keyframes: Optional[list[dict]] = None,
    study_materials: Optional[dict] = None,
    slides_only: bool = False,
) -> bytes:
    """
    Render polished, presentation-ready visual slide cards, study notes, important factors,
    concept diagram PNG, and study materials (glossary, flashcards, quiz) into a clean PDF.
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
    if not slides_only:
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

    # 4. Presentation-Framed Visual Slides & Diagrams Extracted From Video
    frames = keyframes or []
    slide_captions = notes.get("slide_captions") or {}
    if frames:
        section_heading("Presentation Visual Slides & Diagrams")
        temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant" / "pdf_imgs"
        temp_dir.mkdir(parents=True, exist_ok=True)
        for idx, kf in enumerate(frames):
            card_b64 = kf.get("slide_card_base64") or ""
            raw_b64 = kf.get("image_base64") or ""
            b64 = card_b64 or raw_b64
            if not b64:
                continue
            img_path = temp_dir / f"pdf_kf_{idx}.jpg"
            try:
                img_path.write_bytes(base64.b64decode(b64))
                if pdf.get_y() > 175:
                    pdf.add_page()
                if card_b64:
                    pdf.image(str(img_path), w=178)
                    pdf.ln(4)
                else:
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

    if not slides_only:
        def _mc(h: float, txt: str, fill: bool = False) -> None:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, h, txt, fill=fill, new_x="LMARGIN", new_y="NEXT")

        # 5. Study Takeaways
        takeaways = notes.get("takeaways") or []
        if takeaways:
            section_heading("Key Study Takeaways")
            for idx, item in enumerate(takeaways, start=1):
                clean_item = _pdf_safe(str(item))
                if clean_item:
                    _mc(6, f"{idx}. {clean_item}")
                    pdf.ln(1)

        # 6. Complete Study Materials (Glossary, Flashcards & Practice Quiz)
        if study_materials:
            key_terms = study_materials.get("key_terms") or []
            if key_terms:
                if pdf.get_y() > 235:
                    pdf.add_page()
                section_heading("Key Terms & Definitions")
                for kt in key_terms:
                    if pdf.get_y() > 260:
                        pdf.add_page()
                    term = _pdf_safe(str(kt.get("term") or ""))
                    defn = _pdf_safe(str(kt.get("definition") or ""))
                    if term and defn:
                        pdf.set_x(pdf.l_margin)
                        pdf.set_font("Helvetica", "B", 10)
                        pdf.set_text_color(13, 27, 42)
                        pdf.cell(pdf.epw, 5.5, term, ln=1)
                        pdf.set_font("Helvetica", "", 9.8)
                        pdf.set_text_color(51, 65, 85)
                        _mc(5.2, defn)
                        pdf.ln(2)

            flashcards = study_materials.get("flashcards") or []
            if flashcards:
                if pdf.get_y() > 230:
                    pdf.add_page()
                section_heading("Active-Recall Revision Flashcards")
                for idx, fc in enumerate(flashcards, start=1):
                    if pdf.get_y() > 255:
                        pdf.add_page()
                    q_txt = _pdf_safe(str(fc.get("question") or ""))
                    a_txt = _pdf_safe(str(fc.get("answer") or ""))
                    ts_fc = _pdf_safe(str(fc.get("timestamp") or ""))
                    if q_txt and a_txt:
                        pdf.set_fill_color(241, 245, 249)
                        pdf.set_font("Helvetica", "B", 10)
                        pdf.set_text_color(13, 27, 42)
                        prefix = f"Q{idx} [{ts_fc}]: " if ts_fc else f"Q{idx}: "
                        _mc(5.8, prefix + q_txt, fill=True)
                        pdf.set_font("Helvetica", "", 9.8)
                        pdf.set_text_color(51, 65, 85)
                        _mc(5.2, f"Answer: {a_txt}")
                        pdf.ln(2.5)

            quiz = study_materials.get("quiz") or []
            if quiz:
                if pdf.get_y() > 220:
                    pdf.add_page()
                section_heading("Practice Self-Test Quiz")
                answers_summary = []
                letters = ["A", "B", "C", "D"]
                for idx, q in enumerate(quiz, start=1):
                    if pdf.get_y() > 245:
                        pdf.add_page()
                    q_txt = _pdf_safe(str(q.get("question") or ""))
                    opts = q.get("options") or []
                    c_idx = int(q.get("correct_index") or 0)
                    expl = _pdf_safe(str(q.get("explanation") or ""))
                    pdf.set_font("Helvetica", "B", 10)
                    pdf.set_text_color(13, 27, 42)
                    _mc(5.8, f"{idx}. {q_txt}")
                    pdf.set_font("Helvetica", "", 9.6)
                    pdf.set_text_color(51, 65, 85)
                    for o_idx, opt in enumerate(opts[:4]):
                        lbl = letters[o_idx]
                        _mc(5, _pdf_safe(f"   {lbl}) {opt}"))
                    pdf.ln(2)
                    ans_lbl = letters[c_idx] if 0 <= c_idx < len(opts) else "A"
                    answers_summary.append(
                        f"{idx}. {ans_lbl} - {expl}" if expl else f"{idx}. {ans_lbl}"
                    )

                if answers_summary:
                    if pdf.get_y() > 240:
                        pdf.add_page()
                    section_heading("Quiz Answer Key")
                    for line in answers_summary:
                        _mc(5.5, _pdf_safe(line))
                        pdf.ln(1)

    return bytes(pdf.output())


def _filter_transcript_for_topic(transcript_data: dict, topic: str, max_chars: int = 3400) -> str:
    """Return timestamped transcript segments most relevant to a requested topic."""
    segments = transcript_data.get("segments") or []
    if not segments:
        return ""
    terms = {
        w
        for w in re.findall(r"[a-zA-Z0-9_]{2,}", (topic or "").lower())
        if w not in {"what", "from", "with", "this", "that", "about", "lecture", "video", "notes", "pdf"}
    }
    scored: list[tuple[int, int, str]] = []
    for idx, seg in enumerate(segments):
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        low = txt.lower()
        hits = sum(1 for t in terms if t in low) if terms else 0
        scored.append((hits, idx, f"[{_format_ts(seg.get('start'))}] {txt}"))

    matched = [item for item in scored if item[0] > 0]
    if matched:
        # Keep surrounding context (+/-1 segment) around top topic hits in chronological order
        keep_indices: set[int] = set()
        for _, idx, _ in sorted(matched, key=lambda x: x[0], reverse=True)[:10]:
            keep_indices.update({idx - 1, idx, idx + 1})
        lines = [line for _, idx, line in scored if idx in keep_indices]
        return "\n".join(lines)[:max_chars]

    return _condense_transcript(transcript_data, max_chars=max_chars)


def generate_topic_notes_and_pdf(
    topic: str,
    video_row: Optional[dict] = None,
    references: Optional[list[dict]] = None,
    source_text: str = "",
    include_keyframes: bool = True,
) -> tuple[dict, list[dict], bytes]:
    """
    Extract structured study notes, real concept diagram PNG, topic-matched cropped video
    keyframes, attached reference images, and formatted PDF bytes for a specific topic.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise NotesGenerationError("GROQ_API_KEY is not configured.")

    clean_topic = (topic or "").strip() or "Study Topic"
    refs = references or []
    context_sections: list[str] = []

    transcript_data = None
    if video_row and video_row.get("transcript_json"):
        raw_tj = video_row["transcript_json"]
        transcript_data = json.loads(raw_tj) if isinstance(raw_tj, str) else raw_tj
        if transcript_data:
            video_excerpts = _filter_transcript_for_topic(transcript_data, clean_topic)
            if video_excerpts:
                context_sections.append(
                    f"Lecture Video ({video_row.get('title') or 'Lecture'}) Transcript Excerpts:\n{video_excerpts}"
                )

    ref_excerpts = select_relevant_reference_excerpts(
        clean_topic, refs, max_chars=2600
    )
    if ref_excerpts:
        context_sections.append(f"Attached Reference Documents:\n{ref_excerpts}")

    if source_text and source_text.strip():
        context_sections.append(
            f"Conversation Explanation Context:\n{source_text.strip()[:2200]}"
        )

    combined_context = "\n\n".join(context_sections).strip()
    has_grounding = bool(combined_context)

    system_prompt = (
        "You are an expert AI Teaching Assistant creating a focused, exam-ready Topic Study PDF "
        "in clean ENGLISH ONLY.\n"
        "Return ONLY valid JSON with these exact keys (no markdown stars, concise text so JSON stays complete):\n"
        '- "summary": 2-3 crisp English sentences explaining this specific topic clearly\n'
        '- "important_factors": array of 5 objects {"timestamp": "MM:SS or Topic Point", "topic": "2-4 word subtopic", "fact": "1 clear English sentence"}\n'
        '- "visual_moments": array of 0-3 objects {"timestamp": "MM:SS", "focus": "diagram|slide|code", "caption": "1 sentence on what is shown"} '
        "(include ONLY if timestamped lecture excerpts exist; otherwise empty array [])\n"
        '- "takeaways": array of 3-4 short study takeaways for this topic\n'
        '- "diagram_title": short title for the topic concept diagram\n'
        '- "diagram_steps": array of 4 objects {"title": "Short step", "detail": "6-10 word explanation"} illustrating this topic flow'
    )
    user_prompt = (
        f"Requested Topic: {clean_topic}\n\n"
        + (
            f"Source Material (prioritize these facts and timestamps):\n{combined_context}\n\n"
            if has_grounding
            else "No external file/video matched; generate an accurate, concise academic guide for the requested topic.\n\n"
        )
        + "Return complete, valid JSON:"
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
            temperature=0.15,
            max_tokens=850,
            stream=False,
        )
    except Exception as exc:
        raise NotesGenerationError(f"Groq topic PDF generation failed: {exc}") from exc

    choices = getattr(completion, "choices", None) or []
    if not choices or not (choices[0].message.content or "").strip():
        raise NotesGenerationError("Groq returned empty topic notes.")

    notes = _parse_notes_json(choices[0].message.content, clean_topic)
    notes["diagram_image_base64"] = render_concept_diagram_png(
        video_title=clean_topic,
        diagram_title=notes.get("diagram_title") or f"{clean_topic} — Concept Flow",
        diagram_steps=notes.get("diagram_steps") or [],
    )

    keyframes: list[dict] = []
    if include_keyframes and video_row and transcript_data:
        target_moments = build_audio_target_moments(
            notes=notes,
            transcript_data=transcript_data,
            count=3,
        )
        if target_moments:
            keyframes = extract_lecture_keyframes(
                storage_path=video_row.get("storage_path") or "",
                video_url=video_row.get("video_url") or "",
                duration=video_row.get("duration"),
                transcript_data=transcript_data,
                target_moments=target_moments,
                count=3,
            )

    # Also embed any user-attached reference images inside the Topic PDF
    for ref in refs:
        if ref.get("image_base64"):
            keyframes.append(
                {
                    "timestamp": 0,
                    "label": "Reference Image",
                    "focus": "diagram",
                    "caption": f"Attached reference visual: {ref.get('filename') or 'image'}",
                    "image_base64": ref["image_base64"],
                }
            )

    pdf_bytes = build_study_notes_pdf(
        video_title=clean_topic,
        notes=notes,
        keyframes=keyframes,
    )
    return notes, keyframes, pdf_bytes
