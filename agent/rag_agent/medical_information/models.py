"""The answer models: the SAME Qwen (Groq) and GPT clients the app creates at start-up, behind the booking agent's one request layer
(``medmind.models.requests.ModelPair``) with the label "medical": its own circuit, timeouts and log lines. Qwen first; GPT only when Qwen
fails, is too slow or gives an answer the checks refuse. No provider, model or client of its own."""
from __future__ import annotations

from typing import Any

from rag_agent.settings import KBSettings, load_settings

MAX_TOKENS = 450


def medical_models(qwen_planner: Any, gpt_model: Any, settings: KBSettings | None = None) -> Any:
    from medmind.models.requests import ModelPair

    if qwen_planner is None and gpt_model is None:
        return None
    settings = settings or load_settings()
    return ModelPair(primary=qwen_planner, fallback=gpt_model, max_tokens=MAX_TOKENS, label="medical", temperature=0.2,
                     primary_timeout=settings.primary_timeout, fallback_timeout=settings.fallback_timeout, fallback_attempts=1)
