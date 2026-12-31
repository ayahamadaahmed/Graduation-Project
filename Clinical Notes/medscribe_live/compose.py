"""Chooses which models answer: Qwen, GPT, or the production chain."""

from __future__ import annotations

from typing import Any

from medscribe.adapters.cloud_llm import FallbackLLM, GroqJSONLLM, MetricsSink, OpenAIJSONLLM
from medscribe.adapters.llm_factory import build_clinical_llm
from medscribe.ports.llm import LLMPort
from medscribe_live.diagnostics import DiagnosticChatModel, DiagnosticGroq, FailureLog
from medscribe_live.settings import LiveSettings

PROVIDER_MODES = ("chain", "qwen", "gpt")


def build_adapters(
    settings: LiveSettings,
    *,
    groq_client: Any,
    chat_model: Any | None,
    failures: FailureLog,
    metrics_sink: MetricsSink | None,
) -> dict[str, LLMPort]:
    """The single-provider adapters, keyed ``qwen`` and (when configured) ``gpt``."""

    adapters: dict[str, LLMPort] = {
        "qwen": GroqJSONLLM(
            DiagnosticGroq(groq_client, failures),
            model=settings.llm.qwen_model,
            timeout_seconds=settings.llm.qwen_timeout_seconds,
            max_tokens=settings.llm.qwen_max_tokens,
            metrics_sink=metrics_sink,
        )
    }

    if chat_model is not None:
        adapters["gpt"] = OpenAIJSONLLM(
            DiagnosticChatModel(chat_model, failures),
            timeout_seconds=settings.llm.gpt_timeout_seconds,
            metrics_sink=metrics_sink,
        )

    return adapters


def extractor_timeout_seconds(settings: LiveSettings, mode: str) -> float:
    """Long enough for every provider the mode may call, plus the usual margin."""

    from medscribe.config import EXTRACTOR_TIMEOUT_MARGIN_SECONDS

    if mode == "chain":
        return settings.llm.recommended_extractor_timeout_seconds

    own = settings.llm.qwen_timeout_seconds if mode == "qwen" else settings.llm.gpt_timeout_seconds

    return own + EXTRACTOR_TIMEOUT_MARGIN_SECONDS


def build_llm(
    settings: LiveSettings,
    *,
    mode: str,
    groq_client: Any,
    chat_model: Any | None,
    failures: FailureLog,
    metrics_sink: MetricsSink | None,
) -> LLMPort:
    """``chain`` is what production would run (Qwen, then GPT when Qwen fails);
    ``qwen`` and ``gpt`` call one model only, to compare them on the same text."""

    if mode not in PROVIDER_MODES:
        raise ValueError(f"mode must be one of {', '.join(PROVIDER_MODES)}")

    if not settings.llm.allow_cloud_llm:
        raise RuntimeError("Cloud models are off")

    if mode == "chain":
        # Exactly the composition production uses.
        return build_clinical_llm(
            settings.llm,
            groq_client=DiagnosticGroq(groq_client, failures),
            openai_chat_model=DiagnosticChatModel(chat_model, failures) if chat_model is not None else None,
            metrics_sink=metrics_sink,
        )

    adapters = build_adapters(
        settings, groq_client=groq_client, chat_model=chat_model, failures=failures, metrics_sink=metrics_sink
    )

    if mode not in adapters:
        raise RuntimeError("GPT is not configured (fallback is disabled or the key is missing)")

    return FallbackLLM(adapters[mode], None)