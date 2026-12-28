import base64
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

from PIL import Image
from pypdf import PdfReader

MAX_REFERENCE_BYTES = 15 * 1024 * 1024  # 15 MB per file
MAX_EXTRACTED_CHARS = 120_000

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".json",
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".html",
    ".htm",
    ".css",
    ".sql",
    ".java",
    ".c",
    ".cpp",
    ".yaml",
    ".yml",
    ".xml",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


class ReferenceExtractionError(Exception):
    """Raised when an uploaded chat reference cannot be parsed."""


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def _extract_pdf_text(raw_bytes: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ReferenceExtractionError(f"Could not open PDF file: {exc}") from exc

    if getattr(reader, "is_encrypted", False):
        raise ReferenceExtractionError(
            "This PDF is password-protected. Please upload an unencrypted PDF."
        )

    pages: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            txt = (page.extract_text() or "").strip()
        except Exception:
            txt = ""
        if txt:
            pages.append(f"[Page {idx}]\n{txt}")

    joined = _clean_whitespace("\n\n".join(pages))
    if not joined:
        raise ReferenceExtractionError(
            "No selectable text could be extracted from this PDF (it may be scanned images)."
        )
    return joined[:MAX_EXTRACTED_CHARS]


def _extract_docx_text(raw_bytes: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception as exc:
        raise ReferenceExtractionError(f"Could not read DOCX file: {exc}") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for para in root.iter():
        if para.tag.endswith("}p"):
            runs = [
                el.text for el in para.iter() if el.tag.endswith("}t") and el.text
            ]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)

    joined = _clean_whitespace("\n".join(paragraphs))
    if not joined:
        raise ReferenceExtractionError("DOCX document appears to be empty.")
    return joined[:MAX_EXTRACTED_CHARS]


def _extract_pptx_text(raw_bytes: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            slide_names = sorted(
                (
                    n
                    for n in zf.namelist()
                    if re.match(r"^ppt/slides/slide\d+\.xml$", n)
                ),
                key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
            )
            slides: list[str] = []
            for idx, name in enumerate(slide_names, start=1):
                root = ET.fromstring(zf.read(name))
                texts = [
                    el.text.strip()
                    for el in root.iter()
                    if el.tag.endswith("}t") and el.text and el.text.strip()
                ]
                if texts:
                    slides.append(f"[Slide {idx}]\n" + " ".join(texts))
    except Exception as exc:
        raise ReferenceExtractionError(f"Could not read PPTX file: {exc}") from exc

    joined = _clean_whitespace("\n\n".join(slides))
    if not joined:
        raise ReferenceExtractionError("PPTX presentation contains no readable text.")
    return joined[:MAX_EXTRACTED_CHARS]


def _extract_image_reference(filename: str, raw_bytes: bytes) -> tuple[str, str]:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            w, h = rgb.size
            if w > 960:
                new_h = max(1, int(h * (960 / w)))
                rgb = rgb.resize((960, new_h))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=86)
            img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as exc:
        raise ReferenceExtractionError(f"Could not process image file: {exc}") from exc

    desc = (
        f"[Attached Visual Image Reference: {filename} ({w}x{h}) — "
        "stored for visual reference and Topic PDF embedding.]"
    )
    return desc, img_b64


def extract_reference_content(filename: str, raw_bytes: bytes) -> dict:
    """
    Parse an uploaded reference document (PDF, DOCX, PPTX, TXT/MD/code, or Image)
    into structured text and optional compressed JPEG base64 preview.
    """
    if not raw_bytes:
        raise ReferenceExtractionError("Uploaded reference file is empty.")
    if len(raw_bytes) > MAX_REFERENCE_BYTES:
        raise ReferenceExtractionError(
            "Reference file exceeds the 15 MB size limit."
        )

    ext = Path(filename or "reference.txt").suffix.lower()
    if ext == ".pdf":
        return {
            "file_type": "pdf",
            "extracted_text": _extract_pdf_text(raw_bytes),
            "image_base64": None,
        }
    if ext == ".docx":
        return {
            "file_type": "docx",
            "extracted_text": _extract_docx_text(raw_bytes),
            "image_base64": None,
        }
    if ext == ".pptx":
        return {
            "file_type": "pptx",
            "extracted_text": _extract_pptx_text(raw_bytes),
            "image_base64": None,
        }
    if ext in IMAGE_EXTENSIONS:
        txt, img_b64 = _extract_image_reference(filename, raw_bytes)
        return {
            "file_type": "image",
            "extracted_text": txt,
            "image_base64": img_b64,
        }
    if ext in TEXT_EXTENSIONS or not ext:
        decoded = _clean_whitespace(raw_bytes.decode("utf-8", errors="replace"))
        if not decoded:
            raise ReferenceExtractionError("Uploaded text file is empty.")
        return {
            "file_type": ext.lstrip(".") or "txt",
            "extracted_text": decoded[:MAX_EXTRACTED_CHARS],
            "image_base64": None,
        }

    raise ReferenceExtractionError(
        f"Unsupported file type '{ext}'. Upload PDF, DOCX, PPTX, TXT/MD/code, or PNG/JPG images."
    )


def select_relevant_reference_excerpts(
    query: str,
    references: list[dict],
    max_chars: int = 3600,
) -> str:
    """
    Select the most relevant passages across user-attached reference documents
    for the given question or topic using lightweight chunk keyword scoring.
    """
    if not references:
        return ""

    query_terms = {
        w
        for w in re.findall(r"[a-zA-Z0-9_]{2,}", (query or "").lower())
        if w not in {"what", "when", "where", "which", "about", "from", "with", "this", "that", "explain", "create", "extract", "pdf"}
    }

    scored_blocks: list[tuple[float, str, str]] = []
    for ref in references:
        fname = ref.get("filename") or "reference"
        text = (ref.get("extracted_text") or "").strip()
        if not text:
            continue

        # Short references can be included directly
        if len(text) <= max_chars // max(1, len(references)):
            scored_blocks.append((10.0, fname, text))
            continue

        # Split longer documents into ~650-char chunks with slight overlap
        chunk_size = 650
        step = 520
        for start in range(0, len(text), step):
            chunk = text[start : start + chunk_size].strip()
            if not chunk:
                continue
            chunk_lower = chunk.lower()
            hits = sum(1 for t in query_terms if t in chunk_lower) if query_terms else 1
            pos_bonus = 0.2 if start == 0 else 0.0
            scored_blocks.append((hits + pos_bonus, fname, chunk))

    if not scored_blocks:
        return ""

    scored_blocks.sort(key=lambda item: item[0], reverse=True)

    selected: list[str] = []
    total_len = 0
    for idx, (_, fname, chunk) in enumerate(scored_blocks, start=1):
        block = f"[Reference: {fname} | Excerpt {idx}]\n{chunk}"
        if total_len + len(block) > max_chars and selected:
            break
        selected.append(block)
        total_len += len(block) + 2

    return "\n\n".join(selected)
