"""Cuts an APPROVED note into the passages that history search can find, and the live records into passages.

Only text the doctor approved goes into a note passage: the SOAP items of the approved version, section by section, each passage
headed by its section ([Subjective], [Objective], [Assessment], [Plan]) so the reader sees where in the note it stands. The
transcript is never indexed. An item the note marks as uncertain keeps that mark ("[uncertain]") so a doubtful statement is not
read as a settled one later. Nothing is added: no summary, no normalisation of values, no "normal" for what was not documented.

Encounters and laboratory reports are cut the same way when they are read live (``encounter_candidate``, ``lab_candidates``).
A report that was entered in error is not history and is left out.

Pure functions, no I/O. Passage text is PHI and is never put in an error message.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, Sequence

from medscribe.domain.history import HistorySourceKind
from medscribe.domain.review import NoteDraft
from medscribe.ports.history_store import Candidate

MAX_CHUNK_CHARS = 1_200  # well inside the 4000 the table accepts
MAX_CHUNKS_PER_NOTE = 200

_ARABIC = re.compile("[ء-ي]")
_LATIN = re.compile(r"[A-Za-z]")
_SECTIONS = (("Subjective", "subjective"), ("Objective", "objective"), ("Assessment", "assessment"), ("Plan", "plan"))
UNCERTAIN_MARK = " [uncertain]"


@dataclass(frozen=True)
class ChunkDraft:
    chunk_no: int
    text: str
    language: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def detect_language(text: str) -> str:
    """``ar``, ``en`` or ``mixed`` by the letters of the text (a header in brackets does not count)."""

    body = re.sub(r"^\[[A-Za-z ]+\]\n?", "", text)
    arabic, latin = len(_ARABIC.findall(body)), len(_LATIN.findall(body))
    total = arabic + latin

    if total == 0:
        return "en"

    if min(arabic, latin) / total >= 0.2:
        return "mixed"

    return "ar" if arabic > latin else "en"


def _split_long(line: str, limit: int) -> list[str]:
    """A line longer than the limit is cut at a space where it can be, so a word is not torn in two."""

    pieces: list[str] = []

    while len(line) > limit:
        cut = line.rfind(" ", 0, limit)
        cut = cut if cut > limit // 2 else limit
        pieces.append(line[:cut].rstrip())
        line = line[cut:].lstrip()

    if line:
        pieces.append(line)

    return pieces


def _pack(header: str, lines: Sequence[str], limit: int = MAX_CHUNK_CHARS) -> list[str]:
    """Group lines into passages of at most ``limit`` characters, each starting with ``header``."""

    room = limit - len(header) - 1
    expanded = [piece for line in lines for piece in _split_long(line, room)]
    passages: list[str] = []
    current: list[str] = []
    size = 0

    for line in expanded:
        if current and size + 1 + len(line) > room:
            passages.append(header + "\n" + "\n".join(current))
            current, size = [], 0

        current.append(line)
        size += (1 if size else 0) + len(line)

    if current:
        passages.append(header + "\n" + "\n".join(current))

    return passages


def chunk_note(draft: NoteDraft) -> list[ChunkDraft]:
    """The passages of an approved note's current version, in the order of the note. ``chunk_no`` starts at 1."""

    soap = draft.current_version.soap
    texts: list[str] = []

    for label, attribute in _SECTIONS:
        lines = []

        for item in getattr(soap, attribute).all_items():
            line = " ".join(item.text.split())

            if line:
                lines.append(line + (UNCERTAIN_MARK if item.uncertain else ""))

        if lines:
            texts.extend(_pack(f"[{label}]", lines))

    if len(texts) > MAX_CHUNKS_PER_NOTE:
        raise ValueError("the note has too many passages")

    return [ChunkDraft(n, text, detect_language(text)) for n, text in enumerate(texts, 1)]


def chunk_id_for(tenant_id: str, source_kind: str, source_ref: str, source_version: int, chunk_no: int) -> str:
    """The same passage always gets the same id, so indexing twice cannot make a second copy."""

    key = f"{tenant_id}\x1f{source_kind}\x1f{source_ref}\x1f{source_version}\x1f{chunk_no}"

    return "rag_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:40]


# --- live records ---------------------------------------------------------------------------------------------------------------------------


def _day(value: date | datetime | None) -> date | None:
    return value.date() if isinstance(value, datetime) else value


def _number(value: Decimal | float | int | None) -> str:
    if value is None:
        return ""

    text = format(Decimal(str(value)).normalize(), "f")

    return text


def encounter_candidate(
    *, encounter_id: str, started_at: date | datetime, kind: str, status: str, source_tenant_id: str | None, shared: bool
) -> Candidate | None:
    """A completed encounter as one short passage. Planned, cancelled and unfinished encounters are not history."""

    if status != "completed":
        return None

    day = _day(started_at)
    text = f"Encounter: {kind.replace('_', ' ')} on {day.isoformat() if day else 'unknown date'}, {status}."

    return Candidate(
        passage_id=f"live:encounter:{encounter_id}", source_kind=HistorySourceKind.ENCOUNTER, source_ref=encounter_id,
        source_version=None, chunk_no=None, text=text, language="en", occurred_on=day, source_tenant_id=source_tenant_id,
        shared=shared, live=True,
    )


@dataclass(frozen=True)
class LabRow:
    lab_report_id: str
    panel_name: str
    collected_at: date | datetime
    report_status: str
    test_name: str
    value_text: str | None
    value_num: Decimal | float | int | None
    unit: str | None
    ref_low: Decimal | float | int | None
    ref_high: Decimal | float | int | None
    abnormal_flag: str | None
    source_tenant_id: str | None
    shared: bool


def _lab_line(row: LabRow) -> str:
    value = row.value_text if row.value_text else _number(row.value_num)
    line = f"{row.test_name}: {value}".rstrip(": ")

    if row.unit and value:
        line += f" {row.unit}"

    if row.ref_low is not None or row.ref_high is not None:
        line += f" (ref {_number(row.ref_low) or '?'}-{_number(row.ref_high) or '?'})"

    if row.abnormal_flag and row.abnormal_flag not in ("normal", "unknown"):
        line += f" {row.abnormal_flag}"

    return line


def lab_candidates(rows: Iterable[LabRow]) -> list[Candidate]:
    """One or more passages per laboratory report: the panel, the collection date, the status and each result as written."""

    reports: dict[str, list[LabRow]] = {}

    for row in rows:
        if row.report_status == "entered_in_error":
            continue

        reports.setdefault(row.lab_report_id, []).append(row)

    candidates: list[Candidate] = []

    for report_id in sorted(reports):
        group = sorted(reports[report_id], key=lambda r: r.test_name)
        first = group[0]
        day = _day(first.collected_at)
        header = f"[Lab report] {first.panel_name}, collected {day.isoformat() if day else 'unknown date'}, {first.report_status}"

        for n, text in enumerate(_pack(header, [_lab_line(r) for r in group]), 1):
            candidates.append(
                Candidate(
                    passage_id=f"live:lab_report:{report_id}:{n}", source_kind=HistorySourceKind.LAB_REPORT, source_ref=report_id,
                    source_version=None, chunk_no=n, text=text, language=detect_language(text), occurred_on=day,
                    source_tenant_id=first.source_tenant_id, shared=first.shared, live=True,
                )
            )

    return candidates
