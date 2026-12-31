"""Deterministic SOAP assembly from grounded statements.

No LLM, no randomness, no clock. The same ``ExtractionResult`` always gives the
same note, item ids and flags.

The assembler only *places* statements; it never writes, rewords, merges or
infers clinical content:

* a statement goes to the field that matches its category;
* it is placed only if the section accepts its source type (the SOAP schema
  keeps patient reports out of Objective and anything but clinician-stated
  content out of Assessment and Plan);
* a statement that cannot be placed is NOT dropped silently: it is returned in
  ``AssemblyResult.unplaced`` and announced by a flag;
* exact duplicates (same category, source, wording) are merged and keep every
  piece of evidence;
* every grounding decision from the extractor (withheld / downgraded /
  repaired) and every transcript concern becomes a doctor-visible flag.

Absence of a statement stays absence: ``SOAPNote.*.not_documented`` lists the
empty fields, so a missing allergy is "not documented", never "no allergies".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from medscribe.core.clinical_extractor import ExtractionResult
from medscribe.core.evidence import normalize_text
from medscribe.core.grounding import Action, IssueCode, StatementIssue
from medscribe.domain.enums import (
    FlagSeverity,
    FlagType,
    OutputLanguage,
    StatementCategory,
)
from medscribe.domain.extraction import EvidenceRef, ExtractedStatement
from medscribe.domain.soap import (
    Assessment,
    Objective,
    Plan,
    SOAPItem,
    SOAPNote,
    Subjective,
)
from medscribe.domain.validation import ValidationFlag

_SECTIONS = (
    ("subjective", Subjective),
    ("objective", Objective),
    ("assessment", Assessment),
    ("plan", Plan),
)

# Fields that hold one item instead of a list.
SINGLE_VALUE_FIELDS = frozenset({("subjective", "chief_complaint")})

# category -> (section name, section class, field name), derived from the schema.
PLACEMENT: dict[StatementCategory, tuple[str, type, str]] = {
    category: (name, section, field_name)
    for name, section in _SECTIONS
    for field_name, categories in section.FIELD_CATEGORIES.items()
    for category in categories
}

MAX_EVIDENCE_REFS = 10
_MAX_QUOTED_TEXT = 200


class UnplacedReason(str, Enum):
    SOURCE_NOT_ALLOWED_IN_SECTION = "source_not_allowed_in_section"
    FIELD_ALREADY_FILLED = "field_already_filled"


@dataclass(frozen=True)
class UnplacedStatement:
    index: int
    reason: UnplacedReason
    statement: ExtractedStatement = field(repr=False)


@dataclass(frozen=True)
class AssemblyResult:
    soap: SOAPNote
    flags: tuple[ValidationFlag, ...]
    unplaced: tuple[UnplacedStatement, ...] = ()
    duplicates_merged: int = 0

    @property
    def placed_count(self) -> int:
        return len(self.soap.all_items())

    @property
    def blocking_flags(self) -> tuple[ValidationFlag, ...]:
        return tuple(f for f in self.flags if f.severity is FlagSeverity.BLOCKING)


# --- messages (doctor-facing, English for now; localisation is a later step) --

_WITHHELD_REASON = {
    IssueCode.SCHEMA_INVALID: "it was malformed",
    IssueCode.UNKNOWN_SEGMENT: "it cited a transcript segment that does not exist",
    IssueCode.QUOTE_NOT_FOUND: "its supporting quote was not found in the transcript",
    IssueCode.CATEGORY_SOURCE_MISMATCH: (
        "assessment and plan content must be stated by the clinician"
    ),
    IssueCode.SPEAKER_CONFLICT: "it was attributed to the wrong speaker",
    IssueCode.SPEAKER_UNVERIFIED: (
        "assessment, plan and examination content needs a confirmed clinician speaker"
    ),
    IssueCode.NUMBER_UNSUPPORTED: "a number differs from the transcript",
    IssueCode.NUMBER_ORDER_MISMATCH: "numbers are in a different order than the transcript",
    IssueCode.UNIT_MISMATCH: "a unit differs from the transcript",
    IssueCode.FREQUENCY_MISMATCH: "how often differs from the transcript",
    IssueCode.MEDICATION_NAME_NOT_FOUND: "the drug name is not in the transcript wording",
    IssueCode.NEGATION_CONFLICT: "it contradicts what was said (negation)",
    IssueCode.ANSWER_UNCLEAR: "the short answer it rests on does not clearly say yes or no",
}

_KEPT_NOTE = {
    IssueCode.SPEAKER_UNVERIFIED: "The speaker role was not confirmed; the source is marked unclear.",
    IssueCode.UNCERTAIN_NOT_FLAGGED: "The source was unclear; the item is marked uncertain.",
    IssueCode.UNIT_NOT_STATED: "A unit is not stated in the transcript; please verify.",
    IssueCode.FREQUENCY_NOT_STATED: (
        "How often is not fully stated in the transcript; please verify."
    ),
    IssueCode.FREQUENCY_AMBIGUOUS: (
        "The transcript gives more than one frequency and none could be tied "
        "to this medicine; please verify."
    ),
    IssueCode.MEDICATION_NAME_UNVERIFIABLE: (
        "The drug name could not be matched to the transcript wording; please verify."
    ),
    IssueCode.ANSWER_WITHOUT_QUESTION: (
        "This rests on a short answer (\"no\", \"yes\") without the question it answers; check the question in the transcript."
    ),
    IssueCode.ANSWER_UNCLEAR: (
        "This rests on a short answer that does not clearly say yes or no (\"okay\", \"right\"); check the question and the answer."
    ),
    IssueCode.MIXED_SEGMENT: (
        "Part of the evidence comes after a question in the same transcript line, where the speaker may change; listen to who said it."
    ),
    IssueCode.ANSWERED_QUESTION: (
        "The patient's answer was read with the doctor's question it answers (both are cited); check that the answer is to that question."
    ),
    IssueCode.REFILED_AS_HISTORY: (
        "Placed with the history the patient gave: the model filed it as an observation or examination finding, but only the patient's own "
        "lines support it, and only what the clinician observes goes under Objective."
    ),
}


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_QUOTED_TEXT else text[: _MAX_QUOTED_TEXT - 3] + "..."


def _issue_message(issue: StatementIssue) -> str:
    if issue.action is Action.WITHHELD:
        reason = _WITHHELD_REASON.get(issue.code, "it could not be verified")

        if issue.statement is None:
            return f"A proposed statement was not included because {reason}."

        return f'Not included: "{_clip(issue.statement.text)}" because {reason}.'

    return _KEPT_NOTE.get(issue.code, "This item needs your attention.")


def _segment_ids(statement: ExtractedStatement) -> list[int]:
    ids = sorted({sid for ref in statement.evidence for sid in ref.segment_ids})
    return ids[:20]


def _dedup_key(statement: ExtractedStatement) -> tuple:
    return (
        statement.category,
        statement.source_type,
        statement.uncertain,
        " ".join(normalize_text(statement.text).split()),
    )


def _merge_evidence(
    kept: ExtractedStatement, other: ExtractedStatement
) -> ExtractedStatement:
    refs: list[EvidenceRef] = list(kept.evidence)
    seen = {(tuple(r.segment_ids), r.quote) for r in refs}

    for ref in other.evidence:
        marker = (tuple(ref.segment_ids), ref.quote)

        if marker not in seen and len(refs) < MAX_EVIDENCE_REFS:
            refs.append(ref)
            seen.add(marker)

    return kept.model_copy(update={"evidence": refs})


def _accepted_indices(result: ExtractionResult) -> list[int]:
    """Position, in the model's output, of each accepted statement."""

    statements = result.extraction.statements

    if not result.issues:
        return list(range(len(statements)))

    withheld = {i.index for i in result.issues if i.action is Action.WITHHELD}
    indices = [
        i for i in range(result.statements_received) if i not in withheld
    ]

    if len(indices) != len(statements):
        raise ValueError("extraction result is internally inconsistent")

    return indices


# --- assembly ---------------------------------------------------------------


def assemble_soap(
    result: ExtractionResult,
    *,
    output_language: OutputLanguage,
) -> AssemblyResult:
    """Place grounded statements into a SOAP note and collect flags."""

    indices = _accepted_indices(result)

    # Deterministic order: earliest evidence first, then the model's order.
    entries = sorted(
        zip(indices, result.extraction.statements),
        key=lambda pair: (
            min(_segment_ids(pair[1]) or [10**9]),
            pair[0],
        ),
    )

    # 1. merge exact duplicates ------------------------------------------------
    kept: list[tuple[int, ExtractedStatement]] = []
    by_key: dict[tuple, int] = {}
    alias: dict[int, int] = {}  # merged index -> kept index
    merged = 0

    for index, statement in entries:
        key = _dedup_key(statement)

        if key in by_key:
            position = by_key[key]
            kept_index, kept_statement = kept[position]
            kept[position] = (kept_index, _merge_evidence(kept_statement, statement))
            alias[index] = kept_index
            merged += 1
            continue

        by_key[key] = len(kept)
        kept.append((index, statement))

    # 2. place ---------------------------------------------------------------------
    slots: dict[str, dict[str, object]] = {name: {} for name, _ in _SECTIONS}
    item_id_by_index: dict[int, str] = {}
    unplaced: list[UnplacedStatement] = []

    for number, (index, statement) in enumerate(kept, start=1):
        section_name, section, field_name = PLACEMENT[statement.category]

        allowed = section.ALLOWED_SOURCES

        if allowed is not None and statement.source_type not in allowed:
            unplaced.append(
                UnplacedStatement(
                    index, UnplacedReason.SOURCE_NOT_ALLOWED_IN_SECTION, statement
                )
            )
            continue

        single = (section_name, field_name) in SINGLE_VALUE_FIELDS

        if single and field_name in slots[section_name]:
            unplaced.append(
                UnplacedStatement(index, UnplacedReason.FIELD_ALREADY_FILLED, statement)
            )
            continue

        item = SOAPItem.model_validate(
            {**statement.model_dump(), "item_id": f"itm_{number:04d}"}
        )
        item_id_by_index[index] = item.item_id

        if single:
            slots[section_name][field_name] = item
        else:
            slots[section_name].setdefault(field_name, []).append(item)

    for merged_index, kept_index in alias.items():
        if kept_index in item_id_by_index:
            item_id_by_index[merged_index] = item_id_by_index[kept_index]

    soap = SOAPNote(
        language=output_language,
        **{name: section(**slots[name]) for name, section in _SECTIONS},
    )

    # 3. flags ----------------------------------------------------------------------
    statement_by_index = dict(entries)
    flags: list[ValidationFlag] = []

    def add(
        flag_type: FlagType,
        severity: FlagSeverity,
        message: str,
        *,
        item_id: str | None = None,
        segment_ids: list[int] | None = None,
    ) -> None:
        flags.append(
            ValidationFlag(
                flag_id=f"flg_asm_{len(flags) + 1:03d}",
                type=flag_type,
                severity=severity,
                message=message[:500],
                item_id=item_id,
                segment_ids=segment_ids or [],
            )
        )

    for issue in result.issues:
        if issue.action is Action.WITHHELD:
            add(issue.flag_type, FlagSeverity.WARNING, _issue_message(issue))
            continue

        statement = statement_by_index.get(issue.index)
        add(
            issue.flag_type,
            FlagSeverity.INFO
            if issue.action is Action.REPAIRED
            else FlagSeverity.WARNING,
            _issue_message(issue),
            item_id=item_id_by_index.get(issue.index),
            segment_ids=_segment_ids(statement) if statement else [],
        )

    for entry in unplaced:
        if entry.reason is UnplacedReason.SOURCE_NOT_ALLOWED_IN_SECTION:
            add(
                FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
                FlagSeverity.WARNING,
                f'Not placed in the note: "{_clip(entry.statement.text)}". '
                "Its source does not belong in that section; please add it "
                "manually if it is correct.",
                segment_ids=_segment_ids(entry.statement),
            )
        else:
            add(
                FlagType.MISSING_INFORMATION,
                FlagSeverity.WARNING,
                f'Not placed in the note: "{_clip(entry.statement.text)}". '
                "The field holds one item and is already filled; please add "
                "it manually if needed.",
                segment_ids=_segment_ids(entry.statement),
            )

    for concern in result.extraction.transcript_concerns:
        add(
            FlagType.UNCERTAIN_TRANSCRIPTION,
            FlagSeverity.WARNING,
            f"Transcript concern: {concern}",
        )

    if not soap.all_items():
        add(
            FlagType.MISSING_INFORMATION,
            FlagSeverity.BLOCKING,
            "The note is empty: no statement could be verified against the "
            "transcript. Review the transcript before approving anything.",
        )

    return AssemblyResult(
        soap=soap,
        flags=tuple(flags),
        unplaced=tuple(unplaced),
        duplicates_merged=merged,
    )