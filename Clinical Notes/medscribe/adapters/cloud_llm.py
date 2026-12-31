"""Cloud LLM adapters that implement ``LLMPort``.

Reuse, do not re-create
-----------------------
These adapters receive provider clients that MedMind already builds
(``AsyncGroq`` for Qwen, a LangChain ``ChatOpenAI`` for GPT). They never read
API keys and never construct a client, so connection pooling, proxies and
credentials stay in MedMind's existing composition root.

Clinical Notes needs a much larger budget than the booking planner
(planner: 3 s / 160 tokens), so each adapter carries its own timeout and
output-token limit.

PHI rules
---------
Prompts and model output are clinical text. Nothing here logs or raises them:
errors carry only the provider name and the exception *type*, and metrics hold
only counts and timings.
"""

from __future__ import annotations

import asyncio
import logging
import time

from dataclasses import dataclass
from typing import Any, Callable

from medscribe.ports.llm import LLMCallRecord, LLMPort, report_llm_call

logger = logging.getLogger("medscribe.llm")


class LLMProviderError(Exception):
    """A provider call failed. The message never contains clinical text."""


class LLMOutputTruncated(LLMProviderError):
    """The model hit its output-token limit, so its JSON cannot be trusted."""


@dataclass(frozen=True)
class LLMCallMetrics:
    """Measured values for one provider call. No prompt or output text."""

    provider: str
    model: str
    elapsed_ms: float
    succeeded: bool
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None
    reported_model: str | None = None   # the model the provider's response named (``model`` above is the one requested)


MetricsSink = Callable[[LLMCallMetrics], None]


def _emit(sink: MetricsSink | None, metrics: LLMCallMetrics) -> None:
    logger.info(
        "llm_call provider=%s model=%s succeeded=%s "
        "elapsed_ms=%.2f prompt_tokens=%s completion_tokens=%s "
        "finish_reason=%s",
        metrics.provider,
        metrics.model,
        metrics.succeeded,
        metrics.elapsed_ms,
        metrics.prompt_tokens,
        metrics.completion_tokens,
        metrics.finish_reason,
    )

    if sink is None:
        return

    try:
        sink(metrics)

    except Exception:
        # Instrumentation must never break a clinical request.
        logger.debug("llm_metrics_sink_failed", exc_info=True)


def _validated_content(
    *,
    provider: str,
    content: Any,
    finish_reason: str | None,
) -> str:
    if finish_reason == "length":
        raise LLMOutputTruncated(
            f"{provider} output was truncated at the token limit"
        )

    if not isinstance(content, str) or not content.strip():
        raise LLMProviderError(
            f"{provider} returned an empty or non-text response"
        )

    return content


def _model_of(value: Any) -> str | None:
    """The model name a provider's response reported, or None when it gave none (never a guess)."""

    if isinstance(value, str) and value.strip():
        return value.strip()[:100]

    return None


def _check_budget(timeout_seconds: float) -> None:
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than zero")


class GroqJSONLLM:
    """Qwen on Groq, in JSON-object mode, through an injected ``AsyncGroq``."""

    provider = "groq"

    def __init__(
        self,
        client: Any,
        *,
        model: str,
        timeout_seconds: float,
        max_tokens: int,
        service_tier: str = "on_demand",
        reasoning_effort: str = "none",
        metrics_sink: MetricsSink | None = None,
    ) -> None:

        if not model or not model.strip():
            raise ValueError("model is required")

        _check_budget(timeout_seconds)

        if max_tokens <= 0:
            raise ValueError("max_tokens must be greater than zero")

        if service_tier not in {"on_demand", "flex"}:
            raise ValueError("service_tier must be 'on_demand' or 'flex'")

        self._client = client
        self._model = model
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._service_tier = service_tier
        self._reasoning_effort = reasoning_effort
        self._sink = metrics_sink

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        started = time.perf_counter()
        succeeded = False
        finish_reason: str | None = None
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        reported_model: str | None = None

        try:
            try:
                response = await asyncio.wait_for(
                    self._client.chat.completions.create(
                        model=self._model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        response_format={"type": "json_object"},
                        temperature=0,
                        max_completion_tokens=self._max_tokens,
                        reasoning_effort=self._reasoning_effort,
                        service_tier=self._service_tier,
                    ),
                    timeout=self._timeout,
                )

            except asyncio.TimeoutError:
                raise

            except Exception as exc:
                raise LLMProviderError(
                    f"Groq request failed ({type(exc).__name__})"
                ) from None

            try:
                choice = response.choices[0]
                content = choice.message.content

            except (AttributeError, IndexError, TypeError):
                raise LLMProviderError(
                    "Groq returned a malformed response"
                ) from None

            finish_reason = getattr(choice, "finish_reason", None)
            reported_model = _model_of(getattr(response, "model", None))
            usage = getattr(response, "usage", None)
            prompt_tokens = getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "completion_tokens", None)

            text = _validated_content(
                provider="Groq",
                content=content,
                finish_reason=finish_reason,
            )

            succeeded = True
            return text

        finally:
            _emit(
                self._sink,
                LLMCallMetrics(
                    provider=self.provider,
                    model=self._model,
                    elapsed_ms=round(
                        (time.perf_counter() - started) * 1000, 2
                    ),
                    succeeded=succeeded,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    finish_reason=finish_reason,
                    reported_model=reported_model,
                ),
            )
            report_llm_call(LLMCallRecord(self.provider, self._model, reported_model, succeeded))


class OpenAIJSONLLM:
    """GPT in JSON-object mode, through an injected LangChain chat model.

    Pass a ``ChatOpenAI`` built for Clinical Notes (its own model name, output
    budget, ``temperature=0`` and ``max_retries=0``), not the booking
    planner's instance.
    """

    provider = "openai"

    def __init__(
        self,
        chat_model: Any,
        *,
        timeout_seconds: float,
        metrics_sink: MetricsSink | None = None,
    ) -> None:

        _check_budget(timeout_seconds)

        self._model = str(getattr(chat_model, "model_name", "unknown"))
        self._bound = chat_model.bind(
            response_format={"type": "json_object"}
        )
        self._timeout = timeout_seconds
        self._sink = metrics_sink

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        started = time.perf_counter()
        succeeded = False
        finish_reason: str | None = None
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        reported_model: str | None = None

        try:
            try:
                response = await asyncio.wait_for(
                    self._bound.ainvoke(
                        [
                            ("system", system_prompt),
                            ("user", user_prompt),
                        ]
                    ),
                    timeout=self._timeout,
                )

            except asyncio.TimeoutError:
                raise

            except Exception as exc:
                raise LLMProviderError(
                    f"OpenAI request failed ({type(exc).__name__})"
                ) from None

            metadata = getattr(response, "response_metadata", None)

            if isinstance(metadata, dict):
                finish_reason = metadata.get("finish_reason")
                reported_model = _model_of(metadata.get("model_name") or metadata.get("model"))

            usage = getattr(response, "usage_metadata", None)

            if isinstance(usage, dict):
                prompt_tokens = usage.get("input_tokens")
                completion_tokens = usage.get("output_tokens")

            text = _validated_content(
                provider="OpenAI",
                content=getattr(response, "content", None),
                finish_reason=finish_reason,
            )

            succeeded = True
            return text

        finally:
            _emit(
                self._sink,
                LLMCallMetrics(
                    provider=self.provider,
                    model=self._model,
                    elapsed_ms=round(
                        (time.perf_counter() - started) * 1000, 2
                    ),
                    succeeded=succeeded,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    finish_reason=finish_reason,
                    reported_model=reported_model,
                ),
            )
            report_llm_call(LLMCallRecord(self.provider, self._model, reported_model, succeeded))


class FallbackLLM:
    """Try the primary provider; on a provider failure, try the fallback once.

    * Sequential, never parallel (no hedging): a hedge would send the same
      patient text to two vendors at once.
    * Falls back only on provider errors, timeouts and truncation. Invalid or
      ungrounded JSON is handled by ``ClinicalExtractor``'s own bounded retry.
    * Cancellation is never swallowed.
    """

    def __init__(
        self,
        primary: LLMPort,
        fallback: LLMPort | None = None,
    ) -> None:

        self._primary = primary
        self._fallback = fallback

    @property
    def has_fallback(self) -> bool:
        return self._fallback is not None

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        try:
            return await self._primary.generate_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )

        except Exception as exc:
            # CancelledError is a BaseException and is deliberately not caught.
            if self._fallback is None:
                raise

            logger.warning(
                "llm_primary_failed error_type=%s fallback_used=True",
                type(exc).__name__,
            )

        return await self._fallback.generate_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )