"""Builds the lines of a patient-instructions draft from an APPROVED care plan.

Every line starts as the doctor's own sentence from the care plan, copied unchanged (``verbatim``). With no wording adapter (the default) that
is also how it ends: nothing is added, merged, translated, summarised or inferred, so nothing here can invent a medicine, a dose, a diagnosis
or a treatment change.

If a wording adapter is given, it is asked for a plainer wording of ONE sentence at a time. Its answer is only a suggestion:

* it is refused (and the doctor's sentence kept) unless it is not blank, differs from the original, fits the length limit and passes
  ``instruction_text.fidelity_ok`` (every number kept, no new drug name);
* a suggestion that passes is stored as ``rewritten`` and ``needs_confirmation``: the doctor must confirm, reword or remove it before the
  instructions can be approved, with the original shown beside it;
* an adapter that fails or is slow costs nothing but the rewording: the doctor's sentence is kept.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

from medscribe.domain.care_plan import SECTION_ORDER, CarePlan, CarePlanSection
from medscribe.domain.instruction_text import fidelity_ok
from medscribe.domain.patient_instructions import MAX_ITEM_CHARS, InstructionLanguage, InstructionWording
from medscribe.ports.instruction_wording import InstructionWordingPort

WORDING_TIMEOUT_SECONDS = 10.0

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", text).split())


@dataclass(frozen=True)
class InstructionItemSpec:
    """What one care plan item turns into. ``text`` and ``source_text`` are PHI."""

    source_item_id: str
    section: CarePlanSection
    text: str = field(repr=False)
    source_text: str = field(repr=False)
    wording: InstructionWording
    needs_confirmation: bool


@dataclass(frozen=True)
class DraftedItems:
    specs: list[InstructionItemSpec]
    refused: int  # suggestions the fidelity guard (or the limits) refused: their lines kept the doctor's sentence


async def _suggest(wording: InstructionWordingPort, text: str, section: CarePlanSection, language: InstructionLanguage) -> str | None:
    try:
        suggestion = await asyncio.wait_for(wording.reword(text, section, language), timeout=WORDING_TIMEOUT_SECONDS)
    except Exception:
        return None

    return suggestion if isinstance(suggestion, str) else None


async def draft_items(plan: CarePlan, language: InstructionLanguage, wording: InstructionWordingPort) -> DraftedItems:
    """One spec for each item of the approved plan, in the order the plan is released (follow-up, monitoring, instructions, medicines) and the
    plan's own order inside a section. Never cut and never merged."""

    order = {s: n for n, s in enumerate(SECTION_ORDER)}
    specs: list[InstructionItemSpec] = []
    refused = 0

    for item in sorted(plan.items, key=lambda i: order[i.section]):
        source = _clean(item.text)

        if not source:
            continue

        suggestion = await _suggest(wording, source, item.section, language)
        text, how, confirm = source, InstructionWording.VERBATIM, False

        if suggestion is not None:
            candidate = _clean(suggestion)

            if candidate and candidate != source:
                if len(candidate) <= MAX_ITEM_CHARS and fidelity_ok(source, candidate):
                    text, how, confirm = candidate, InstructionWording.REWRITTEN, True
                else:
                    refused += 1

        specs.append(InstructionItemSpec(
            source_item_id=item.item_id, section=item.section, text=text, source_text=source, wording=how, needs_confirmation=confirm,
        ))

    return DraftedItems(specs, refused)
