"""The one place a model could be used for patient instructions: a plainer wording of a single sentence the doctor already approved.

The port is deliberately narrow. It receives ONE sentence, its section and the language of the document, and returns one sentence or nothing.
It never sees the patient, the note or the rest of the plan, and it cannot add or remove a line. What it returns is a SUGGESTION: the drafter
refuses it unless it keeps every number and adds no drug name (``instruction_text.fidelity_ok``), and an accepted one is stored as a line the
doctor must confirm. Returning ``None`` (or failing, or being too slow) keeps the doctor's own sentence.

No adapter for a real model exists in this code base, and none may be added without the data-processing decision for sending a clinical
sentence to an external service. ``NoWording`` (the default) returns nothing, so by default the instructions are the doctor's own sentences.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.care_plan import CarePlanSection
from medscribe.domain.patient_instructions import InstructionLanguage


class InstructionWordingPort(Protocol):

    async def reword(self, text: str, section: CarePlanSection, language: InstructionLanguage) -> str | None:
        ...
