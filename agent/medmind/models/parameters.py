"""The request parameters a model family accepts. Nothing is loaded here: a request that is already being timed may use it (loading
LangChain at that moment took 13 s on Windows and used up the fallback's whole time)."""
from __future__ import annotations

from typing import Any


def is_reasoning_model(name: str) -> bool:
    return name.strip().lower().startswith(("gpt-5", "gpt-6"))


def model_parameters(name: str, *, timeout: float) -> dict[str, Any]:
    parameters: dict[str, Any] = {"model": name, "temperature": 0, "timeout": timeout}
    if is_reasoning_model(name):
        parameters["reasoning_effort"] = "none"
    return parameters
