"""The model that writes SOAP drafts: the SAME production chain the Clinical Notes folder composes (Qwen via Groq first, GPT as the fallback when
enabled), built from the process environment. It is a PRIVACY GATE: cloud models receive patient text, so ``CLINICAL_NOTES_ALLOW_CLOUD_LLM`` must be
true (synthetic data, or after privacy approval) or this refuses before any client exists. Keys are read from the environment only."""
from __future__ import annotations

import os
from typing import Any, Mapping, Optional, Tuple


def build_notes_llm(env: Optional[Mapping[str, str]] = None) -> Tuple[Any, float]:
    """(LLMPort, the extractor timeout the chain needs). Raises RuntimeError/ValueError with a fixed message when the deployment has not enabled it."""
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path

    ensure_clinical_notes_on_path()
    from medscribe.adapters.llm_factory import build_clinical_llm
    from medscribe_live.clients import build_groq_client, build_openai_chat_model
    from medscribe_live.settings import LiveSettings

    settings = LiveSettings.from_env(os.environ if env is None else env)      # refuses unless cloud models are allowed and the keys exist
    llm = build_clinical_llm(settings.llm, groq_client=build_groq_client(settings), openai_chat_model=build_openai_chat_model(settings))
    return llm, settings.llm.recommended_extractor_timeout_seconds
