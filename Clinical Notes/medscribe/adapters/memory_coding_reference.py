"""In-memory code reference for tests and demos, and the one reference this repository ships: a SYNTHETIC one.

``synthetic_reference()`` holds a few dozen made-up entries whose codes (``SYN.001`` ...) are not any real classification's codes. Their
descriptions are ordinary medical words so that the matcher has something to match in tests and in a demo, but they carry no ICD-10 (or any other
licensed) content, and nothing about them should be read as a classification. A real reference is loaded from a licensed file by
``scripts/load_coding_reference.py`` and read through the SQL reference reader.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from medscribe.domain.coding import CodingReferenceCode, CodingReferenceVersion
from medscribe.ports.coding_reference import MAX_POOL, check_candidates_request
from medscribe.domain.coding_text import search_text

SYNTHETIC_SYSTEM = "SYNTHETIC-TEST"
SYNTHETIC_EDITION = "0"
SYNTHETIC_VERSION_ID = "synthetic_v0"

# (code, English description, Arabic description or None). Invented for tests; not a classification.
SYNTHETIC_CODES: tuple[tuple[str, str, str | None], ...] = (
    ("SYN.001", "Essential hypertension", "ارتفاع ضغط الدم الأساسي"),
    ("SYN.002", "Hypertension", None),
    ("SYN.003", "Hypertensive heart disease", None),
    ("SYN.004", "Type 2 diabetes mellitus", "السكري من النوع الثاني"),
    ("SYN.005", "Type 2 diabetes mellitus with complications", None),
    ("SYN.006", "Type 1 diabetes mellitus", None),
    ("SYN.007", "Diabetes mellitus", None),
    ("SYN.008", "Asthma", "الربو"),
    ("SYN.009", "Chronic obstructive pulmonary disease", None),
    ("SYN.010", "Acute upper respiratory infection", None),
    ("SYN.011", "Acute bronchitis", None),
    ("SYN.012", "Pneumonia", None),
    ("SYN.013", "Urinary tract infection", None),
    ("SYN.014", "Iron deficiency anaemia", None),
    ("SYN.015", "Migraine", "صداع نصفي"),
    ("SYN.016", "Tension-type headache", None),
    ("SYN.017", "Low back pain", None),
    ("SYN.018", "Gastro-oesophageal reflux disease", None),
    ("SYN.019", "Hypothyroidism", None),
    ("SYN.020", "Hyperlipidaemia", None),
    ("SYN.021", "Allergic rhinitis", None),
    ("SYN.022", "Penicillin allergy status", None),
    ("SYN.023", "Heart failure", None),
    ("SYN.024", "Atrial fibrillation", None),
    ("SYN.025", "Chronic kidney disease", None),
)

_T0 = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)


class InMemoryCodingReference:
    """Versions and codes held in dictionaries. ``active`` names the active version id (None = no active version)."""

    def __init__(self, versions: Sequence[CodingReferenceVersion] = (), codes: dict[str, Sequence[CodingReferenceCode]] | None = None,
                 active: str | None = None) -> None:
        self.versions = {v.version_id: v for v in versions}
        self.codes = {vid: list(rows) for vid, rows in (codes or {}).items()}
        self.active = active
        self.calls: list[tuple] = []  # what was asked, so a test can check that only words (never a patient) were passed

    async def active_version(self) -> CodingReferenceVersion | None:
        self.calls.append(("active_version",))

        return None if self.active is None else self.versions.get(self.active)

    async def get_code(self, version_id: str, code: str) -> CodingReferenceCode | None:
        self.calls.append(("get_code", version_id, code))

        return next((c for c in self.codes.get(version_id, ()) if c.code == code), None)

    async def candidates(self, version_id: str, words: Sequence[str], limit: int) -> list[CodingReferenceCode]:
        self.calls.append(("candidates", version_id, tuple(words), limit))
        wanted = check_candidates_request(words, limit)
        scored = []

        for row in self.codes.get(version_id, ()):
            text = search_text(row.description, row.description_ar)
            hits = sum(1 for w in wanted if f" {w} " in text)

            if hits:
                scored.append((-hits, row.code, row))

        scored.sort(key=lambda t: (t[0], t[1]))

        return [row for _, _, row in scored[:min(limit, MAX_POOL)]]


def synthetic_reference(*, activate: bool = True) -> InMemoryCodingReference:
    """The shipped synthetic reference (see the module description)."""

    version = CodingReferenceVersion(
        version_id=SYNTHETIC_VERSION_ID, system=SYNTHETIC_SYSTEM, edition=SYNTHETIC_EDITION, title="Synthetic test reference (not a classification)",
        entry_count=len(SYNTHETIC_CODES), content_sha256="0" * 64, activated_at=_T0 if activate else None,
    )
    rows = [CodingReferenceCode(code=c, description=d, description_ar=a) for c, d, a in SYNTHETIC_CODES]

    return InMemoryCodingReference([version], {SYNTHETIC_VERSION_ID: rows}, SYNTHETIC_VERSION_ID if activate else None)
