"""Embeddings: the ONE BGE-M3 instance of the process and the adapter every user of vectors goes through.

``BGEM3Embedder``   production: normalized 1024-dimension vectors of the shared model (loaded once, on first use); queries are cached.
``HashingEmbedder`` tests and pipeline checks only: character n-gram feature hashing, deterministic and offline. It is not a semantic
                    model; ingestion refuses to write it anywhere except collections whose name ends in ``_test``.

The device and the cache size come from ``rag_agent.settings``. ``sentence_transformers`` is imported when the model is first needed, so
the knowledge-base commands do not pay for it.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
import time
import unicodedata
from functools import lru_cache
from typing import Protocol, Sequence

import numpy as np

from rag_agent.settings import load_settings

logger = logging.getLogger("uvicorn.error")

MODEL_NAME = "BAAI/bge-m3"
DIMENSION = 1024
_model_lock = threading.Lock()


class Embedder(Protocol):
    name: str
    dimension: int
    test_only: bool

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


@lru_cache(maxsize=1)
def _load_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_NAME, device=load_settings().embedding_device)


def get_embedding_model():
    with _model_lock:                                       # two first questions at once load one model, not two
        return _load_model()


@lru_cache(maxsize=1)
def _query_cache():
    @lru_cache(maxsize=load_settings().query_cache_size)
    def embed(normalized: str) -> np.ndarray:
        return np.asarray(get_embedding_model().encode(normalized, normalize_embeddings=True), dtype="float32")
    return embed


def embed_text(text: str) -> np.ndarray:
    """The query vector. Case and spacing do not matter; repeated questions come from the cache. Never logs the text."""
    normalized = " ".join(text.strip().casefold().split())
    if not normalized:
        raise ValueError("text is required.")
    cache = _query_cache()
    hits, started = cache.cache_info().hits, time.perf_counter()
    vector = cache(normalized)
    info = cache.cache_info()
    logger.info("rag_query_embedding_cache status=%s elapsed_ms=%.2f hits=%d misses=%d currsize=%d", "hit" if info.hits > hits else "miss",
                (time.perf_counter() - started) * 1000, info.hits, info.misses, info.currsize)
    return vector.copy()


class BGEM3Embedder:
    test_only = False
    name = MODEL_NAME
    dimension = DIMENSION

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        vectors = np.asarray(get_embedding_model().encode(list(texts), normalize_embeddings=True, batch_size=16), dtype="float32")
        if vectors.ndim != 2 or vectors.shape[1] != DIMENSION:
            raise ValueError("embedding model returned an unexpected shape")
        return vectors

    def embed_query(self, text: str) -> np.ndarray:
        return embed_text(text)


_KEEP = re.compile(r"[a-z0-9_\u0621-\u063A\u0641-\u064A\u0660-\u0669\u0671-\u06D3]+")
_ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})


def fold(text: str) -> str:
    """Lower-case, no Arabic diacritics/tatweel, unified alef/ya/ta marbuta: the shared normal form of lexical matching."""
    text = unicodedata.normalize("NFKC", text).lower().translate(_ARABIC_FOLD)
    return "".join(ch for ch in text if not (unicodedata.category(ch) == "Mn" or ch == "\u0640"))


class HashingEmbedder:
    name = "test-hashing-char-ngrams-v1"
    test_only = True

    def __init__(self, dimension: int = 512):
        self.dimension = dimension

    def _vector(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dimension, dtype="float32")
        for word in _KEEP.findall(fold(text)):
            padded = f" {word} "
            for n in (3, 4):
                for i in range(max(1, len(padded) - n + 1)):
                    gram = padded[i:i + n].encode("utf-8")
                    h = int.from_bytes(hashlib.blake2b(gram, digest_size=8).digest(), "little")
                    vector[h % self.dimension] += 1.0 if (h >> 63) == 0 else -1.0
        norm = math.sqrt(float(np.dot(vector, vector)))
        return vector / norm if norm else vector

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        return np.stack([self._vector(t) for t in texts]) if texts else np.zeros((0, self.dimension), dtype="float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self._vector(text)


def get_embedder(name: str) -> Embedder:
    if name in ("bge-m3", "BAAI/bge-m3", "default"):
        return BGEM3Embedder()
    if name == "hashing":
        return HashingEmbedder()
    raise ValueError(f"unknown embedder {name!r} (bge-m3 | hashing)")
