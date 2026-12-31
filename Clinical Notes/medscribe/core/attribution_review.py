"""Review items: the clinically important statements whose speaker could not be established reliably.

With automatic speaker resolution the doctor no longer reviews every segment. What still needs the doctor is narrow: a statement that matters
clinically AND rests on a segment whose speaker is uncertain (unknown, or identified automatically). Each becomes ONE blocking validation flag
(``FlagType.SOURCE_ATTRIBUTION_UNCERTAIN``, id ``flg_attr_NNN``) pointing at the uncertain segment(s), so the note cannot be approved until the doctor
has looked: by choosing who spoke (the draft is made again with that decision: ``ReviewService.correct_speakers``) or by acknowledging it.

Two kinds, both decided by grounding (``medscribe.core.grounding``), never by this module:

* NOT IN THE NOTE: a statement withheld because its speaker could not be verified, or because the speaker it cites contradicts its source
  (an examination finding, a plan, a prescription or an assessment from a speaker nobody verified is never put in the note as the clinician's);
* IN THE NOTE, MARKED UNCLEAR: a statement kept with its source downgraded to "unclear" because its speaker could not be verified.

A line that may hold two voices (its cited words come after a question in the same line: ``grounding.turn_inside``) counts as uncertain for the
statements resting on those words, whatever its label, and its item says so: choosing one speaker for the whole line cannot split it, so the
doctor checks the statement against the audio and edits or acknowledges.

A statement resting on a line that may hold two voices is an item whatever its category (the label of those words is not relied on at all).
"Clinically important" is decided from the statement's category and structure, and from negation words in it or its evidence: medications (current
or planned, including a warning about one), allergies, examination findings, vital signs, assessments, diagnoses, impressions, plans,
investigations, follow-up, and anything negated. Everything else stays a warning (shown with the full transcript, not as a review item). The words of
a statement are used here only to decide whether the doctor should LOOK -- never to decide who spoke.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from medscribe.core.evidence import has_negation
from medscribe.core.grounding import Action, IssueCode, StatementIssue, turn_inside
from medscribe.domain.consultation import ProcessedTranscript, TranscriptSegment
from medscribe.domain.enums import FlagSeverity, FlagType, SourceType, Speaker, StatementCategory
from medscribe.domain.extraction import ExtractedStatement
from medscribe.domain.soap import SOAPNote
from medscribe.domain.validation import ValidationFlag

IMPORTANT = frozenset({
    StatementCategory.CURRENT_MEDICATION, StatementCategory.PLANNED_MEDICATION, StatementCategory.ALLERGY, StatementCategory.EXAM_FINDING,
    StatementCategory.VITAL_SIGN, StatementCategory.ASSESSMENT, StatementCategory.DIAGNOSIS, StatementCategory.CLINICAL_IMPRESSION,
    StatementCategory.TREATMENT_PLAN, StatementCategory.INVESTIGATION, StatementCategory.FOLLOW_UP,
})
ATTRIBUTION_CODES = frozenset({IssueCode.SPEAKER_UNVERIFIED, IssueCode.SPEAKER_CONFLICT, IssueCode.CATEGORY_SOURCE_MISMATCH})
FLAG_PREFIX = "flg_attr_"
MAX_ITEMS = 30
_KIND = {
    StatementCategory.CURRENT_MEDICATION: "a medication", StatementCategory.PLANNED_MEDICATION: "a prescription", StatementCategory.ALLERGY: "an allergy",
    StatementCategory.EXAM_FINDING: "an examination finding", StatementCategory.VITAL_SIGN: "a vital sign", StatementCategory.ASSESSMENT: "an assessment",
    StatementCategory.DIAGNOSIS: "a diagnosis", StatementCategory.CLINICAL_IMPRESSION: "a clinical impression", StatementCategory.TREATMENT_PLAN: "a treatment plan",
    StatementCategory.INVESTIGATION: "an investigation", StatementCategory.FOLLOW_UP: "a follow-up",
}


def uncertain_segment(segment: TranscriptSegment) -> bool:
    """A segment whose speaker the doctor has not confirmed: unknown / other, or identified automatically."""

    return segment.speaker in (Speaker.UNKNOWN, Speaker.OTHER) or segment.speaker_inferred


def important(statement: ExtractedStatement) -> bool:
    if statement.category in IMPORTANT or statement.medication is not None or statement.vital is not None:
        return True

    return has_negation(statement.text) or any(has_negation(ref.quote) for ref in statement.evidence)


def _cited(statement: ExtractedStatement, segments: Mapping[int, TranscriptSegment]) -> List[TranscriptSegment]:
    ids = sorted({sid for ref in statement.evidence for sid in ref.segment_ids})

    return [segments[i] for i in ids if i in segments]


def _clock(ms: Optional[int]) -> str:
    if ms is None:
        return "?"

    seconds = ms // 1000

    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _clip(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())

    return text if len(text) <= limit else text[: limit - 3] + "..."


def _where(segments: List[TranscriptSegment]) -> str:
    parts = [f"segment {s.id} at {_clock(s.start_ms)}" for s in segments[:3]]

    return ", ".join(parts) + (" and more" if len(segments) > 3 else "")


def _kind(statement: ExtractedStatement) -> str:
    if statement.category in _KIND:
        return _KIND[statement.category]

    return "a negated statement" if has_negation(statement.text) else "a clinical statement"


def review_items(issues: Iterable[StatementIssue], soap: SOAPNote, transcript: ProcessedTranscript) -> List[ValidationFlag]:
    """The review items of one draft: ONE blocking flag per uncertain segment (or group of segments), naming every clinically important statement
    that rests on it -- left out of the note, or kept marked unclear -- at most ``MAX_ITEMS``, in transcript order."""

    segments: Dict[int, TranscriptSegment] = {s.id: s for s in transcript.segments}
    groups: Dict[Tuple[int, ...], Dict[str, list]] = {}
    seen = set()

    def add(statement: ExtractedStatement, kept: bool, item_id: Optional[str] = None) -> None:
        mixed = turn_inside(statement.evidence, segments)
        uncertain = tuple(s.id for s in _cited(statement, segments) if uncertain_segment(s) or s.id in mixed)
        key = (statement.text, uncertain, kept)

        if not uncertain or key in seen:
            return

        seen.add(key)
        group = groups.setdefault(uncertain, {"left_out": [], "kept": [], "items": [], "mixed": set()})
        group["mixed"].update(i for i in uncertain if i in mixed)
        group["kept" if kept else "left_out"].append(f'"{_clip(statement.text, 90)}" ({_kind(statement)})')

        if item_id:
            group["items"].append(item_id)

    for issue in issues:
        statement = issue.statement

        if issue.action is Action.WITHHELD and statement is not None and issue.code in ATTRIBUTION_CODES and (
                important(statement) or turn_inside(statement.evidence, segments)):
            add(statement, kept=False)

    for item in soap.all_items():
        mixed = turn_inside(item.evidence, segments)                 # a line that may hold two voices: always the doctor's to check

        if (item.source_type is SourceType.UNCLEAR and important(item)) or mixed:
            add(item, kept=True, item_id=item.item_id)

    def listed(entries: List[str]) -> str:
        return "; ".join(entries[:4]) + (f"; and {len(entries) - 4} more" if len(entries) > 4 else "")

    flags: List[ValidationFlag] = []
    ordered = sorted(groups.items(), key=lambda entry: entry[0])
    rest = ordered[MAX_ITEMS - 1:] if len(ordered) > MAX_ITEMS else []
    ordered = ordered[: MAX_ITEMS - 1] if rest else ordered

    for n, (ids, group) in enumerate(ordered, start=1):
        voices = [i for i in ids if i not in group["mixed"]]
        parts = [f"Who said this? The voices did not identify the speaker of {_where([segments[i] for i in voices])} reliably."] if voices else []

        if group["mixed"]:
            where = _where([segments[i] for i in sorted(group["mixed"])])
            parts.append(f"{where[0].upper()}{where[1:]} holds a question and words after it: the speaker may change inside the line, so its label "
                         "is not relied on.")

        if group["left_out"]:
            parts.append("Not in the note: " + listed(group["left_out"]) + ".")

        if group["kept"]:
            parts.append(("In the note, marked for review: " if group["mixed"] and not voices else "In the note, marked unclear: ") + listed(group["kept"]) + ".")

        if group["mixed"] and not voices:
            parts.append("Listen to who said it: choosing one speaker for the whole line cannot split it, so correct the note if it is wrong, "
                         "then acknowledge it.")
        elif group["mixed"]:
            parts.append("Listen, then choose Doctor or Patient for the other line(s) to make the draft again (a line holding two voices cannot be "
                         "split that way: correct the note if needed), or acknowledge it to keep the draft as it is.")
        else:
            parts.append("Listen, then choose Doctor or Patient to make the draft again, or acknowledge it to keep the draft as it is.")
        flags.append(ValidationFlag(flag_id=f"{FLAG_PREFIX}{n:03d}", type=FlagType.SOURCE_ATTRIBUTION_UNCERTAIN, severity=FlagSeverity.BLOCKING,
                                    message=" ".join(parts)[:500], item_id=group["items"][0] if group["items"] else None, segment_ids=list(ids)[:20]))

    if rest:                                                     # never cut silently: one more item stands for all the others
        seqs = sorted({i for ids, _group in rest for i in ids})
        flags.append(ValidationFlag(
            flag_id=f"{FLAG_PREFIX}{MAX_ITEMS:03d}", type=FlagType.SOURCE_ATTRIBUTION_UNCERTAIN, severity=FlagSeverity.BLOCKING,
            message=(f"Who said these? {len(rest)} more uncertain segment(s) carry clinically important statements ({sum(len(g['left_out']) + len(g['kept']) for _i, g in rest)} "
                     f"in all), from segment {seqs[0]} on. Open the full transcript in Advanced review and check each of them before you approve.")[:500],
            segment_ids=seqs[:20]))

    return flags
