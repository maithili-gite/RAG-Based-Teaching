import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

GROQ_MAX_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MB Groq Whisper upload limit
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


class AudioExtractionError(Exception):
    """Raised when FFmpeg audio extraction fails."""


def get_ffmpeg_bin() -> Optional[str]:
    """Return system `ffmpeg` binary if available, else bundled `imageio-ffmpeg` binary."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def get_media_duration(file_path: Path) -> Optional[float]:
    """Return media duration in seconds using ffprobe, or fallback to ffmpeg -i parsing."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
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
        if result.returncode == 0:
            try:
                return round(float(result.stdout.strip()), 2)
            except ValueError:
                pass

    ffmpeg_bin = get_ffmpeg_bin()
    if not ffmpeg_bin:
        return None

    probe = subprocess.run(
        [ffmpeg_bin, "-i", str(file_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    match = _DURATION_RE.search(probe.stderr or "")
    if not match:
        return None

    hrs, mins, secs = int(match.group(1)), int(match.group(2)), float(match.group(3))
    return round(hrs * 3600 + mins * 60 + secs, 2)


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
    ffmpeg_bin = get_ffmpeg_bin()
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
        "-nostdin",
        "-y",
        "-threads",
        "0",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "24k",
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

    duration = get_media_duration(output_mp3_path) or get_media_duration(video_path)
    return output_mp3_path, duration


def split_audio_for_groq(
    audio_path: Path,
    segment_seconds: int = 900,
) -> tuple[list[tuple[float, Path]], list[Path]]:
    """
    Split long lecture audio (1-2+ hours) into ~15-minute stream-copied MP3 chunks
    so every chunk stays well under Groq's 25 MB limit and can be transcribed in parallel.
    Returns (list of (start_offset_seconds, chunk_path), temp_files_to_cleanup).
    """
    if not audio_path.exists():
        raise AudioExtractionError(f"Audio file not found for splitting: {audio_path}")

    total_dur = get_media_duration(audio_path) or 0.0
    file_bytes = audio_path.stat().st_size
    if total_dur <= segment_seconds and file_bytes <= GROQ_MAX_AUDIO_BYTES:
        return [(0.0, audio_path)], []

    ffmpeg_bin = get_ffmpeg_bin()
    if not ffmpeg_bin:
        if file_bytes <= GROQ_MAX_AUDIO_BYTES:
            return [(0.0, audio_path)], []
        raise AudioExtractionError("FFmpeg is required to split long audio files.")

    chunk_dir = audio_path.parent / f"{audio_path.stem}_chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    pattern = chunk_dir / "part_%03d.mp3"

    split_cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-y",
        "-i",
        str(audio_path),
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-c",
        "copy",
        "-reset_timestamps",
        "1",
        str(pattern),
    ]
    res = subprocess.run(split_cmd, capture_output=True, text=True, check=False)
    part_files = sorted(chunk_dir.glob("part_*.mp3"))

    if res.returncode != 0 or not part_files:
        shutil.rmtree(chunk_dir, ignore_errors=True)
        if file_bytes <= GROQ_MAX_AUDIO_BYTES:
            return [(0.0, audio_path)], []
        raise AudioExtractionError("Failed to split long audio into Groq-sized chunks.")

    chunks_with_offsets: list[tuple[float, Path]] = []
    offset = 0.0
    for part in part_files:
        if part.stat().st_size > GROQ_MAX_AUDIO_BYTES:
            raise AudioExtractionError(
                f"Audio segment {part.name} exceeded 25 MB; lower audio bitrate."
            )
        part_dur = get_media_duration(part) or float(segment_seconds)
        chunks_with_offsets.append((round(offset, 2), part))
        offset += part_dur

    return chunks_with_offsets, part_files


def ensure_browser_playable_mp4(
    source_path: Path,
    output_path: Optional[Path] = None,
    fast_remux_only: bool = False,
) -> Path:
    """
    Verify whether `source_path` is a true browser-playable fast-start MP4 (H.264 + AAC).
    If it is an MPEG-TS stream disguised as .mp4, MKV, AVI, or un-faststarted MP4,
    remux (fast `-c copy`) or transcode into a web-ready ISO MP4 (`+faststart`).
    """
    if not source_path.exists():
        return source_path

    # Quick magic-byte check: genuine MP4/MOV has `ftyp` at offset 4..8
    with open(source_path, "rb") as f:
        header = f.read(16)
    has_ftyp = len(header) >= 8 and header[4:8] == b"ftyp"

    ffmpeg_bin = get_ffmpeg_bin()
    if not ffmpeg_bin:
        return source_path

    probe = subprocess.run(
        [ffmpeg_bin, "-i", str(source_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    stderr = probe.stderr or ""
    is_mpegts = "Input #0, mpegts" in stderr
    is_mp4_fmt = "Input #0, mov,mp4," in stderr
    has_h264 = "Video: h264" in stderr
    has_aac_or_no_audio = ("Audio: aac" in stderr) or ("Audio:" not in stderr)

    if has_ftyp and is_mp4_fmt and has_h264 and has_aac_or_no_audio:
        return source_path

    target_path = output_path or source_path.with_name(f"{source_path.stem}_web.mp4")
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # Fast remux (zero re-encoding, ~0.5s) when streams are already H.264 / AAC
    if has_h264 and has_aac_or_no_audio:
        remux_cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(source_path),
            "-c:v",
            "copy",
        ]
        if "Audio: aac" in stderr:
            remux_cmd.extend(["-c:a", "copy"])
            if is_mpegts:
                remux_cmd.extend(["-bsf:a", "aac_adtstoasc"])
        remux_cmd.extend(["-movflags", "+faststart", str(target_path)])

        res = subprocess.run(remux_cmd, capture_output=True, text=True, timeout=90, check=False)
        if res.returncode == 0 and target_path.exists() and target_path.stat().st_size > 0:
            return target_path

    if fast_remux_only:
        return source_path

    # Fallback transcode for AVI / HEVC / VP9 / MP3-in-MKV so Chrome/Edge/Safari can stream inline
    transcode_cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(source_path),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(target_path),
    ]
    res = subprocess.run(transcode_cmd, capture_output=True, text=True, timeout=300, check=False)
    if res.returncode == 0 and target_path.exists() and target_path.stat().st_size > 0:
        return target_path

    target_path.unlink(missing_ok=True)
    return source_path
    return output_mp3_path, duration
