"""Base class for every Clinical Notes schema."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator


class DomainModel(BaseModel):
    """Common configuration.

    * ``extra="forbid"``: unknown fields are errors, never silently dropped
      (important for LLM output and for API contracts).
    * ``frozen=True``: instances are immutable. State transitions create new,
      fully validated instances, so invariants (e.g. "approved requires an
      approval record") cannot be bypassed by attribute assignment.
    * ``hide_input_in_errors=True``: a ``ValidationError`` never echoes the
      offending input value, which may be transcript text (PHI).
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _drop_computed_fields(cls, data: Any) -> Any:
        """Computed fields (e.g. ``not_documented``) appear in ``model_dump()``
        output but are always re-derived, never trusted from input."""
        if isinstance(data, dict) and cls.model_computed_fields:
            return {k: v for k, v in data.items() if k not in cls.model_computed_fields}
        return data
