"""What the stored digest of an existing note says. Read only: nothing here changes a note, a digest, or what the application accepts.

The application's own rule, and the only one it trusts: ``record_sha256`` = SHA-256 of ``record_json`` in UTF-8, lowercase hex (``note_store._sha``; it writes the JSON
sorted, compact and unescaped). A note that does not follow it is never shown as verified (``note_store.SqlNoteRepository.get``, the approved notes of the EHR).
This module only explains WHY an older digest differs:

  verified      the application's own rule
  other_rule    a real SHA-256 of this record by another rule: it covers the stored content, but the application does not check that rule
  part_only     a real SHA-256 of a part of the record: the rest was never covered
  placeholder   not a digest of any content: a pattern SHA-256 cannot produce by chance, or the digest of a constant or of the row's own id
  unexplained   none of these: the record may have been changed after it was hashed. Somebody has to find out

No answer contains text of the note."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

VERIFIED, OTHER_RULE, PART_ONLY, PLACEHOLDER, UNEXPLAINED = "verified", "other_rule", "part_only", "placeholder", "unexplained"
_ENCODINGS = (("UTF-8", "utf-8"), ("UTF-16LE: HASHBYTES over nvarchar", "utf-16-le"), ("code page 1252: HASHBYTES over varchar", "cp1252"), ("code page 1256: HASHBYTES over varchar", "cp1256"),
              ("UTF-8 with a byte order mark", "utf-8-sig"), ("UTF-16 with a byte order mark", "utf-16"))
_CONSTANTS = ("", " ", "{}", "[]", "null", "0", "1", "test", "demo", "placeholder", "synthetic", "fictional", "sample", "seed", "record", "content", "note")
_UUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class Finding:
    note: int
    verdict: str
    rule: str                                                          # which rule matched, or what the pattern is. Never content
    facts: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return f"note {self.note}: {self.verdict} ({self.rule}); " + ", ".join(f"{k}={v}" for k, v in self.facts.items())


def _hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_verified(record_json: Any, record_sha256: Any) -> bool:
    """The application's own rule, exactly. Anything missing or malformed is not verified."""
    try:
        return isinstance(record_json, str) and isinstance(record_sha256, str) and _hex(record_json.encode("utf-8")) == record_sha256
    except UnicodeEncodeError:
        return False


def _written(value: Any) -> Iterator[tuple[str, str]]:
    """The usual ways to write the same JSON value."""
    for order in (True, False):
        for ascii_only in (False, True):
            for name, options in (("compact", {"separators": (",", ":")}), ("with blanks", {}), ("indented by 2", {"indent": 2}), ("indented by 4", {"indent": 4})):
                yield f"{'sorted' if order else 'unsorted'}, {name}{', escaped' if ascii_only else ''}", json.dumps(value, sort_keys=order, ensure_ascii=ascii_only, **options)


def _match(digest: str, texts: Iterable[tuple[str, str]]) -> Optional[str]:
    for name, text in texts:
        for encoding, codec in _ENCODINGS:
            for ending, end in (("", ""), (" and a final line break", "\n"), (" and a final CR LF", "\r\n")):
                if _hex((text + end).encode(codec, "replace")) == digest:
                    return f"{name}, {encoding}{ending}"
    return None


def pattern(digest: str) -> Optional[str]:
    """Why these 64 characters cannot be a SHA-256 of anything: by chance either happens less than once in 10^16."""
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        return "not 64 hex digits"
    for period in (1, 2, 4, 8, 16, 32):
        if digest == digest[:period] * (64 // period):
            return f"the same {period} character(s) repeated"
    if re.search(r"(.)\1{15}", digest):
        return "a run of 16 or more equal characters"
    return None


def _parts(record: Any) -> Iterator[tuple[str, Any]]:
    draft = record.get("draft") if isinstance(record, dict) else None
    if not isinstance(draft, dict):
        return
    yield "the draft without the rest", draft
    versions = draft.get("versions")
    for n, version in enumerate(versions if isinstance(versions, list) else (), start=1):
        yield f"version {n} only", version
        if isinstance(version, dict) and "soap" in version:
            yield f"the SOAP of version {n} only", version["soap"]


def examine(row: Any, shared: bool = False) -> Finding:
    """``row``: id, note_id, tenant_id, record_json, record_sha256, content_sha256 and the row's own ids. ``shared``: another, different note has the same digest."""
    text, digest = row["record_json"], str(row["record_sha256"]).strip().lower()
    try:
        record = json.loads(text)
    except ValueError:
        record = None
    draft = record.get("draft") if isinstance(record, dict) and isinstance(record.get("draft"), dict) else {}
    refs = [draft.get(k) for k in ("patient_ref", "doctor_ref")]
    facts = {
        "status": row["status"], "application_format": isinstance(record, dict) and record.get("format") == 1 and bool(draft),
        "written_as_the_application_writes": record is not None and text == json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        "person_ids_in_it": "uuid" if any(isinstance(r, str) and _UUID.fullmatch(r) for r in refs) else "number" if any(str(r).isdigit() for r in refs) else "other or none",
        "same_people_as_the_row": refs == [str(row["patient_id"]), str(row["doctor_id"])] or refs == [row["patient_id"], row["doctor_id"]],
        "says_it_is_fictional": bool(re.search(r"(?i)synthetic|fictional|placeholder|\bdemo\b|\bseed", text)),
        "content_digest": pattern(str(row["content_sha256"]).strip().lower()) or "looks like a SHA-256",
    }
    if is_verified(text, row["record_sha256"]):
        return Finding(row["id"], VERIFIED, "the application's rule", facts)
    found = pattern(digest) or ("the same digest as another, different note" if shared else None)
    if found:
        return Finding(row["id"], PLACEHOLDER, found, facts)
    own = [(f"the constant {c!r}", c) for c in _CONSTANTS] + [(f"the row's own {k}", str(row[k])) for k in ("id", "note_id", "tenant_id") if row[k] is not None]
    found = _match(digest, own)
    if found:
        return Finding(row["id"], PLACEHOLDER, f"the digest of {found}", facts)
    found = _match(digest, [("the stored text", text)] + ([] if record is None else [(f"the same JSON {how}", t) for how, t in _written(record)]))
    if found:
        return Finding(row["id"], OTHER_RULE, found, facts)
    for name, part in _parts(record):
        found = _match(digest, _written(part))
        if found:
            return Finding(row["id"], PART_ONLY, f"{name}: {found}", facts)
    return Finding(row["id"], UNEXPLAINED, "no known rule gives this digest", facts)


COLUMNS = "id, note_id, tenant_id, provider_id, doctor_id, patient_id, status, record_json, record_sha256, content_sha256"


def examine_all(rows: Iterable[Any]) -> list[Finding]:
    rows = list(rows)
    texts: dict = {}
    for r in rows:
        texts.setdefault(str(r["record_sha256"]).strip().lower(), set()).add(r["record_json"])
    return [examine(r, shared=len(texts[str(r["record_sha256"]).strip().lower()]) > 1) for r in rows]


def summary(findings: Iterable[Finding]) -> str:
    return ", ".join(f"{n} {v}" for v, n in sorted(Counter(f.verdict for f in findings).items())) or "no notes"
