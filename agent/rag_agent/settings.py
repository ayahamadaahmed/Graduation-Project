"""The one configuration path of the Medical RAG: every setting is read here, from the environment, and nowhere else in this package.

``load_settings()`` reads at call time (no import-time side effects), so the values of ``<Backend>/.env`` count however the process was
started. The knowledge base is not configurable: it is ``agent/rag_agent/knowledge_base`` (tests and the operator commands may pass a
root explicitly). README.md lists the variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_COLLECTION = "medmind_kb_v3"
DEFAULT_LOCAL_PATH = "data/medkb_qdrant"              # relative to the Backend folder, never to the working directory


def _text(name: str, default: str) -> str:
    return os.getenv(name, "").strip() or default


def _csv(name: str, default: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in os.getenv(name, default).split(",") if item.strip())


def _number(name: str, default: float, low: float | None = None, high: float | None = None) -> float:
    try:
        value = float(os.getenv(name, "") or default)
    except ValueError:
        return default
    if low is not None:
        value = max(low, value)
    return value if high is None else min(high, value)


def _on(name: str, default: str) -> bool:
    return _text(name, default).lower() not in ("off", "0", "false", "no")


@dataclass(frozen=True)
class KBSettings:
    # index
    collection: str = DEFAULT_COLLECTION
    qdrant_url: str = "http://127.0.0.1:6333"
    mode: str = "local"                           # local: embedded storage on disk (one process) | remote: a Qdrant server (qdrant_url)
    local_path: str = DEFAULT_LOCAL_PATH
    qdrant_api_key: str | None = field(default=None, repr=False)
    # what may be served
    allowed_review_statuses: tuple[str, ...] = ("reviewed", "demo_only")
    environments: tuple[str, ...] = ("graduation_demo", "production")
    # retrieval
    min_dense_score: float = 0.50
    provider_min_dense_score: float = 0.35        # reception knowledge (rag_agent.service): the model still has to confirm the answer is there
    retrieval_timeout_seconds: float = 4.0
    corroboration: bool = False                   # option, off: see rag_agent.retrieval.hybrid (evidence)
    corroborated_min_score: float = 0.40
    # embeddings
    embedding_device: str = "cpu"
    query_cache_size: int = 256
    # answers
    medical_info: bool = True                     # off: every turn is the Booking Agent's
    primary_timeout: float = 5.0                  # Qwen
    fallback_timeout: float = 8.0                 # GPT


def load_settings() -> KBSettings:
    return KBSettings(
        collection=_text("MEDMIND_KB_COLLECTION", DEFAULT_COLLECTION),
        qdrant_url=_text("QDRANT_URL", "http://127.0.0.1:6333"),
        mode=_text("MEDMIND_KB_MODE", "local").lower(),
        local_path=_text("MEDMIND_KB_LOCAL_PATH", DEFAULT_LOCAL_PATH),
        qdrant_api_key=os.getenv("QDRANT_API_KEY") or None,
        # The graduation demo serves demo_only content; a real deployment sets this to "reviewed".
        allowed_review_statuses=_csv("MEDMIND_KB_ALLOWED_REVIEW", "reviewed,demo_only"),
        environments=_csv("MEDMIND_KB_ENVIRONMENTS", "graduation_demo,production"),
        min_dense_score=_number("MEDMIND_KB_MIN_SCORE", 0.50),     # calibrated for BGE-M3 with: python -m rag_agent evaluate
        provider_min_dense_score=_number("MEDMIND_KB_PROVIDER_MIN_SCORE", 0.35),
        retrieval_timeout_seconds=_number("MEDMIND_KB_RETRIEVAL_TIMEOUT", 4.0),
        corroboration=_text("MEDMIND_KB_CORROBORATION", "off").lower() in ("on", "1", "true", "yes"),
        corroborated_min_score=_number("MEDMIND_KB_CORROBORATED_MIN_SCORE", 0.40),
        embedding_device=_text("RAG_EMBEDDING_DEVICE", "cpu").lower(),
        query_cache_size=int(_number("RAG_QUERY_EMBEDDING_CACHE_SIZE", 256, 0)),
        medical_info=_on("MEDMIND_MEDICAL_INFO", "on"),
        primary_timeout=_number("MEDMIND_MEDICAL_PRIMARY_TIMEOUT", 5.0, 1.0, 30.0),
        fallback_timeout=_number("MEDMIND_MEDICAL_FALLBACK_TIMEOUT", 8.0, 1.0, 30.0),
    )


def load_env_file(path: str | os.PathLike[str] | None = None):
    """The operator commands fill the environment from ``<Backend>/.env`` exactly like the app does (variables already set win; the file
    only fills the rest). ``MEDMIND_ENV_FILE`` points elsewhere (tests). Returns the file used, or None. Values are never printed."""
    from pathlib import Path

    from rag_agent.knowledge.paths import backend_root

    target = Path(path or os.getenv("MEDMIND_ENV_FILE") or backend_root() / ".env")
    if not target.is_file():
        return None
    try:
        from dotenv import load_dotenv
    except ImportError:                                   # python-dotenv is an app dependency; without it, the environment as is
        return None
    load_dotenv(target, override=False)
    return target
