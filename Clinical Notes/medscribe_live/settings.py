"""Settings for the live check: model names and timeouts come from ``LLMSettings``;
this adds the two credentials, which only ever live in environment variables.

Both credential names carry the ``CLINICAL_NOTES_`` prefix on purpose. The
patient-facing assistant uses the bare provider names, and Clinical Notes must
never pick those up by accident (or let a change there redirect clinical text).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

from medscribe.config import LLMSettings

GROQ_KEY_VARIABLE = "CLINICAL_NOTES_GROQ_API_KEY"
OPENAI_KEY_VARIABLE = "CLINICAL_NOTES_OPENAI_API_KEY"


def _key(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)

    if value is None or not value.strip():
        return None

    value = value.strip()

    if value[0] in "\"'" or value[-1] in "\"'":
        raise ValueError(f"{name} must not include quotation marks")

    if any(ch.isspace() for ch in value):
        raise ValueError(f"{name} must not contain spaces or line breaks")

    return value


@dataclass(frozen=True)
class LiveSettings:
    llm: LLMSettings
    groq_api_key: str = field(repr=False)
    openai_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "LiveSettings":
        env = os.environ if env is None else env
        llm = LLMSettings.from_env(env)

        if not llm.allow_cloud_llm:
            raise ValueError(
                "Cloud models are off. Set CLINICAL_NOTES_ALLOW_CLOUD_LLM=true "
                "for this session (synthetic data only)"
            )

        groq = _key(env, GROQ_KEY_VARIABLE)

        if groq is None:
            raise ValueError(f"Set {GROQ_KEY_VARIABLE}")

        openai = _key(env, OPENAI_KEY_VARIABLE)

        if llm.fallback_enabled and openai is None:
            raise ValueError(
                f"Fallback is enabled: set {OPENAI_KEY_VARIABLE}, or disable it "
                "with CLINICAL_NOTES_LLM_FALLBACK_ENABLED=false"
            )

        return cls(llm=llm, groq_api_key=groq, openai_api_key=openai)

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.groq_api_key, self.openai_api_key) if s)

    def describe(self) -> dict[str, object]:
        """What is configured, without any credential."""

        return {
            "qwen_model": self.llm.qwen_model,
            "qwen_timeout_seconds": self.llm.qwen_timeout_seconds,
            "qwen_max_tokens": self.llm.qwen_max_tokens,
            "fallback_enabled": self.llm.fallback_enabled,
            "gpt_model": self.llm.gpt_model,
            "gpt_timeout_seconds": self.llm.gpt_timeout_seconds,
            "gpt_max_tokens": self.llm.gpt_max_tokens,
            "extractor_timeout_seconds": self.llm.recommended_extractor_timeout_seconds,
            "groq_key_present": True,
            "openai_key_present": self.openai_api_key is not None,
        }