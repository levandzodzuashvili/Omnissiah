"""Local embedding via sentence-transformers. No API key, runs on CPU."""
from __future__ import annotations
import asyncio
from sentence_transformers import SentenceTransformer

from utils.config import EMBEDDING_MODEL, EMBEDDING_DIMENSIONS

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


async def embed_text(text: str) -> list[float]:
    """Encode in a worker thread to avoid blocking the event loop."""
    def _encode() -> list[float]:
        vec = _get_model().encode(text, normalize_embeddings=True)
        out = vec.tolist()
        assert len(out) == EMBEDDING_DIMENSIONS, (
            f"embedding dim {len(out)} != configured EMBEDDING_DIMENSIONS={EMBEDDING_DIMENSIONS}"
        )
        return out
    return await asyncio.to_thread(_encode)
