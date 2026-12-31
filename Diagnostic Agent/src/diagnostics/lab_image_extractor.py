from __future__ import annotations

import json
import mimetypes
import re
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
import base64
import time

from openai import OpenAI

from src.diagnostics.lab_numbers import MISSING, parse_lab_number



@dataclass(frozen=True)
class ExtractedLabValue:
    raw_name: str
    value: float | None
    unit: str | None

    reference_min: float | None = None
    reference_max: float | None = None
    reference_text: str | None = None


@dataclass
class ExtractedLabReport:
    document_type: str | None = None
    results: list[ExtractedLabValue] = field(default_factory=list)
    unreadable_fields: list[str] = field(default_factory=list)


class VisionProvider(Protocol):
    def extract(
        self,
        image_bytes: bytes,
        mime_type: str,
    ) -> str:
        ...


# Validated document types (Folder 19 P0). "mixed_lab_report" is kept for
# compatibility with reports already stored by the Backend.
DOCUMENT_TYPES = (
    "cbc",
    "glycemic",
    "renal",
    "liver",
    "lipid",
    "mixed_lab_report",
    "other",
)

_DOCUMENT_TYPE_ALIASES = {
    "complete_blood_count": "cbc",
    "full_blood_count": "cbc",
    "fbc": "cbc",
    "hemogram": "cbc",
    "haemogram": "cbc",
    "glucose": "glycemic",
    "blood_sugar": "glycemic",
    "hba1c": "glycemic",
    "glycated_hemoglobin": "glycemic",
    "glycated_haemoglobin": "glycemic",
    "kft": "renal",
    "rft": "renal",
    "kidney_function": "renal",
    "kidney_function_test": "renal",
    "renal_function": "renal",
    "renal_function_test": "renal",
    "renal_panel": "renal",
    "lft": "liver",
    "liver_function": "liver",
    "liver_function_test": "liver",
    "liver_panel": "liver",
    "hepatic_panel": "liver",
    "lipid_profile": "lipid",
    "lipid_panel": "lipid",
    "lipids": "lipid",
    "mixed": "mixed_lab_report",
    "mixed_lab": "mixed_lab_report",
    "mixed_panel": "mixed_lab_report",
    "multi_panel": "mixed_lab_report",
}


def normalize_document_type(
    value: object,
) -> str | None:
    """
    One of DOCUMENT_TYPES, or None when no usable label was given.
    A label that is not recognised becomes "other" (never a free string
    longer than the Backend column).
    """
    if not isinstance(value, str):
        return None
    key = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    if not key:
        return None
    if key in DOCUMENT_TYPES:
        return key
    return _DOCUMENT_TYPE_ALIASES.get(key, "other")


LAB_EXTRACTION_PROMPT = """
You are a medical laboratory DOCUMENT EXTRACTION system.

Your task is extraction only.

Do NOT:
- diagnose diseases
- interpret whether a value is clinically dangerous
- invent missing values
- change the values shown on the report

Read the uploaded laboratory report and return JSON only.

Required JSON format:

{
  "document_type": "cbc",
  "results": [
    {
      "raw_name": "HGB",
      "value": 9.6,
      "unit": "g/dL",
      "reference_min": 12.0,
      "reference_max": 16.0,
      "reference_text": "12 - 16"
    }
  ],
  "unreadable_fields": []
}

Rules:
1. Preserve the test name exactly as shown in raw_name.
2. value, reference_min and reference_max must be plain JSON numbers
   (for example 250000 or 4.5): no quotes, no units, no thousands separator,
   and a dot as the decimal separator.
3. If a printed number is unclear, or you cannot tell whether a comma is a
   thousands separator or a decimal separator, use null for that number and
   describe the problem in unreadable_fields.
4. If the result is not a number (for example "Positive" or "<5"), use null for
   value and add a short description to unreadable_fields.
5. Do not guess units.
6. If the reference range is shown, extract it, and copy the printed range
   text exactly into reference_text.
7. If only textual reference information exists, preserve it in reference_text.
8. If something cannot be read, add a short description to unreadable_fields.
9. document_type must be one of: cbc, glycemic, renal, liver, lipid,
   mixed_lab_report (more than one panel), other.
10. Return valid JSON only.
"""

# ----------------------------------------------------------------------------
# Folder 19 P1: provider deadline, structured output, privacy, typed errors
# ----------------------------------------------------------------------------

DEFAULT_VISION_DEADLINE_SECONDS = 12.0
DEFAULT_VISION_MAX_RETRIES = 0
STRUCTURED_OUTPUT_MODES = ("auto", "on", "off")


class LabExtractionError(ValueError):
    """The provider answered, but not with a valid extraction (malformed or wrong shape)."""


class VisionProviderError(RuntimeError):
    """The vision provider could not produce an answer."""


class VisionProviderTimeout(VisionProviderError):
    """The provider did not answer within the vision deadline."""


class VisionProviderUnavailable(VisionProviderError):
    """Connection failure, rate limit or a provider-side (5xx) error."""


class VisionProviderRejected(VisionProviderError):
    """The provider refused the request (4xx other than rate limiting)."""


def vision_deadline_seconds() -> float:
    """Whole budget for one extraction: request, retries and overhead (env DIAGNOSTIC_VISION_DEADLINE_SECONDS)."""
    try:
        value = float(os.getenv("DIAGNOSTIC_VISION_DEADLINE_SECONDS", DEFAULT_VISION_DEADLINE_SECONDS))
    except ValueError:
        return DEFAULT_VISION_DEADLINE_SECONDS
    return value if value > 0 else DEFAULT_VISION_DEADLINE_SECONDS


def vision_max_retries() -> int:
    try:
        value = int(os.getenv("DIAGNOSTIC_VISION_MAX_RETRIES", DEFAULT_VISION_MAX_RETRIES))
    except ValueError:
        return DEFAULT_VISION_MAX_RETRIES
    return max(0, value)


def structured_output_mode() -> str:
    mode = os.getenv("DIAGNOSTIC_VISION_STRUCTURED_OUTPUT", "auto").strip().lower()
    return mode if mode in STRUCTURED_OUTPUT_MODES else "auto"


# Strict JSON schema for the provider's answer. Every field is required and
# nullable where the report may not show it; no other field is allowed.
LAB_EXTRACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "document_type": {
            "anyOf": [
                {"type": "string", "enum": list(DOCUMENT_TYPES)},
                {"type": "null"},
            ],
        },
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "raw_name": {"type": "string"},
                    "value": {"type": ["number", "null"]},
                    "unit": {"type": ["string", "null"]},
                    "reference_min": {"type": ["number", "null"]},
                    "reference_max": {"type": ["number", "null"]},
                    "reference_text": {"type": ["string", "null"]},
                },
                "required": [
                    "raw_name",
                    "value",
                    "unit",
                    "reference_min",
                    "reference_max",
                    "reference_text",
                ],
            },
        },
        "unreadable_fields": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["document_type", "results", "unreadable_fields"],
}

_STRUCTURED_UNSUPPORTED_HINTS = (
    "json_schema",
    "response_format",
    "text.format",
    "structured output",
    "not supported",
    "unsupported",
)


class OpenAILabVisionProvider:
    """
    OpenAI Responses API vision extraction.

    - One deadline for the whole call (DIAGNOSTIC_VISION_DEADLINE_SECONDS,
      default 12 s); retries disabled by default (DIAGNOSTIC_VISION_MAX_RETRIES).
    - store=False: the report image and answer are not kept by the provider
      for later retrieval.
    - Strict structured output (JSON schema) when the configured model
      supports it (DIAGNOSTIC_VISION_STRUCTURED_OUTPUT=auto|on|off). In
      "auto", a model that rejects the schema is used without it, and the
      answer is still validated locally by parse_lab_extraction.
    - Provider failures are raised as VisionProvider* errors (no data in them).
    """

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
    ):
        self.api_key = (
            api_key
            or os.getenv("OPENAI_API_KEY")
        )

        self.model_name = (
            model_name
            or os.getenv("OPENAI_VISION_MODEL")
            or os.getenv("OPENAI_MODEL")
        )

        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not configured."
            )

        if not self.model_name:
            raise RuntimeError(
                "OPENAI_VISION_MODEL or OPENAI_MODEL "
                "is not configured."
            )

        self.deadline_seconds = vision_deadline_seconds()
        self.max_retries = vision_max_retries()
        self.structured_mode = structured_output_mode()
        # None = not tried yet; True/False = what the model accepted.
        self.structured_supported: bool | None = (
            False if self.structured_mode == "off" else None
        )

        self.client = OpenAI(
            api_key=self.api_key,
            timeout=self.deadline_seconds,
            max_retries=self.max_retries,
        )

    def _request(
        self,
        data_url: str,
        structured: bool,
        timeout: float,
    ):
        arguments = {
            "model": self.model_name,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": LAB_EXTRACTION_PROMPT,
                        },
                        {
                            "type": "input_image",
                            "image_url": data_url,
                        },
                    ],
                }
            ],
            "store": False,
            "timeout": timeout,
        }
        if structured:
            arguments["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "lab_extraction",
                    "schema": LAB_EXTRACTION_SCHEMA,
                    "strict": True,
                }
            }
        return self.client.responses.create(**arguments)

    @staticmethod
    def _translate(exc: Exception) -> Exception:
        import openai

        if isinstance(exc, openai.APITimeoutError):
            return VisionProviderTimeout("The vision provider did not answer in time.")
        if isinstance(exc, (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)):
            return VisionProviderUnavailable(f"The vision provider is unavailable ({type(exc).__name__}).")
        if isinstance(exc, openai.APIStatusError):
            if exc.status_code >= 500:
                return VisionProviderUnavailable(f"The vision provider is unavailable (HTTP {exc.status_code}).")
            return VisionProviderRejected(f"The vision provider rejected the request (HTTP {exc.status_code}).")
        return exc

    @staticmethod
    def _schema_unsupported(exc: Exception) -> bool:
        import openai

        if not isinstance(exc, openai.BadRequestError):
            return False
        text = str(exc).lower()
        return any(hint in text for hint in _STRUCTURED_UNSUPPORTED_HINTS)

    def extract(
        self,
        image_bytes: bytes,
        mime_type: str,
    ) -> str:
        started = time.monotonic()

        encoded = base64.b64encode(
            image_bytes
        ).decode("utf-8")

        data_url = (
            f"data:{mime_type};base64,{encoded}"
        )

        structured = self.structured_supported is not False

        try:
            try:
                response = self._request(data_url, structured, self.deadline_seconds)
                if structured:
                    self.structured_supported = True
            except Exception as exc:  # noqa: BLE001 - classified below
                if not (structured and self.structured_mode == "auto" and self._schema_unsupported(exc)):
                    raise
                # The model does not accept the JSON schema: remember it and
                # ask again without it, inside the same deadline.
                self.structured_supported = False
                remaining = self.deadline_seconds - (time.monotonic() - started)
                if remaining <= 0.5:
                    raise VisionProviderTimeout("The vision provider did not answer in time.") from exc
                response = self._request(data_url, False, remaining)
        except VisionProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            translated = self._translate(exc)
            if translated is exc:
                raise
            raise translated from exc

        text = response.output_text

        if not text:
            raise LabExtractionError(
                "OpenAI vision returned "
                "an empty response."
            )

        return text.strip()


def _number(
    raw_name: str,
    field_name: str,
    raw_value: object,
    notes: list[str],
) -> float | None:
    """
    A plain finite number, else None plus a note in unreadable_fields.
    Folder 19 P0: never guesses (no NaN/inf, booleans, ambiguous commas).
    The note names the test and the reason, not the printed text.
    """
    parsed = parse_lab_number(raw_value)
    if parsed.ok:
        return parsed.value
    if parsed.reason != MISSING:
        notes.append(
            f"{raw_name}: {field_name} not interpreted "
            f"({parsed.reason})"
        )
    return None


def _text(
    raw_value: object,
) -> str | None:
    if raw_value is None or isinstance(raw_value, (bool, dict, list)):
        return None
    text = str(raw_value).strip()
    return text or None


def parse_lab_extraction(
    raw_response: str,
) -> ExtractedLabReport:
    cleaned = raw_response.strip()

    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()

    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LabExtractionError(
            "Vision response is not valid JSON."
        ) from exc

    if not isinstance(payload, dict):
        raise LabExtractionError(
            "Vision response must be a JSON object."
        )

    raw_results = payload.get("results")

    if not isinstance(raw_results, list):
        raise LabExtractionError(
            "'results' must be a list."
        )

    if any(not isinstance(item, dict) for item in raw_results):
        raise LabExtractionError(
            "Every entry of 'results' must be a JSON object."
        )

    unreadable = payload.get(
        "unreadable_fields",
        [],
    )
    if not isinstance(unreadable, list):
        unreadable = []
    notes: list[str] = [
        str(item)
        for item in unreadable
    ]

    results: list[ExtractedLabValue] = []

    for position, item in enumerate(raw_results):
        raw_name = item.get("raw_name")
        raw_name = (
            raw_name.strip()
            if isinstance(raw_name, str)
            else str(raw_name).strip()
            if isinstance(raw_name, (int, float)) and not isinstance(raw_name, bool)
            else ""
        )

        if not raw_name:
            # Folder 19 P1: never dropped silently.
            notes.append(
                f"result {position + 1}: no test name, not used"
            )
            continue

        for field_name in ("unit", "reference_text"):
            if isinstance(item.get(field_name), (dict, list, bool)):
                notes.append(
                    f"{raw_name}: {field_name} not interpreted (not text)"
                )

        results.append(
            ExtractedLabValue(
                raw_name=raw_name,
                value=_number(
                    raw_name,
                    "value",
                    item.get("value"),
                    notes,
                ),
                unit=_text(
                    item.get("unit")
                ),
                reference_min=_number(
                    raw_name,
                    "reference_min",
                    item.get("reference_min"),
                    notes,
                ),
                reference_max=_number(
                    raw_name,
                    "reference_max",
                    item.get("reference_max"),
                    notes,
                ),
                reference_text=_text(
                    item.get("reference_text")
                ),
            )
        )

    return ExtractedLabReport(
        document_type=normalize_document_type(
            payload.get("document_type")
        ),
        results=results,
        unreadable_fields=list(
            dict.fromkeys(notes)
        ),
    )


class LabImageExtractor:
    def __init__(
        self,
        provider: VisionProvider,
    ):
        self.provider = provider

    def extract(
        self,
        image_path: str | Path,
    ) -> ExtractedLabReport:

        path = Path(image_path)

        if not path.exists():
            raise FileNotFoundError(
                f"Image not found: {path}"
            )

        image_bytes = path.read_bytes()

        if not image_bytes:
            raise ValueError(
                "Image file is empty."
            )

        mime_type, _ = mimetypes.guess_type(
            path.name
        )

        mime_type = (
            mime_type
            or "application/octet-stream"
        )

        if not mime_type.startswith(
            "image/"
        ):
            raise ValueError(
                "This extractor currently accepts images only."
            )

        raw_response = self.provider.extract(
            image_bytes=image_bytes,
            mime_type=mime_type,
        )

        return parse_lab_extraction(
            raw_response
        )