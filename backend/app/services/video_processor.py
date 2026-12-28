import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

GROQ_MAX_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MB Groq Whisper upload limit


class AudioExtractionError(Exception):
    """Raised when FFmpeg audio extraction fails."""


def get_media_duration(file_path: Path) -> Optional[float]:
    """Return media duration in seconds using ffprobe, or None if unavailable."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return None

    result = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None

    try:
        return round(float(result.stdout.strip()), 2)
    except ValueError:
        return None


def extract_audio_for_whisper(
    video_path: Path,
    output_mp3_path: Optional[Path] = None,
    video_id: Optional[str] = None,
) -> tuple[Path, Optional[float]]:
    """
    Extract audio from a video file as 16 kHz mono MP3 at 32 kbps into a temporary
    directory so even long lectures stay under Groq's 25 MB upload limit.
    Returns (output_mp3_path, duration_seconds).
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioExtractionError(
            "FFmpeg is not installed or not available in system PATH."
        )

    if not video_path.exists():
        raise AudioExtractionError(f"Source video file not found: {video_path}")

    if output_mp3_path is None:
        temp_dir = Path(tempfile.gettempdir()) / "rag_teaching_assistant"
        temp_dir.mkdir(parents=True, exist_ok=True)
        name_stem = video_id or video_path.stem
        output_mp3_path = temp_dir / f"{name_stem}.mp3"
    else:
        output_mp3_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        str(output_mp3_path),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        output_mp3_path.unlink(missing_ok=True)
        stderr_tail = (result.stderr or "").strip().splitlines()[-3:]
        detail = " ".join(stderr_tail) if stderr_tail else "Unknown FFmpeg error."
        raise AudioExtractionError(f"FFmpeg audio extraction failed: {detail}")

    if not output_mp3_path.exists() or output_mp3_path.stat().st_size == 0:
        output_mp3_path.unlink(missing_ok=True)
        raise AudioExtractionError(
            "FFmpeg completed without producing a valid audio file."
        )

    if output_mp3_path.stat().st_size > GROQ_MAX_AUDIO_BYTES:
        size_mb = round(output_mp3_path.stat().st_size / (1024 * 1024), 2)
        output_mp3_path.unlink(missing_ok=True)
        raise AudioExtractionError(
            f"Extracted MP3 ({size_mb} MB) exceeds Groq's 25 MB audio limit."
        )

    duration = get_media_duration(output_mp3_path) or get_media_duration(video_path)
    return output_mp3_path, duration
