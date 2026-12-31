"""Builds the real provider clients. The only module that imports a provider SDK.

Retries are turned off in both clients: a hidden retry would hide a failure and
double the latency the check is trying to measure. Fallback is the pipeline's
job, not the SDK's.
"""

from __future__ import annotations

from typing import Any

from medscribe_live.settings import LiveSettings

_INSTALL_HINT = "Install it in this environment with: pip install {package}"


def build_groq_client(settings: LiveSettings) -> Any:
    try:
        from groq import AsyncGroq
    except ImportError:
        raise RuntimeError("The 'groq' package is missing. " + _INSTALL_HINT.format(package="groq")) from None

    return AsyncGroq(
        api_key=settings.groq_api_key,
        max_retries=0,
        timeout=settings.llm.qwen_timeout_seconds + 5.0,
    )


def build_openai_chat_model(settings: LiveSettings) -> Any:
    if not settings.llm.fallback_enabled or settings.llm.gpt_model is None or settings.openai_api_key is None:
        return None

    try:
        from langchain_openai import ChatOpenAI
    except ImportError:
        raise RuntimeError(
            "The 'langchain-openai' package is missing. " + _INSTALL_HINT.format(package="langchain-openai")
        ) from None

    return ChatOpenAI(
        model=settings.llm.gpt_model,
        api_key=settings.openai_api_key,
        temperature=0,
        max_retries=0,
        max_tokens=settings.llm.gpt_max_tokens,
        timeout=settings.llm.gpt_timeout_seconds + 5.0,
    )