"""Builds a care-plan draft from an APPROVED note, in code and with no model.

Every item is a statement the doctor already made in the note, copied word for word (whitespace and control characters tidied, nothing cut):

* ``plan.follow_up``       -> a follow-up item
* ``plan.investigations``  -> a monitoring item
* ``plan.treatment_plan``  -> an instruction item
* ``plan.medications``     -> a medication item (only what the note documents as planned; never a dose or a drug the note does not state)

Nothing is added, merged, reworded, translated, summarised or inferred, so nothing here can invent a medication, a diagnosis, a dose or a
treatment change. A statement the note flags as uncertain is copied with ``needs_confirmation``: the doctor must confirm or reword it before
the plan can be approved. The context (diagnoses, impressions, current medications, allergies) is copied the same way, to be read with the plan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from medscribe.domain.care_plan import (
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_ITEMS,
    MAX_QUOTES,
    CarePlanContextItem,
    CarePlanSection,
)
from medscribe.domain.soap import SOAPNote

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

_SOURCES = (
    ("follow_up", CarePlanSection.FOLLOW_UP),
    ("investigations", CarePlanSection.MONITORING),
    ("treatment_plan", CarePlanSection.INSTRUCTION),
    ("medications", CarePlanSection.MEDICATION),
)


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", text).split())


@dataclass(frozen=True)
class CarePlanItemSpec:
    """What one stated plan item turns into. ``text`` and ``quotes`` are PHI."""

    source_item_id: str
    section: CarePlanSection
    text: str = field(repr=False)
    needs_confirmation: bool = False
    quotes: tuple[str, ...] = field(default=(), repr=False)


def context_of(soap: SOAPNote) -> list[CarePlanContextItem]:
    """The note's diagnoses, impressions, current medications and allergies, word for word, at most MAX_CONTEXT_ITEMS."""

    groups = (
        ("diagnoses", soap.assessment.diagnoses),
        ("clinical_impressions", soap.assessment.clinical_impressions),
        ("current_medications", soap.subjective.current_medications),
        ("allergies", soap.subjective.allergies),
    )
    out: list[CarePlanContextItem] = []

    for name, items in groups:
        for item in items:
            text = _clean(item.text)

            if not text:
                continue

            if len(out) >= MAX_CONTEXT_ITEMS:
                return out

            out.append(CarePlanContextItem(item_id=item.item_id, field=name, text=text[:MAX_CONTEXT_CHARS], uncertain=item.uncertain))

    return out


def draft_items(soap: SOAPNote) -> list[CarePlanItemSpec]:
    """One spec for each follow-up, investigation, treatment-plan and planned-medication statement of the note, grouped as the sections are
    listed above and in the order of the note inside each group. Never cut: a note with more than MAX_ITEMS statements is refused by the service, because
    a plan that silently left out a planned medication or a follow-up would be worse than no draft."""

    specs: list[CarePlanItemSpec] = []

    for field_name, section in _SOURCES:
        for item in getattr(soap.plan, field_name):
            text = _clean(item.text)

            if not text:
                continue

            specs.append(
                CarePlanItemSpec(
                    source_item_id=item.item_id,
                    section=section,
                    text=text,
                    needs_confirmation=item.uncertain,
                    quotes=tuple(e.quote for e in item.evidence)[:MAX_QUOTES],
                )
            )

    return specs
