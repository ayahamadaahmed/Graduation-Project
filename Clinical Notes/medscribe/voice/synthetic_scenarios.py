"""SYNTHETIC consultations for tests and demos. Invented text and invented timings; none of it is, or was ever, a real recording or a real patient.

Each function returns the final recognition results a provider would report for a consultation (``speaker_0`` is the doctor and ``speaker_1``
the patient in every scenario, but that is only how these scripts are written: the voice service never assumes it, the doctor confirms it).
Confidence values are chosen to exercise the review rules: a segment below ``LOW_CONFIDENCE`` must be resolved by the doctor.

``egyptian_*`` scenarios are written in Egyptian Arabic (colloquial spelling and vocabulary), because that is the dialect the doctor portal will
meet first. They have NOT been reviewed by a native Egyptian-Arabic speaker; they are test inputs, not language resources.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from medscribe.ports.speech_to_text import SttResult

DOCTOR, PATIENT = "speaker_0", "speaker_1"

Line = Tuple[Optional[str], str, Optional[float]]


def _script(lines: Sequence[Line], *, step_ms: int = 3_500, prefix: str = "syn") -> List[SttResult]:
    results = []
    clock = 500

    for index, (label, text, confidence) in enumerate(lines, start=1):
        length = 1_200 + 55 * len(text)
        results.append(SttResult(
            is_final=True, text=text, start_ms=clock, end_ms=clock + length, confidence=confidence, speaker_label=label,
            result_id=f"{prefix}:{index}",
        ))
        clock += length + step_ms // 3

    return results


def egyptian_headache() -> List[SttResult]:
    """Colloquial Egyptian Arabic, clear audio: every segment is confident."""

    return _script([
        (DOCTOR, "إيه اللي مضايقك النهارده يا أستاذ؟", 0.95),
        (PATIENT, "عندي صداع جامد في دماغي بقاله تلات تيام ومش عارف أنام.", 0.91),
        (DOCTOR, "بتاخد أي دوا للصداع؟", 0.96),
        (PATIENT, "باخد بنادول، حبتين كل ست ساعات، بس مفيش فايدة.", 0.89),
        (DOCTOR, "هنقيس الضغط. ضغطك النهارده مية وأربعين على تسعين.", 0.93),
        (DOCTOR, "هكتبلك تحليل دم، وتيجي تشوفني بعد أسبوع.", 0.94),
    ], prefix="egy1")


def egyptian_code_switching() -> List[SttResult]:
    """Egyptian Arabic with English drug and test names inside the sentence (code-switching)."""

    return _script([
        (DOCTOR, "بتاخد إيه للضغط يا حاج؟", 0.94),
        (PATIENT, "باخد Concor خمسة ملي كل يوم الصبح، بس ضغطي high من يومين.", 0.86),
        (DOCTOR, "طيب هنعمل blood test و ECG النهارده.", 0.92),
        (PATIENT, "وأنا عندي حساسية من البنسلين.", 0.9),
    ], prefix="egy2")


def egyptian_uncertain_audio() -> List[SttResult]:
    """Noisy audio: a drug name the provider was not sure of (0.41), a dose it was half sure of (0.55), and a segment with no confidence."""

    return _script([
        (DOCTOR, "بتاخد أي أدوية دلوقتي؟", 0.93),
        (PATIENT, "باخد حاجة اسمها فلوكسين أو فلوكستين مش فاكر بالظبط.", 0.41),
        (PATIENT, "وحبتين من الدوا التاني الصبح.", 0.55),
        (DOCTOR, "طيب هراجع الأدوية معاك.", None),
    ], prefix="egy3")


def english_cough() -> List[SttResult]:
    return _script([
        (DOCTOR, "What brings you in today?", 0.97),
        (PATIENT, "I have had a cough for about two weeks and some chest tightness.", 0.94),
        (DOCTOR, "Any fever or shortness of breath?", 0.96),
        (PATIENT, "No fever, but I get short of breath climbing the stairs.", 0.9),
        (DOCTOR, "I will order a chest X-ray and see you again in ten days.", 0.95),
    ], prefix="en1")


def without_speaker_labels() -> List[SttResult]:
    """A provider with no diarization: no segment has a speaker label, so no role can ever be confirmed or guessed."""

    return _script([
        (None, "Chest pain on exertion for three days.", 0.88),
        (None, "ألم في الصدر لما أطلع السلم.", 0.84),
    ], prefix="nodia")


ALL_SCENARIOS = {
    "egyptian_headache": egyptian_headache,
    "egyptian_code_switching": egyptian_code_switching,
    "egyptian_uncertain_audio": egyptian_uncertain_audio,
    "english_cough": english_cough,
    "without_speaker_labels": without_speaker_labels,
}
