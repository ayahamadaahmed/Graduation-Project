"""Start and stop of the Medical RAG inside the Backend: the only two calls ``app/main.py`` makes.

    app.state.medmind_medical_chat = await lifecycle.start(qwen_planner, gpt_model)
    await lifecycle.stop()

``start`` warms BGE-M3, loads and validates the knowledge base, checks the index against it and installs the medical chat stage. No failure
here stops the Backend or touches booking: without the model or a matching index, retrieval is lexical only; without a valid knowledge
base, medical and provider-knowledge answers are unavailable. Each case is one clear log line.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from rag_agent.medical_information import chat, runtime
from rag_agent.medical_information.models import medical_models
from rag_agent.settings import load_settings

logger = logging.getLogger("uvicorn.error")
_WARMUP = ("What is a complete blood count?", "يعني إيه السكر التراكمي؟")


def _warm_embeddings():
    """The embedder with its model loaded and used once, or None when it cannot be loaded."""
    from rag_agent.embeddings import BGEM3Embedder

    started = time.perf_counter()
    try:
        embedder = BGEM3Embedder()
        for text in _WARMUP:
            embedder.embed_query(text)
    except Exception as exc:  # noqa: BLE001 - lexical retrieval still works
        logger.error("rag_embedding_warmup status=failed error_type=%s", type(exc).__name__)
        return None
    logger.info("rag_embedding_warmup total_ms=%.2f status=success", (time.perf_counter() - started) * 1000)
    return embedder


def _build(qwen_planner: Any, gpt_model: Any):
    settings = load_settings()
    try:
        return runtime.build_runtime(models=medical_models(qwen_planner, gpt_model, settings), embedder=_warm_embeddings(), settings=settings)
    except Exception as exc:  # noqa: BLE001 - a missing or invalid knowledge base disables medical answers, never booking
        logger.error("medkb_disabled reason=%s detail=%s", type(exc).__name__, str(exc)[:300])
        return None


async def start(qwen_planner: Any, gpt_model: Any) -> "chat.MedicalChat | None":
    """The installed chat bridge, or None when medical answers are off (the setting, or no valid knowledge base)."""
    built = await asyncio.to_thread(_build, qwen_planner, gpt_model)
    runtime.share(built)
    if built is not None and not built.settings.medical_info:
        logger.info("medkb_medical_info off (MEDMIND_MEDICAL_INFO)")
        built = None
    return chat.install(chat.MedicalChat(built) if built is not None else None)


async def stop() -> None:
    """Stops answering and releases the local index lock."""
    from rag_agent.vector_store.qdrant import close_all

    chat.install(None)
    runtime.share(None)
    await asyncio.to_thread(close_all)
