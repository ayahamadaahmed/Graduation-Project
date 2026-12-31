from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


def _is_finite(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


class LabFlag(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LabValue:
    name: str
    value: float
    unit: str

    reference_min: float | None = None
    reference_max: float | None = None

    # Folder 19 P2 (D16): a strict printed bound ("< 5.7", "> 90") excludes the bound itself.
    reference_min_exclusive: bool = False
    reference_max_exclusive: bool = False

    def flag(self) -> LabFlag:
        # Folder 19 P0: no flag from a value or bound that is not a finite
        # number, nor from an inverted range (min > max). Such findings
        # stay unknown instead of being compared.
        if not _is_finite(self.value):
            return LabFlag.UNKNOWN

        for bound in (self.reference_min, self.reference_max):
            if bound is not None and not _is_finite(bound):
                return LabFlag.UNKNOWN

        if (
            self.reference_min is None
            and self.reference_max is None
        ):
            return LabFlag.UNKNOWN

        if (
            self.reference_min is not None
            and self.reference_max is not None
            and self.reference_min > self.reference_max
        ):
            return LabFlag.UNKNOWN

        if self.reference_min is not None and (
            self.value < self.reference_min
            or (self.reference_min_exclusive and self.value == self.reference_min)
        ):
            return LabFlag.LOW

        if self.reference_max is not None and (
            self.value > self.reference_max
            or (self.reference_max_exclusive and self.value == self.reference_max)
        ):
            return LabFlag.HIGH

        return LabFlag.NORMAL


@dataclass(frozen=True)
class LabFinding:
    name: str
    value: float
    unit: str
    flag: LabFlag

    reference_min: float | None
    reference_max: float | None