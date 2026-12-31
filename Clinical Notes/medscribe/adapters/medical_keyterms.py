"""Medical vocabulary for keyterm prompting (Deepgram Nova-3 and ElevenLabs Scribe v2): named SETS of terms, chosen by the person who starts the server (by
set or by specialty).

Keyterm prompting tells the recogniser which words are likely, so a drug name or a procedure that IS spoken is recognised as that word: Deepgram's documented
``keyterm`` query parameter (repeated once per term; plain terms only, no weights; never the legacy ``keywords``), ElevenLabs' documented ``keyterms`` field.
It is a hint to the recogniser, not a rewrite: this code never adds, replaces or corrects a word of what a provider returns. A term is useful only when it may actually be spoken, which is why nothing is attached by default and the sets are chosen for
the consultations at hand (``--deepgram-keyterms respiratory,antibiotics`` or ``--deepgram-keyterms specialty:pulmonology``) instead of every term of every
specialty on every request. Deepgram limits keyterms to 500 tokens per request and recommends 20 to 50 focused terms: ``MAX_KEYTERMS`` keeps a choice below that.

A term is plain text: letters (any script, so an Arabic term is possible), digits, spaces, hyphens, apostrophes, full stops and slashes; no comma, semicolon,
colon (the legacy ``keywords`` weight syntax) or line break; at most five words (ElevenLabs' limit per term).

The categories say what a term is, for the comparison script (``scripts/compare_stt_providers.py``): drug names, conditions and symptoms, procedures and
measurements, devices, roles, and documentation phrases are measured separately there.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

MAX_KEYTERMS = 50
MAX_KEYTERM_CHARS = 40
MAX_KEYTERM_TOTAL_CHARS = 600               # a conservative bound well under Deepgram's 500 tokens per request (Arabic counts more tokens per letter) and a short URL
MAX_KEYTERM_WORDS = 5                       # ElevenLabs: at most five words per keyterm
KEYTERM_SHAPE = re.compile(r"^[^\W_](?:[\w '\-./\u064b-\u065f\u0670]{0,38}[^\W_.]|[\u064b-\u065f\u0670])?$")   # Arabic vowel marks allowed inside
SET_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

DRUG, CONDITION, PROCEDURE, DEVICE, ROLE, PHRASE = "drug", "condition", "procedure", "device", "role", "documentation"

# term -> category (the starting vocabulary: respiratory and antibiotic terms that are spoken in English inside Egyptian Arabic sentences)
CATEGORIES: Dict[str, str] = {
    "Asthma": CONDITION, "Wheezing": CONDITION, "Chest pain": CONDITION,
    "Symbicort": DRUG, "Ventolin": DRUG, "Penicillin": DRUG, "Augmentin": DRUG, "Amoxicillin": DRUG,
    "Inhaler": DEVICE,
    "Spirometry": PROCEDURE, "Oxygen saturation": PROCEDURE,
    "Pulmonologist": ROLE,
    "Medical history": PHRASE, "Referral note": PHRASE, "Follow-up": PHRASE, "Assessment": PHRASE,
}

KEYTERM_SETS: Dict[str, Tuple[str, ...]] = {
    "clinical_core": ("Medical history", "Referral note", "Follow-up", "Assessment", "Chest pain", "Oxygen saturation"),
    "respiratory": ("Asthma", "Symbicort", "Ventolin", "Inhaler", "Wheezing", "Spirometry", "Pulmonologist", "Oxygen saturation"),
    "antibiotics": ("Penicillin", "Augmentin", "Amoxicillin"),
}

# a specialty (the names of medscribe/templates/specialty, plus pulmonology) -> the sets its consultations are likely to need
SPECIALTY_SETS: Dict[str, Tuple[str, ...]] = {
    "pulmonology": ("clinical_core", "respiratory", "antibiotics"),
    "internal_medicine": ("clinical_core", "respiratory", "antibiotics"),
    "general_practice": ("clinical_core", "respiratory", "antibiotics"),
    "pediatrics": ("clinical_core", "respiratory", "antibiotics"),
    "cardiology": ("clinical_core",),
    "orthopedics": ("clinical_core",),
}


class VocabularyError(ValueError):
    """A vocabulary choice or file that cannot be used, said without any term of it."""


def valid_keyterm(term: object) -> bool:
    return (isinstance(term, str) and len(term) <= MAX_KEYTERM_CHARS and bool(KEYTERM_SHAPE.fullmatch(term)) and "  " not in term
            and len(term.split()) <= MAX_KEYTERM_WORDS)


def check_keyterms(terms: Iterable[str]) -> Tuple[str, ...]:
    """The terms as they will be sent: each one checked, duplicates (ignoring case) dropped, order kept, within the limits."""

    if isinstance(terms, (str, bytes)):
        raise VocabularyError("keyterms are a list of terms, not one string")

    out: List[str] = []
    seen = set()

    for term in terms:
        if not valid_keyterm(term):
            raise VocabularyError("a keyterm is plain text of 1 to 40 characters and at most 5 words: letters, digits, spaces, hyphens, apostrophes, "
                                  "full stops or slashes (no comma, semicolon, colon or line break)")

        if term.casefold() not in seen:
            seen.add(term.casefold())
            out.append(term)

    if len(out) > MAX_KEYTERMS or sum(len(t) for t in out) > MAX_KEYTERM_TOTAL_CHARS:
        raise VocabularyError(f"at most {MAX_KEYTERMS} keyterms ({MAX_KEYTERM_TOTAL_CHARS} characters in all) are sent with one request")

    return tuple(out)


def load_sets(path: Path) -> Dict[str, Tuple[str, ...]]:
    """A vocabulary file: ``{"sets": {"name": ["term", ...]}}`` (UTF-8 JSON). Its sets are added to (or replace) the built-in ones of the same name."""

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise VocabularyError("the keyterm file could not be read as UTF-8 JSON") from None

    sets = data.get("sets") if isinstance(data, dict) else None

    if not isinstance(sets, dict) or not sets:
        raise VocabularyError('the keyterm file is {"sets": {"name": ["term", ...]}}')

    out: Dict[str, Tuple[str, ...]] = {}

    for name, terms in sets.items():
        if not isinstance(name, str) or not SET_NAME.match(name) or not isinstance(terms, list) or not terms:
            raise VocabularyError("each set of the keyterm file has a lower-case name and a list of terms")

        out[name] = check_keyterms(terms)

    return out


def choose_keyterms(names: Iterable[str], extra_sets: Optional[Mapping[str, Tuple[str, ...]]] = None) -> Tuple[str, ...]:
    """The terms of the chosen sets, in order. A name is a set (``respiratory``) or a specialty (``specialty:pulmonology``). Nothing chosen: no keyterm."""

    sets = {**KEYTERM_SETS, **(extra_sets or {})}
    chosen: List[str] = []

    for raw in names:
        name = raw.strip()

        if not name:
            continue

        if name.startswith("specialty:"):
            specialty = name[len("specialty:"):]

            if specialty not in SPECIALTY_SETS:
                raise VocabularyError(f"unknown specialty; known: {', '.join(sorted(SPECIALTY_SETS))}")

            for set_name in SPECIALTY_SETS[specialty]:
                chosen.extend(sets[set_name])
        elif name in sets:
            chosen.extend(sets[name])
        else:
            raise VocabularyError(f"unknown keyterm set; known: {', '.join(sorted(sets))} (or specialty:NAME)")

    return check_keyterms(chosen)


def category_of(term: str) -> Optional[str]:
    folded = term.casefold()

    return next((category for known, category in CATEGORIES.items() if known.casefold() == folded), None)
