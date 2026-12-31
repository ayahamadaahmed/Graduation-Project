"""Read-only interface to the imported code reference (for example an ICD-10 edition that the clinic's team has licensed and loaded).

The reference is DATA, not code: this repository ships no ICD-10 content. A person loads a licensed file with ``scripts/load_coding_reference.py``
and activates one version; the agent only reads. Reference rows are not patient data and not per tenant (so there is no tenant or patient in
any call), but they are licensed content: nothing here writes, and nothing here sends them anywhere.

* ``active_version`` is the one version suggestions are drafted from (None until a person has activated one);
* ``get_code`` finds one code in a given version (the version a list was drafted against stays readable after another one is activated);
* ``candidates`` returns codes whose description shares at least one of the given words (already normalised and folded with
  ``coding_text``), at most ``limit`` of them, those sharing the most words first. The caller ranks them (``coding_text.best_match``).
"""

from __future__ import annotations

import re
from typing import Protocol, Sequence

from medscribe.domain.coding import CodingReferenceCode, CodingReferenceVersion
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError

MAX_POOL = 200
MAX_WORDS = 12
_WORD = re.compile(r"^[^\W_]{1,64}$")


def check_candidates_request(words: Sequence[str], limit: int) -> list[str]:
    """The words without repeats, or ``INVALID_INPUT``. Every reader applies the same rule: 1 to MAX_WORDS plain words (letters and digits,
    up to 64 characters each) and a limit of 1 to MAX_POOL. Nothing else is ever sent to a database."""

    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_POOL:
        raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_POOL}.")

    clean = list(dict.fromkeys(words))

    if not 1 <= len(clean) <= MAX_WORDS or not all(isinstance(w, str) and _WORD.match(w) for w in clean):
        raise WorkflowError(ErrorCode.INVALID_INPUT, f"1 to {MAX_WORDS} plain words are required.")

    return clean


class CodingReference(Protocol):

    async def active_version(self) -> CodingReferenceVersion | None:
        ...

    async def get_code(self, version_id: str, code: str) -> CodingReferenceCode | None:
        ...

    async def candidates(self, version_id: str, words: Sequence[str], limit: int) -> list[CodingReferenceCode]:
        ...
