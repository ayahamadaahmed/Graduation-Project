"""Does a line that would be given to the DOCTOR sound, by its words, as if the PATIENT is speaking in it (a missed speaker change)?

The words never decide who spoke: that is the audio track, or the doctor. This only answers "should this line lose its automatic speaker and be shown for
review". The answer moves in the safe direction only: from an automatic "doctor" to "unknown". It never names anyone and never touches a line the
doctor confirmed. A hit costs the doctor one click; a miss leaves the line at the automatic confidence (0.6), which the grounding rules never accept for
an assessment, a prescription or a plan.
"""
from __future__ import annotations

import re
from typing import Optional

REASON = "possible_speaker_change"
_DIACRITICS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u0640]")

# first-person reports and requests of a patient: symptoms, medicines taken, allergies, and questions about what to take
_PATIENT_VOICE = re.compile(
    r"\bi(?:'m| am| have been|'ve been)? (?:allergic|taking|feeling|having|coughing|vomiting)\b|\bi (?:have|had|feel|felt|take|took|can't|cannot|stopped)\b"
    r"|\bmy (?:chest|head|stomach|back|throat|knee|leg|arm|pain|allergy)\b|\b(?:should|can|do) i (?:take|stop|increase|continue|need)\b|\bit hurts\b"
    r"|(?:^|\s)(?:عندي|عندى|بيوجعني|بيوجعنى|واجعني|واجعنى|تعبان|تعبانه|حاسس|حاسه|باخد|باخذ|اخدت|خدت|بحس)(?=\s|$|[؟?.,،])"
    r"|(?:^|\s)(?:اخد|اوقف|ازود) (?:ايه|الدوا|الجرعه|حاجه)(?=\s|$|[؟?.,،])|(?:^|\s)(?:صدري|صدرى|راسي|راسى|بطني|بطنى|ظهري|ظهرى)(?=\s|$|[؟?.,،])",
    re.IGNORECASE)
# a doctor's own first-person words that the list above would otherwise catch
_DOCTOR_VOICE = re.compile(r"\bi (?:have|had) (?:reviewed|checked|looked|your|the|written|sent|prescribed|a few|some|one more|to)\b|\bi feel (?:that|your|a)\b", re.IGNORECASE)


def _plain(text: str) -> str:
    text = _DIACRITICS.sub("", text)
    return text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "’": "'"}))


def patient_voice_in(text: str, role: Optional[str]) -> bool:
    if role != "doctor" or not isinstance(text, str):
        return False
    return _PATIENT_VOICE.search(_DOCTOR_VOICE.sub(" ", _plain(text))) is not None
