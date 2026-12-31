"""The default wording adapter for patient instructions: it never rewords anything.

With it, the instructions are the doctor's own sentences from the approved care plan, unchanged. See ``medscribe.ports.instruction_wording``.
"""

from __future__ import annotations

from medscribe.domain.care_plan import CarePlanSection
from medscribe.domain.patient_instructions import InstructionLanguage


class NoWording:

    async def reword(self, text: str, section: CarePlanSection, language: InstructionLanguage) -> str | None:
        return None
