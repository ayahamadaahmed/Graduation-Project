"""A local, deterministic text embedder for history search: hashed words and character trigrams.

What it is: each text becomes a vector of ``DIM`` numbers by hashing its words and the three-letter pieces of its words into
buckets (with a sign), then scaling the vector to length 1. Two texts that share words or word stems get vectors that point the
same way; cosine similarity is the dot product.

What it is NOT: a language-understanding model. It matches wording, not meaning: "chest pain" finds "chest pain" and "chest
pains" but not "angina", and an English query does not find an Arabic passage (a drug or test name written in Latin letters
inside an Arabic note does match). It is used because it is local (no patient text leaves the process), deterministic (the same
text, the same vector, on every machine), free, and enough to prove the whole retrieval, security and audit path. A multilingual
embedding model can replace it behind ``EmbeddingPort`` once an integration has been approved; vectors of different models are
never compared, so the passages are simply embedded again.

Arabic is normalised before hashing: diacritics and tatweel removed, alef forms joined, alef maqsura read as ya, ta marbuta as
ha, Arabic-Indic and Persian digits turned into ASCII digits.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Sequence

from medscribe.ports.embedding import Vector

MODEL_NAME = "hashing-ngram-v1"
DIM = 512
MAX_TEXT_CHARS = 20_000  # more than this is cut for embedding (a stored passage is at most 4000)

_DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_WORD = re.compile(r"\w+", re.UNICODE)
_TRANSLATE = str.maketrans(
    {
        "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",   # alef forms -> alef
        "ى": "ي",                                                                 # alef maqsura -> ya
        "ة": "ه",                                                                 # ta marbuta -> ha
        **{chr(0x0660 + i): str(i) for i in range(10)},                                     # Arabic-Indic digits
        **{chr(0x06f0 + i): str(i) for i in range(10)},                                     # Persian digits
    }
)

# Words that carry no meaning for matching. Short lists on purpose: a stop word dropped wrongly costs a match, a kept one costs a little noise.
_STOP_EN = frozenset(
    "a an and are as at be been by for from has have he her his in is it its of on or she that the their there these they this to was were "
    "with without patient doctor note".split()
)
_STOP_AR = frozenset(
    "في من على الى عن مع او و ان هذا هذه ذلك التي الذي كان كانت هو هي هم لا ما قد تم بعد قبل".split()
)
_STOP = _STOP_EN | {w.translate(_TRANSLATE) for w in _STOP_AR}


def normalise_text(text: str) -> str:
    """Lower case, Arabic forms joined, diacritics and punctuation removed; the form used for matching."""

    text = unicodedata.normalize("NFKC", text[:MAX_TEXT_CHARS]).casefold()
    text = _DIACRITICS.sub("", text).translate(_TRANSLATE)

    return " ".join(_WORD.findall(text))


def features(text: str) -> list[tuple[str, float]]:
    """The (feature, weight) pairs of a text: each content word, and the trigrams of words of three letters or more."""

    found: list[tuple[str, float]] = []

    for word in normalise_text(text).split():
        if word in _STOP:
            continue

        found.append((f"w:{word}", 1.0))

        if len(word) >= 3:
            padded = f"^{word}$"
            found.extend((f"t:{padded[i:i + 3]}", 0.35) for i in range(len(padded) - 2))

    return found


def _bucket(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")

    return value % DIM, 1.0 if (value >> 40) & 1 else -1.0


class HashingEmbedder:
    """Implements ``EmbeddingPort``. Local and deterministic; sends nothing anywhere."""

    @property
    def model_name(self) -> str:
        return MODEL_NAME

    @property
    def dim(self) -> int:
        return DIM

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._one(text) for text in texts]

    @staticmethod
    def _one(text: str) -> Vector:
        values = [0.0] * DIM

        for feature, weight in features(text):
            index, sign = _bucket(feature)
            values[index] += sign * weight

        length = math.sqrt(sum(v * v for v in values))

        if length == 0.0:
            return tuple(values)  # nothing to compare: all zeros, scores 0 against everything

        return tuple(v / length for v in values)


def cosine(a: Vector, b: Vector) -> float:
    """The dot product of two vectors of length 1 (0 when either is empty or they differ in size)."""

    if len(a) != len(b):
        return 0.0

    return sum(x * y for x, y in zip(a, b))
