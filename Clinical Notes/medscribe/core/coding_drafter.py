"""Builds a coding-suggestion draft from an APPROVED note, in code and with no model.

For each diagnosis the doctor wrote in the note (``assessment.diagnoses``; not the clinical impressions, which are not diagnoses), the draft
holds the diagnosis word for word (whitespace and control characters tidied, nothing cut) and up to MAX_SUGGESTED codes of the active reference
whose descriptions share words with it (``coding_text``). Nothing is guessed: a diagnosis whose words match no description has no candidates and
the doctor can still look a code up. A diagnosis the note flags as uncertain is copied with that flag; it is the doctor's decision either way.

The match is lexical. It does not read negation, laterality, severity or qualifiers, so a description that differs from the diagnosis only
in such a word can match as well as the right one. ``strength`` says how many of the diagnosis's words a description contains and is never
shown as a clinical confidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

from medscribe.domain.coding import (
    MAX_SUGGESTED,
    MAX_TERMS,
    CandidateOrigin,
    CandidateStrength,
    CodeCandidate,
    CodingReferenceCode,
)
from medscribe.domain.coding_text import MAX_QUERY_TOKENS, Token, best_match, tokenize
from medscribe.domain.soap import SOAPNote
from medscribe.domain.types import MAX_QUOTE_CHARS

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_MAX_QUOTES = 3


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", text).split())


@dataclass(frozen=True)
class DiagnosisSpec:
    """One diagnosis of the note. ``text`` and ``quotes`` are PHI."""

    source_item_id: str
    text: str = field(repr=False)
    uncertain: bool = False
    quotes: tuple[str, ...] = field(default=(), repr=False)


def diagnosis_specs(soap: SOAPNote) -> list[DiagnosisSpec]:
    """One spec for each diagnosis statement of the note, in the note's order. Blank statements are skipped. Never cut: a note with more
    diagnoses than a list can hold is refused by the service, because a list that silently left a diagnosis out would be worse than none."""

    specs = []

    for item in soap.assessment.diagnoses:
        text = _clean(item.text)

        if not text:
            continue

        specs.append(DiagnosisSpec(
            source_item_id=item.item_id,
            text=text,
            uncertain=item.uncertain,
            quotes=tuple(q for q in (_clean(e.quote)[:MAX_QUOTE_CHARS] for e in item.evidence) if q)[:_MAX_QUOTES],
        ))

    return specs


def query_tokens(text: str) -> list[Token]:
    """The words of a diagnosis used to look for codes (at most MAX_QUERY_TOKENS)."""

    return tokenize(text)[:MAX_QUERY_TOKENS]


def rank_candidates(tokens: list[Token], rows: Sequence[CodingReferenceCode], *, limit: int = MAX_SUGGESTED) -> list[CodeCandidate]:
    """The best ``limit`` rows for the diagnosis words: exact matches first, then strong, then partial; inside a strength the larger share of
    the diagnosis's words, then the larger share of the description that is the diagnosis's, then the code. Rows that match too little are
    dropped."""

    ranked = []

    for row in rows:
        match = best_match(tokens, row.description, row.description_ar)

        if match is not None:
            ranked.append((match.sort_key, row.code, row, match))

    ranked.sort(key=lambda t: (t[0], t[1]))

    return [
        CodeCandidate(
            code=row.code, description=row.description, description_ar=row.description_ar, strength=CandidateStrength(match.strength.value),
            origin=CandidateOrigin.AI, matched_terms=[t[:40] for t in match.matched[:MAX_TERMS]],
        )
        for _, _, row, match in ranked[:limit]
    ]
