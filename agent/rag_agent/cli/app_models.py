"""The app's own Qwen and GPT clients for commands run outside the app: the same variables and defaults as ``app/main.py``."""
from __future__ import annotations

import os
from typing import Any

from rag_agent.medical_information.models import MAX_TOKENS, medical_models


def models_from_env(*, qwen: bool = True, gpt: bool = True) -> Any:
    from medmind.llm_factory import build_chat_model
    from medmind.models import defaults
    from medmind.understanding.qwen_tool_planner import QwenToolPlanner

    primary = fallback = None
    if qwen and os.getenv("GROQ_API_KEY"):
        primary = QwenToolPlanner(api_key=os.environ["GROQ_API_KEY"], model=os.getenv("QWEN_PLANNER_MODEL", defaults.QWEN_PLANNER_MODEL),
                                  timeout=float(os.getenv("QWEN_PLANNER_TIMEOUT", "3")), max_tokens=MAX_TOKENS,
                                  service_tier=os.getenv("QWEN_SERVICE_TIER", "on_demand").strip().lower(), keepalive_seconds=0)
    if gpt and os.getenv("OPENAI_API_KEY"):
        fallback = build_chat_model(os.getenv("PLANNER_FALLBACK_MODEL", defaults.PLANNER_FALLBACK_MODEL),
                                    timeout=float(os.getenv("GPT_PLANNER_TIMEOUT", "4")), max_retries=0)
    return medical_models(primary, fallback)
