"""Validation output: flags that tell the doctor what to double-check."""
from __future__ import annotations

from typing import List, Optional

from pydantic import Field, computed_field

from .base import DomainModel
from .enums import FlagSeverity, FlagType
from .types import new_id


class ValidationFlag(DomainModel):
    """One issue found by the validator.

    ``message`` is shown to the reviewing doctor and may reference clinical
    text, so treat it as PHI: it is excluded from ``repr`` and must not be
    written to ordinary logs (log ``flag_id`` / ``type`` instead).
    """

    flag_id: str = Field(default_factory=lambda: new_id("flg"), min_length=1, max_length=64)
    type: FlagType
    severity: FlagSeverity
    message: str = Field(min_length=1, max_length=500, repr=False)
    item_id: Optional[str] = Field(default=None, max_length=64)
    segment_ids: List[int] = Field(default_factory=list, max_length=20)


class ValidationReport(DomainModel):
    """Result of running the validator over one note version."""

    flags: List[ValidationFlag] = Field(default_factory=list)
    checks_run: List[str] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def blocking_flag_ids(self) -> List[str]:
        return [f.flag_id for f in self.flags if f.severity is FlagSeverity.BLOCKING]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def passed(self) -> bool:
        """True when nothing blocks approval. Warnings still need a human look."""
        return not self.blocking_flag_ids
