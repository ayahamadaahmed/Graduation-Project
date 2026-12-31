"""Which examination an image is: the Diagnostic Agent's own recognition, and the patient's words only when it is not sure.

  certain        the image goes to its model, whatever the patient called it
  unsure         the patient's words decide when they name one of the types the recognition thought possible; else the patient is asked
  not supported  no model reads it. The patient's words cannot change that.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ai_diagnostics.exams import EXAM_TYPES


@dataclass(frozen=True)
class Recognition:
    status: str                                  # recognized | uncertain | unsupported
    exam_type: str | None = None
    candidates: tuple[str, ...] = ()             # the types it could be, most likely first (uncertain)
    technical: dict | None = None                # scores and timing: never shown to a patient


@dataclass(frozen=True)
class Route:
    action: str                                  # analyse | ask | refuse
    exam_type: str | None = None
    by: str = "image"                            # image | patient
    candidates: tuple[str, ...] = ()


def route(found: Recognition, named: Sequence[str] = ()) -> Route:
    if found.status == "recognized" and found.exam_type in EXAM_TYPES:
        return Route("analyse", found.exam_type)
    if found.status == "uncertain":
        candidates = tuple(c for c in found.candidates if c in EXAM_TYPES)
        chosen = [n for n in dict.fromkeys(named) if n in candidates]
        if len(chosen) == 1:
            return Route("analyse", chosen[0], by="patient")
        if candidates:
            return Route("ask", candidates=candidates)
    return Route("refuse")
