"""Compose the Clinical Notes LLM from already-built provider clients."""

from __future__ import annotations

from typing import Any

from medscribe.adapters.cloud_llm import (
    FallbackLLM,
    GroqJSONLLM,
    MetricsSink,
    OpenAIJSONLLM,
)

from medscribe.config import LLMSettings

from medscribe.ports.llm import LLMPort


def build_clinical_llm(
    settings: LLMSettings,
    *,
    groq_client: Any,
    openai_chat_model: Any | None = None,
    metrics_sink: MetricsSink | None = None,
) -> LLMPort:
    """Qwen (Groq) first, GPT as a sequential fallback when enabled.

    Raises before any client is touched if cloud LLMs are not allowed.
    """

    if not settings.allow_cloud_llm:
        raise RuntimeError(
            "Cloud LLM use is disabled for Clinical Notes. Set "
            "CLINICAL_NOTES_ALLOW_CLOUD_LLM=true only for synthetic data "
            "or after privacy approval."
        )

    primary = GroqJSONLLM(
        groq_client,
        model=settings.qwen_model,
        timeout_seconds=settings.qwen_timeout_seconds,
        max_tokens=settings.qwen_max_tokens,
        metrics_sink=metrics_sink,
    )

    fallback: OpenAIJSONLLM | None = None

    if settings.fallback_enabled:
        if openai_chat_model is None:
            raise RuntimeError(
                "LLM fallback is enabled but no chat model was supplied"
            )

        fallback = OpenAIJSONLLM(
            openai_chat_model,
            timeout_seconds=settings.gpt_timeout_seconds,
            metrics_sink=metrics_sink,
        )

    return FallbackLLM(primary, fallback)
