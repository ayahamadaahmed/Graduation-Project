"""Clinical Notes settings read from environment variables.

Only names and numbers are read here. API keys are NOT handled by this module:
the injected Groq / OpenAI clients own their credentials.

Clinical Notes is a separate system from the patient-facing booking assistant.
It reads ONLY ``CLINICAL_NOTES_*`` variables, so a change to the other system's
environment can never change which model sees clinical text, how long it may
run, or whether cloud processing is allowed.
"""

from __future__ import annotations

import math
import os

from dataclasses import dataclass
from typing import Mapping

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})

# Initial values. Tune them from measured latency, not from guesses.
DEFAULT_QWEN_TIMEOUT_SECONDS = 25.0
DEFAULT_GPT_TIMEOUT_SECONDS = 40.0
DEFAULT_MAX_TOKENS = 3000
EXTRACTOR_TIMEOUT_MARGIN_SECONDS = 5.0


def _text(env: Mapping[str, str], *names: str) -> str | None:
    for name in names:
        value = env.get(name)

        if value is not None and value.strip():
            return value.strip()

    return None


def _boolean(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _text(env, name)

    if raw is None:
        return default

    value = raw.lower()

    if value in _TRUE:
        return True

    if value in _FALSE:
        return False

    raise ValueError(f"{name} must be true or false")


def _positive_float(
    env: Mapping[str, str], name: str, default: float
) -> float:
    raw = _text(env, name)

    if raw is None:
        return default

    try:
        value = float(raw)

    except ValueError:
        raise ValueError(f"{name} must be a positive number") from None

    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number")

    return value


def _positive_int(
    env: Mapping[str, str], name: str, default: int
) -> int:
    raw = _text(env, name)

    if raw is None:
        return default

    try:
        value = int(raw)

    except ValueError:
        raise ValueError(f"{name} must be a positive integer") from None

    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")

    return value


@dataclass(frozen=True)
class LLMSettings:
    # Fail closed: cloud LLMs receive patient text, so this is off unless
    # explicitly enabled (synthetic data, or after privacy approval).
    allow_cloud_llm: bool

    qwen_model: str
    qwen_timeout_seconds: float
    qwen_max_tokens: int

    fallback_enabled: bool
    # Name for the Clinical Notes ChatOpenAI that the composition root builds.
    gpt_model: str | None
    gpt_timeout_seconds: float
    gpt_max_tokens: int

    @property
    def recommended_extractor_timeout_seconds(self) -> float:
        """``ClinicalExtractor(timeout_seconds=...)`` must cover the whole
        provider chain, otherwise the extractor cuts the call off first
        (its default is 15 s)."""

        total = self.qwen_timeout_seconds

        if self.fallback_enabled:
            total += self.gpt_timeout_seconds

        return total + EXTRACTOR_TIMEOUT_MARGIN_SECONDS

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None
    ) -> "LLMSettings":

        env = os.environ if env is None else env

        qwen_model = _text(env, "CLINICAL_NOTES_QWEN_MODEL")

        if qwen_model is None:
            raise ValueError("Set CLINICAL_NOTES_QWEN_MODEL")

        fallback_enabled = _boolean(
            env, "CLINICAL_NOTES_LLM_FALLBACK_ENABLED", True
        )

        gpt_model = _text(env, "CLINICAL_NOTES_GPT_MODEL")

        if fallback_enabled and gpt_model is None:
            raise ValueError(
                "Fallback is enabled: set CLINICAL_NOTES_GPT_MODEL, "
                "or disable it with "
                "CLINICAL_NOTES_LLM_FALLBACK_ENABLED=false"
            )

        return cls(
            allow_cloud_llm=_boolean(
                env, "CLINICAL_NOTES_ALLOW_CLOUD_LLM", False
            ),
            qwen_model=qwen_model,
            qwen_timeout_seconds=_positive_float(
                env,
                "CLINICAL_NOTES_QWEN_TIMEOUT_SECONDS",
                DEFAULT_QWEN_TIMEOUT_SECONDS,
            ),
            qwen_max_tokens=_positive_int(
                env, "CLINICAL_NOTES_QWEN_MAX_TOKENS", DEFAULT_MAX_TOKENS
            ),
            fallback_enabled=fallback_enabled,
            gpt_model=gpt_model if fallback_enabled else None,
            gpt_timeout_seconds=_positive_float(
                env,
                "CLINICAL_NOTES_GPT_TIMEOUT_SECONDS",
                DEFAULT_GPT_TIMEOUT_SECONDS,
            ),
            gpt_max_tokens=_positive_int(
                env, "CLINICAL_NOTES_GPT_MAX_TOKENS", DEFAULT_MAX_TOKENS
            ),
        )