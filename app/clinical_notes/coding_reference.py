"""The diagnosis-code reference (for example a licensed ICD-10 edition), read from a CSV file the clinic owns. No code list ships with MedMind.

``CLINICAL_NOTES_CODING_REFERENCE`` names the file (UTF-8, header ``code,description`` and optionally ``description_ar``), ``CLINICAL_NOTES_CODING_SYSTEM`` and
``CLINICAL_NOTES_CODING_EDITION`` say what it is. The content's hash is part of the version, so every stored suggestion names exactly the list it came from.
Without the file the coding routes answer 503 CODING_REFERENCE_UNAVAILABLE. The list is not patient data and never leaves this process."""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

MAX_BYTES, MAX_ROWS = 64 * 1024 * 1024, 250_000


class CodingReferenceUnavailable(RuntimeError):
    """A fixed message; the line number at most, never the content of a line."""


class FileCodingReference:
    def __init__(self, version: Any, codes: Sequence[Any]) -> None:
        from medscribe.domain.coding_text import search_text

        self._version = version
        self._codes = {c.code: c for c in codes}
        self._texts = [(search_text(c.description, c.description_ar), c) for c in codes]

    async def active_version(self) -> Any:
        return self._version

    async def get_code(self, version_id: str, code: str) -> Any:
        return self._codes.get(code) if version_id == self._version.version_id else None

    async def candidates(self, version_id: str, words: Sequence[str], limit: int) -> list:
        from medscribe.ports.coding_reference import MAX_POOL, check_candidates_request

        wanted = check_candidates_request(words, limit)
        if version_id != self._version.version_id:
            return []
        hits = [(-n, c.code, c) for text, c in self._texts if (n := sum(1 for w in wanted if f" {w} " in text))]
        return [c for _n, _code, c in sorted(hits, key=lambda h: h[:2])[:min(limit, MAX_POOL)]]


@lru_cache(maxsize=2)
def _load(path: str, _changed: float, system: str, edition: str) -> FileCodingReference:
    from medscribe.domain.coding import CodingReferenceCode, CodingReferenceVersion, normalise_code

    data = Path(path).read_bytes()
    if len(data) > MAX_BYTES:
        raise CodingReferenceUnavailable("the coding reference is too large")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        if not {"code", "description"} <= set(reader.fieldnames or ()) or not set(reader.fieldnames) <= {"code", "description", "description_ar"}:
            raise CodingReferenceUnavailable("the coding reference needs the header code,description[,description_ar]")
        codes, seen = [], set()
        for n, row in enumerate(reader, start=2):
            try:
                code = CodingReferenceCode(code=normalise_code(row["code"]), description=row["description"].strip(),
                                           description_ar=(row.get("description_ar") or "").strip() or None)
            except (ValueError, AttributeError, TypeError):
                raise CodingReferenceUnavailable(f"line {n} of the coding reference is not valid") from None
            if code.code in seen or n > MAX_ROWS:
                raise CodingReferenceUnavailable(f"line {n} of the coding reference repeats a code or passes the limit")
            seen.add(code.code)
            codes.append(code)
    except UnicodeDecodeError:
        raise CodingReferenceUnavailable("the coding reference is not UTF-8") from None
    if not codes:
        raise CodingReferenceUnavailable("the coding reference is empty")
    digest = hashlib.sha256(data).hexdigest()
    slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{system}_{edition}")[:40]
    return FileCodingReference(CodingReferenceVersion(version_id=f"{slug}_{digest[:12]}", system=system, edition=edition, title=f"{system} {edition}"[:200],
                                                      entry_count=len(codes), content_sha256=digest, activated_at=datetime.now(timezone.utc)), codes)


def coding_reference(env: Optional[Mapping[str, str]] = None) -> FileCodingReference:
    env = os.environ if env is None else env
    path = (env.get("CLINICAL_NOTES_CODING_REFERENCE") or "").strip()
    system, edition = ((env.get(n) or "").strip() for n in ("CLINICAL_NOTES_CODING_SYSTEM", "CLINICAL_NOTES_CODING_EDITION"))
    if not path or not system or not edition:
        raise CodingReferenceUnavailable("no coding reference is configured")
    try:
        return _load(path, Path(path).stat().st_mtime, system, edition)
    except OSError:
        raise CodingReferenceUnavailable("the coding reference file cannot be read") from None
