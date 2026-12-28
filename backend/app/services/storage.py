import logging
import mimetypes
import shutil
from pathlib import Path
from typing import Optional

import requests
from supabase import Client, create_client

from app.config import settings

logger = logging.getLogger(__name__)

_supabase_client: Optional[Client] = None
LOCAL_UPLOADS_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"


def get_local_video_path(storage_path: str) -> Optional[Path]:
    """Resolve `local://...` storage paths on disk (used when files exceed Supabase free 50 MB cap)."""
    if not storage_path or not storage_path.startswith("local://"):
        return None
    rel = storage_path[len("local://") :].lstrip("/")
    return LOCAL_UPLOADS_DIR / rel


class StorageError(RuntimeError):
    """Raised when Supabase Storage upload, download, or deletion fails."""


def get_supabase_client() -> Client:
    """Return a cached Supabase client using the service role key."""
    global _supabase_client
    if _supabase_client is None:
        url = (settings.supabase_url or "").strip()
        key = (settings.supabase_service_role_key or "").strip()
        if not url or not key:
            raise StorageError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be configured."
            )
        _supabase_client = create_client(url, key)
    return _supabase_client


def _guess_content_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    mapping = {
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
        ".mkv": "video/x-matroska",
    }
    return mapping.get(ext) or mimetypes.guess_type(filename)[0] or "application/octet-stream"


def upload_video_to_supabase(
    local_file_path: Path,
    video_id: str,
    original_filename: str,
    user_id: Optional[str] = None,
) -> tuple[str, str]:
    """
    Upload a video file to Supabase Storage under the user's folder and return
    (storage_path, video_url). If a large 1-2 hour lecture exceeds Supabase's
    free-tier 50 MB single-object cap, stores cleanly in local backend uploads
    so long local lectures continue processing and streaming without failing.
    """
    ext = Path(original_filename).suffix.lower() or ".mp4"
    owner_prefix = f"{user_id}/" if user_id else ""
    rel_path = f"{owner_prefix}{video_id}/{video_id}{ext}"

    client = get_supabase_client()
    bucket = settings.supabase_storage_bucket
    content_type = _guess_content_type(original_filename)

    try:
        with open(local_file_path, "rb") as f:
            client.storage.from_(bucket).upload(
                path=rel_path,
                file=f,
                file_options={"content-type": content_type, "upsert": "true"},
            )
        public_url = client.storage.from_(bucket).get_public_url(rel_path)
        if not public_url:
            raise StorageError("Supabase Storage did not return a public video URL.")
        return rel_path, public_url
    except Exception as exc:
        err_lower = str(exc).lower()
        is_size_limit = (
            "exceeded the maximum allowed size" in err_lower
            or "payload too large" in err_lower
            or "413" in err_lower
        )
        if is_size_limit or (
            settings.app_env != "production" and local_file_path.stat().st_size > 48 * 1024 * 1024
        ):
            dest = LOCAL_UPLOADS_DIR / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_file_path, dest)
            logger.warning(
                "Video %s (%d MB) stored locally at %s because Supabase object size limit was reached.",
                video_id,
                round(local_file_path.stat().st_size / (1024 * 1024), 1),
                dest,
            )
            return f"local://{rel_path}", f"/api/videos/{video_id}/stream"
        raise StorageError(f"Failed to upload video to Supabase Storage: {exc}") from exc


def get_playable_video_url(storage_path: str, stored_url: str) -> str:
    """
    Return a playable URL or local path for the lecture video player and FFmpeg.
    """
    local_path = get_local_video_path(storage_path)
    if local_path and local_path.exists():
        return str(local_path)
    if storage_path:
        try:
            client = get_supabase_client()
            signed = client.storage.from_(settings.supabase_storage_bucket).create_signed_url(
                storage_path, 3600
            )
            if isinstance(signed, dict):
                url = signed.get("signedURL") or signed.get("signedUrl")
                if url:
                    return url
        except Exception as exc:
            logger.debug("Could not create signed URL, using stored URL: %s", exc)
    return stored_url


def get_playable_video_urls_batch(storage_paths: list[str]) -> dict[str, str]:
    """Batch-generate 1-hour signed URLs for multiple storage paths in one request."""
    clean_paths = [p for p in storage_paths if p]
    if not clean_paths:
        return {}
    try:
        client = get_supabase_client()
        results = client.storage.from_(settings.supabase_storage_bucket).create_signed_urls(
            clean_paths, 3600
        )
        mapping: dict[str, str] = {}
        if isinstance(results, list):
            for entry in results:
                if isinstance(entry, dict):
                    path = entry.get("path")
                    url = entry.get("signedURL") or entry.get("signedUrl")
                    if path and url:
                        mapping[path] = url
        return mapping
    except Exception as exc:
        logger.debug("Batch signed URL generation failed: %s", exc)
        return {}


def download_video_to_temp(
    storage_path: str,
    video_url: str,
    destination_path: Path,
) -> Path:
    """
    Copy a locally-stored large lecture or stream from Supabase Storage in 1 MB chunks.
    """
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    local_path = get_local_video_path(storage_path)
    if local_path and local_path.exists():
        shutil.copy2(local_path, destination_path)
        return destination_path

    stream_url = get_playable_video_url(storage_path, video_url)

    if stream_url:
        try:
            with requests.get(stream_url, stream=True, timeout=180) as resp:
                resp.raise_for_status()
                with open(destination_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
            if destination_path.exists() and destination_path.stat().st_size > 0:
                return destination_path
        except Exception as exc:
            destination_path.unlink(missing_ok=True)
            logger.warning("HTTP stream download failed, trying Supabase SDK: %s", exc)

    if storage_path and settings.supabase_url and settings.supabase_service_role_key:
        try:
            client = get_supabase_client()
            data = client.storage.from_(settings.supabase_storage_bucket).download(storage_path)
            with open(destination_path, "wb") as f:
                f.write(data)
            if destination_path.exists() and destination_path.stat().st_size > 0:
                return destination_path
        except Exception as exc:
            destination_path.unlink(missing_ok=True)
            raise StorageError(f"Failed to download video from storage: {exc}") from exc

    raise StorageError("No valid video URL or storage path available to download.")


def delete_video_from_supabase(storage_path: str) -> None:
    """Delete a video object from Supabase Storage or local fallback disk."""
    if not storage_path:
        return
    local_path = get_local_video_path(storage_path)
    if local_path:
        local_path.unlink(missing_ok=True)
        return
    try:
        client = get_supabase_client()
        client.storage.from_(settings.supabase_storage_bucket).remove([storage_path])
    except Exception as exc:
        logger.warning("Failed to delete '%s' from Supabase Storage: %s", storage_path, exc)
