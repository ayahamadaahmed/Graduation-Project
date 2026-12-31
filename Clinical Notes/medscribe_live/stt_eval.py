"""Measuring a speech recogniser against recordings whose content is KNOWN. Pure functions: no model, no audio, no clock.

The recordings are synthetic speech (a text-to-speech voice reads a known text; see ``tests/fixtures/voice/``), so the right transcript and the right
speaker of every stretch are known by construction. What these numbers say, and do not say:

* word error rate (WER) and character error rate (CER) count the edits needed to turn what was recognised into what was said, after both are put into
  one spelling (case, punctuation, Arabic diacritics, the commonest Arabic letter variants and digits are written out as English words). They are
  APPROXIMATE: spelling variants the normalisation does not know still count as errors;
* speaker scores compare the label given to each recognised segment with the voice that really spoke there. A label is a group, not a role, so the
  groups are matched to the real voices in the way that gives the best score for them; that favours the recogniser slightly, and it is stated;
* every number is about synthetic voices. They say nothing about human speech, accents, background noise, a microphone or the Egyptian dialect.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

_DIACRITICS = re.compile("[ً-ٰٟـ]")
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ء": ""})
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def spell_number(n: int) -> str:
    if n < 20:
        return _ONES[n]

    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])

    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " and " + spell_number(n % 100))

    return _ONES[n // 1000] + " thousand" + ("" if n % 1000 == 0 else " " + spell_number(n % 1000)) if n < 10_000 else str(n)


def normalise(text: str) -> List[str]:
    """Words of ``text`` in one spelling, so that two ways of writing the same speech compare equal."""

    text = unicodedata.normalize("NFKC", text).translate(_ARABIC_DIGITS).lower()
    text = _DIACRITICS.sub("", text).translate(_ARABIC_LETTERS)
    text = re.sub(r"\d+", lambda m: " " + spell_number(int(m.group())) + " ", text)
    text = text.replace("-", " ")
    text = _PUNCTUATION.sub(" ", text)

    return text.split()


def edit_distance(a: Sequence, b: Sequence) -> int:
    previous = list(range(len(b) + 1))

    for i, x in enumerate(a, start=1):
        current = [i]

        for j, y in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))

        previous = current

    return previous[-1]


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = normalise(reference), normalise(hypothesis)

    return edit_distance(ref, hyp) / max(len(ref), 1)


def character_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = "".join(normalise(reference)), "".join(normalise(hypothesis))

    return edit_distance(ref, hyp) / max(len(ref), 1)


@dataclass(frozen=True)
class Truth:
    speaker: str
    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Heard:
    text: str
    start_ms: int
    end_ms: int
    label: Optional[str]


def _overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> int:
    return max(0, min(a_end, b_end) - max(a_start, b_start))


def speaker_of(segment: Heard, truth: Sequence[Truth]) -> Optional[str]:
    """The voice that really spoke most of ``segment`` (None when it overlaps none of them)."""

    best, best_overlap = None, 0

    for item in truth:
        overlap = _overlap(segment.start_ms, segment.end_ms, item.start_ms, item.end_ms)

        if overlap > best_overlap:
            best, best_overlap = item.speaker, overlap

    return best


@dataclass(frozen=True)
class SpeakerScore:
    segments: int
    labelled: int
    correct: int
    labels_used: int
    voices: int
    unlabelled_share: float
    accuracy: Optional[float]          # of the labelled segments, the share given the label of the right voice (groups matched to voices as favourably as possible)
    time_accuracy: Optional[float]     # the same, weighted by how long each segment lasts


def speaker_score(heard: Sequence[Heard], truth: Sequence[Truth]) -> SpeakerScore:
    voices = sorted({t.speaker for t in truth})
    real = [speaker_of(h, truth) for h in heard]
    labelled = [(h, r) for h, r in zip(heard, real) if h.label is not None and r is not None]
    labels = sorted({h.label for h, _ in labelled if h.label})

    def score(mapping: Dict[str, str]) -> Tuple[int, int]:
        right = sum(1 for h, r in labelled if mapping.get(h.label or "") == r)
        time = sum(h.end_ms - h.start_ms for h, r in labelled if mapping.get(h.label or "") == r)

        return right, time

    best, best_time = 0, 0

    if labels:
        for assignment in itertools.product(voices, repeat=len(labels)) if len(labels) <= 6 else []:       # several groups may belong to one voice
            right, time = score(dict(zip(labels, assignment)))

            if right > best or (right == best and time > best_time):
                best, best_time = right, time

    total_time = sum(h.end_ms - h.start_ms for h, _ in labelled)

    return SpeakerScore(
        segments=len(heard), labelled=len(labelled), correct=best, labels_used=len(labels), voices=len(voices),
        unlabelled_share=0.0 if not heard else 1 - len(labelled) / len(heard),
        accuracy=None if not labelled else best / len(labelled),
        time_accuracy=None if not total_time else best_time / total_time,
    )


def combined_text(items: Sequence[object]) -> str:
    return " ".join(getattr(item, "text") for item in items)
