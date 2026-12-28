import logging
import threading
from typing import Optional

from fastembed import TextEmbedding

from app.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = settings.fastembed_model
EMBEDDING_DIM = 384
EMBED_BATCH_SIZE = 64

_model_lock = threading.Lock()
_embedding_model: Optional[TextEmbedding] = None


class EmbeddingError(Exception):
    """Raised when FastEmbed embedding generation fails."""


def get_embedding_model() -> TextEmbedding:
    """
    Return the singleton FastEmbed TextEmbedding model (`BAAI/bge-small-en-v1.5`, 384-dim).
    Initialized once per process so it is not reloaded per request.
    """
    global _embedding_model
    if _embedding_model is None:
        with _model_lock:
            if _embedding_model is None:
                logger.info("Loading FastEmbed model '%s'...", EMBEDDING_MODEL)
                _embedding_model = TextEmbedding(model_name=EMBEDDING_MODEL)
                logger.info("FastEmbed model '%s' ready.", EMBEDDING_MODEL)
    return _embedding_model


def generate_embedding(text: str) -> list[float]:
    """Generate a single 384-dim embedding vector for text using FastEmbed."""
    if not text or not text.strip():
        raise EmbeddingError("Cannot generate embedding for empty text.")

    vectors = generate_embeddings_batch([text], batch_size=1)
    return vectors[0]


def generate_embeddings_batch(
    texts: list[str],
    batch_size: int = EMBED_BATCH_SIZE,
) -> list[list[float]]:
    """Batch-embed a list of strings on CPU using FastEmbed."""
    if not texts:
        return []

    for idx, text in enumerate(texts):
        if not text or not text.strip():
            raise EmbeddingError(
                f"Cannot generate embedding for empty text at index {idx}."
            )

    try:
        model = get_embedding_model()
        raw_vectors = list(model.embed(texts, batch_size=max(1, batch_size)))
        return [[float(x) for x in vec] for vec in raw_vectors]
    except Exception as exc:
        raise EmbeddingError(f"FastEmbed embedding generation failed: {exc}") from exc


def generate_embeddings_for_chunks(
    video_id: str,
    chunks: list[dict],
    existing_embeddings: Optional[dict[str, dict]] = None,
    force: bool = False,
) -> tuple[list[dict], int]:
    """
    Generate FastEmbed 384-dim embeddings for all transcript chunks in batches,
    reusing cached vectors when available unless force=True.
    Returns (embedding_records, newly_generated_count).
    """
    if not chunks:
        raise EmbeddingError("No transcript chunks found to embed.")

    existing_map = existing_embeddings or {}
    records: list[Optional[dict]] = [None] * len(chunks)
    pending_indices: list[int] = []
    pending_texts: list[str] = []

    for idx, chunk in enumerate(chunks):
        chunk_id = chunk["chunk_id"]
        existing = existing_map.get(chunk_id)

        if (
            not force
            and existing
            and existing.get("embedding")
            and len(existing["embedding"]) == EMBEDDING_DIM
            and existing.get("text") == chunk["text"]
        ):
            records[idx] = existing
        else:
            pending_indices.append(idx)
            pending_texts.append(chunk["text"])

    newly_generated = len(pending_indices)
    if pending_texts:
        vectors = generate_embeddings_batch(pending_texts, batch_size=EMBED_BATCH_SIZE)
        for idx, vector in zip(pending_indices, vectors):
            chunk = chunks[idx]
            records[idx] = {
                "video_id": video_id,
                "chunk_id": chunk["chunk_id"],
                "chunk_index": chunk["chunk_index"],
                "text": chunk["text"],
                "start_time": chunk["start_time"],
                "end_time": chunk["end_time"],
                "model_name": EMBEDDING_MODEL,
                "embedding_dim": len(vector),
                "embedding": vector,
            }

    final_records = [rec for rec in records if rec is not None]
    return final_records, newly_generated
