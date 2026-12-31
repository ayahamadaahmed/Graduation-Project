"""Statement-level grounding: is each extracted statement supported?

``ground_statement`` checks ONE statement against the transcript segments it
cites and returns one of three outcomes:

* kept as is (possibly with its quote made exact),
* kept but marked uncertain / source downgraded to ``unclear``
  (``Action.DOWNGRADED`` or ``Action.REPAIRED``),
* withheld (``statement is None``, ``Action.WITHHELD``).

Nothing is guessed. The checks are:

1. evidence       - every cited segment exists and contains the quote
                    (tolerant to digit forms, diacritics, case; see
                    ``core.evidence``). The quote is rewritten to the exact
                    transcript text.
2. attribution    - the claimed source matches who actually spoke. Speaker
                    roles come only from the input (backend / doctor
                    confirmed); an unconfirmed speaker never becomes a
                    clinician.
3. numbers        - numbers, ratio order and units agree with the evidence
                    (statement text, dose, frequency, duration, vital value).
   frequency      - how often ("once", "twice", "three times", "every 8
                    hours") agrees with the evidence, as a typed fact tied to
                    the medicine, not as a bare number (see ``core.frequency``).
4. medication     - the drug name appears in the evidence wording.
5. polarity       - a statement may not flip the negation of its quote.
6. short answers  - "لأ" / "yes" is evidence only with the question it
                    answers (cited, or in the same line before it).

A line that holds a question AND words after it ("... الأزمة؟ آه") may hold
two voices: the speaker label of the words after the question is not relied
on (``turn_inside``). This never names a speaker from words; it only stops a
label from being trusted, so the doctor is asked to look.

Reason codes are PHI-free (no transcript text) and map to ``FlagType`` so the
validator and the review workflow can turn them into doctor-visible flags.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Mapping

from medscribe.core.evidence import (
    NumberIssue,
    Script,
    compare_numbers,
    contains_term,
    dominant_script,
    has_negation,
    locate_quote,
    negation_conflict,
    normalize_text,
    adherence_and_lapse,
    states_nonadherence,
    supports_nonadherence,
)
from medscribe.core.frequency import FrequencyIssue, compare_frequencies
from medscribe.domain.consultation import TranscriptSegment
from medscribe.domain.enums import (
    FlagType,
    SourceType,
    Speaker,
    StatementCategory,
)
from medscribe.domain.extraction import (
    MEDICATION_CATEGORIES,
    EvidenceRef,
    ExtractedStatement,
)

# Categories that may only come from what the clinician said.
DOCTOR_ONLY = frozenset(
    {
        StatementCategory.ASSESSMENT,
        StatementCategory.DIAGNOSIS,
        StatementCategory.CLINICAL_IMPRESSION,
        StatementCategory.TREATMENT_PLAN,
        StatementCategory.PLANNED_MEDICATION,
        StatementCategory.INVESTIGATION,
        StatementCategory.FOLLOW_UP,
    }
)

_UNVERIFIABLE_SPEAKERS = frozenset({Speaker.UNKNOWN, Speaker.OTHER})

# Automatic speaker resolution (medscribe.core.speaker_resolution): a speaker identified automatically (``speaker_inferred``) counts as the doctor
# for what the clinician states or observes only at this confidence or above (a voice label backed by the segment's own audio, or a clear acoustic
# match); below it, it is treated exactly as an unverified speaker. A supplied (clinician-confirmed) speaker is unaffected.
CLINICIAN_CONTENT_MIN = 0.85


def effective_speaker(segment: TranscriptSegment) -> Speaker:
    """The speaker grounding may rely on: an automatically identified speaker with a confidence below ``CLINICIAN_CONTENT_MIN`` is not relied on
    (UNKNOWN). The automatic draft only ever passes inferred speakers at or above it (``speaker_resolution.NOTE_MIN_CONFIDENCE``), so a stored
    note whose confidence was not kept (the SQL note store keeps the inferred flag only) grounds exactly as when it was made."""

    if segment.speaker_inferred and segment.speaker_confidence is not None and segment.speaker_confidence < CLINICIAN_CONTENT_MIN:
        return Speaker.UNKNOWN

    return segment.speaker
_MAX_NOTE_CHARS = 300


class Action(str, Enum):
    REPAIRED = "repaired"      # fixed in the safe direction (more cautious)
    DOWNGRADED = "downgraded"  # kept, marked uncertain (source may be unclear)
    WITHHELD = "withheld"      # not part of the extraction


class IssueCode(str, Enum):
    SCHEMA_INVALID = "schema_invalid"
    UNKNOWN_SEGMENT = "unknown_segment"
    QUOTE_NOT_FOUND = "quote_not_found"
    CATEGORY_SOURCE_MISMATCH = "category_source_mismatch"
    SPEAKER_CONFLICT = "speaker_conflict"
    SPEAKER_UNVERIFIED = "speaker_unverified"
    UNCERTAIN_NOT_FLAGGED = "uncertain_not_flagged"
    NUMBER_UNSUPPORTED = "number_unsupported"
    NUMBER_ORDER_MISMATCH = "number_order_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    UNIT_NOT_STATED = "unit_not_stated"
    FREQUENCY_MISMATCH = "frequency_mismatch"
    FREQUENCY_NOT_STATED = "frequency_not_stated"
    FREQUENCY_AMBIGUOUS = "frequency_ambiguous"
    MEDICATION_NAME_NOT_FOUND = "medication_name_not_found"
    MEDICATION_NAME_UNVERIFIABLE = "medication_name_unverifiable"
    NEGATION_CONFLICT = "negation_conflict"
    ANSWER_WITHOUT_QUESTION = "answer_without_question"
    MIXED_SEGMENT = "mixed_segment"
    ANSWER_UNCLEAR = "answer_unclear"
    REFILED_AS_HISTORY = "refiled_as_history"
    ANSWERED_QUESTION = "answered_question"


# Reasons a second LLM attempt could plausibly fix. Attribution, number and
# polarity problems are not retried: the model had the transcript and chose.
MODEL_FIXABLE = frozenset(
    {
        IssueCode.SCHEMA_INVALID,
        IssueCode.UNKNOWN_SEGMENT,
        IssueCode.QUOTE_NOT_FOUND,
    }
)

_FLAG_TYPE = {
    IssueCode.SCHEMA_INVALID: FlagType.SCHEMA_VIOLATION,
    IssueCode.UNKNOWN_SEGMENT: FlagType.EVIDENCE_NOT_FOUND,
    IssueCode.QUOTE_NOT_FOUND: FlagType.EVIDENCE_NOT_FOUND,
    IssueCode.CATEGORY_SOURCE_MISMATCH: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.SPEAKER_CONFLICT: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.SPEAKER_UNVERIFIED: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.UNCERTAIN_NOT_FLAGGED: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.NUMBER_UNSUPPORTED: FlagType.NUMBER_MISMATCH,
    IssueCode.NUMBER_ORDER_MISMATCH: FlagType.NUMBER_MISMATCH,
    IssueCode.UNIT_MISMATCH: FlagType.NUMBER_MISMATCH,
    IssueCode.UNIT_NOT_STATED: FlagType.NUMBER_MISMATCH,
    IssueCode.FREQUENCY_MISMATCH: FlagType.NUMBER_MISMATCH,
    IssueCode.FREQUENCY_NOT_STATED: FlagType.NUMBER_MISMATCH,
    IssueCode.FREQUENCY_AMBIGUOUS: FlagType.NUMBER_MISMATCH,
    IssueCode.MEDICATION_NAME_NOT_FOUND: FlagType.MEDICATION_MISMATCH,
    IssueCode.MEDICATION_NAME_UNVERIFIABLE: FlagType.MEDICATION_MISMATCH,
    IssueCode.NEGATION_CONFLICT: FlagType.CONTRADICTION,
    IssueCode.ANSWER_WITHOUT_QUESTION: FlagType.UNSUPPORTED_STATEMENT,
    IssueCode.MIXED_SEGMENT: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.ANSWER_UNCLEAR: FlagType.UNSUPPORTED_STATEMENT,
    IssueCode.REFILED_AS_HISTORY: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
    IssueCode.ANSWERED_QUESTION: FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
}

_NUMBER_CODES = {
    NumberIssue.UNSUPPORTED_NUMBER: (IssueCode.NUMBER_UNSUPPORTED, Action.WITHHELD),
    NumberIssue.ORDER_MISMATCH: (IssueCode.NUMBER_ORDER_MISMATCH, Action.WITHHELD),
    NumberIssue.UNIT_MISMATCH: (IssueCode.UNIT_MISMATCH, Action.WITHHELD),
    NumberIssue.UNIT_NOT_IN_EVIDENCE: (IssueCode.UNIT_NOT_STATED, Action.DOWNGRADED),
}

_FREQUENCY_CODES = {
    FrequencyIssue.MISMATCH: (IssueCode.FREQUENCY_MISMATCH, Action.WITHHELD),
    FrequencyIssue.NOT_STATED: (IssueCode.FREQUENCY_NOT_STATED, Action.DOWNGRADED),
    FrequencyIssue.AMBIGUOUS: (IssueCode.FREQUENCY_AMBIGUOUS, Action.DOWNGRADED),
}

_NOTES = {
    IssueCode.SPEAKER_UNVERIFIED: "Speaker role not confirmed",
    IssueCode.UNCERTAIN_NOT_FLAGGED: "Source unclear",
    IssueCode.UNIT_NOT_STATED: "Unit not stated in the transcript",
    IssueCode.FREQUENCY_NOT_STATED: "How often is not fully stated in the transcript",
    IssueCode.FREQUENCY_AMBIGUOUS: "The transcript gives more than one frequency",
    IssueCode.MEDICATION_NAME_UNVERIFIABLE: (
        "Drug name could not be matched to the transcript wording"
    ),
    IssueCode.ANSWER_WITHOUT_QUESTION: "Rests on a short answer; the question it answers is not cited",
    IssueCode.MIXED_SEGMENT: "Part of the evidence follows a question in the same line; who said it is not confirmed",
    IssueCode.ANSWER_UNCLEAR: "Rests on an answer that does not clearly say yes or no",
}

# A short answer ("لأ الحمد لله", "آه", "yes") says nothing by itself: what it answers is in the other person's question. A cited QUESTION of
# the other person, followed by the cited answer, is CONTEXT: it may carry the subject (the drug, the condition asked about) but it is not the
# source of the statement, and the polarity is read from the answer alone ("diabetes?" + "لأ" never supports "has diabetes").
_WORD = re.compile(r"\w+")
_QUESTION_MARKS = ("?", "\u061f", "\uff1f")
_ANSWER_REACH = 3              # the answer comes at most this many segments after the question
_SHORT_ANSWER_WORDS = frozenset(
    normalize_text(word)
    for word in (
        "لا", "لأ", "لاء", "لاا", "اه", "آه", "أه", "ايوه", "أيوه", "ايوة", "أيوة", "ايوا", "أيوا", "نعم", "أكيد", "اكيد", "طبعا", "طبعًا", "تمام",
        "الحمد", "لله", "والله", "بصراحة", "بصراحه", "يا", "دكتور", "مفيش", "ابدا", "أبدا", "خالص",
        "yes", "no", "yeah", "yep", "nope", "sure", "right", "ok", "okay", "not", "really", "doctor", "never",
    )
)
_SHORT_ANSWER_MAX_TOKENS = 4
_CLEAR_ANSWER_WORDS = frozenset(
    normalize_text(word)
    for word in ("لا", "لأ", "لاء", "لاا", "اه", "آه", "أه", "ايوه", "أيوه", "ايوة", "أيوة", "ايوا", "أيوا", "نعم", "مفيش", "ابدا", "أبدا",
                 "yes", "no", "yeah", "yep", "nope", "never", "not")
)
# words that never make an answer "about" the statement (the stem overlap that lets a non-bare answer use its question as context)
_FILLER_STEMS = frozenset(normalize_text(word) for word in (
    "day", "days", "daily", "week", "weekly", "time", "times", "have", "has", "take", "takes", "the", "and", "with", "history", "yes", "not",
    "يوم", "يوميا", "اسبوع", "مرة", "عند", "عندك", "عندي", "كان", "كنت", "بس", "انا", "انت", "ده", "دي", "اللي", "على", "من", "في", "لما",
))
# a question that only asks for agreement with what the doctor just said ("..., okay?", "..., تمام؟", "do you understand?"): not a question
# about the patient's history, so never context for one
_TAG_WORDS = frozenset(normalize_text(word) for word in (
    "okay", "ok", "alright", "understand", "understood", "clear", "تمام", "ماشي", "فاهم", "فاهمني", "فاهمه", "مفهوم", "واضح", "اتفقنا", "كده",
))
_INTERJECTIONS = frozenset(normalize_text(word) for word in ("إيه", "ايه", "ها", "هاه", "هه", "what", "huh", "sorry", "pardon", "نعم", "أفندم", "افندم"))
_OR_NOT = re.compile(r"(?:\s*[،,]?\s*(?:و?لا\s+(?:لأ|لا|لاء)|او\s+لا|أو\s+لا|or\s+not))\s*[?\u061f\uff1f]", re.IGNORECASE)
_NO_WORDS = frozenset(normalize_text(word) for word in ("لا", "لأ", "لاء", "لاا", "مفيش", "ابدا", "أبدا", "no", "nope", "never", "not"))
_PREFIXES = tuple(normalize_text(p) for p in ("وبال", "بال", "وال", "فال", "لل", "ال", "و", "ب", "ف", "ل"))
_SUFFIXES = tuple(normalize_text(p) for p in ("ي", "ه", "ة"))


_CLAUSE_END = re.compile(r"[.!;,\u060c\u061b?\u061f\uff1f]")


def question_clause(text: str) -> str:
    """The clause that ends a line with a question mark ("Okay, no fever. Do you smoke?" -> "Do you smoke?"), with a trailing "or not" taken
    off ("عندك سكر ولا لأ؟" asks, it does not deny); "" when the line does not end with a question."""

    text = _OR_NOT.sub("?", text.rstrip())

    if not text.endswith(_QUESTION_MARKS):
        return ""

    ends = [m.end() for m in _CLAUSE_END.finditer(text[:-1])]

    return text[ends[-1] if ends else 0:].strip()


def _after_question(text: str) -> int | None:
    """Where the words after the FIRST question in a line begin (a question mark with words after it), or None. A lone interjection at the
    start of the line ("إيه؟ آه عندي حساسية", "what? ...") is not a question to someone else."""

    for position, char in enumerate(text):
        if char not in _QUESTION_MARKS or not _WORD.search(text[position + 1:]):
            continue

        before = _WORD.findall(normalize_text(text[:position]))

        if len(before) == 1 and before[0] in _INTERJECTIONS:
            continue

        return position + 1

    return None


def turn_inside(evidence: Iterable[EvidenceRef], segments: Mapping[int, TranscriptSegment]) -> set[int]:
    """Ids of the cited segments whose quote reaches into words AFTER a question in the same line ("... الأزمة؟ آه", "... ينفع؟ لا ما
    تاخدوش"). Speech recognition often joins a question and its answer into one line, and a line has one speaker label: the label of those words
    is not relied on. The words are never used to say WHO spoke them; only that the label may be wrong, so the doctor is asked to look."""

    found: set[int] = set()

    for ref in evidence:
        for segment_id in ref.segment_ids:
            segment = segments.get(segment_id)

            if segment is None:
                continue

            tail = _after_question(segment.text)

            if tail is None:
                continue

            position = segment.text.rfind(ref.quote)                 # the LAST occurrence: a quote that is also after the question counts there

            if position < 0:
                match = locate_quote(ref.quote, segment.text)
                position, end = (match.start, match.end) if match is not None else (-1, -1)
            else:
                end = position + len(ref.quote)

            if position >= 0 and _WORD.search(segment.text[max(position, tail):end]):
                found.add(segment_id)

    return found


def _stems(text: str) -> set[str]:
    """Rough word stems for a content overlap: Arabic prefixes (و ب ف ل ال) and a final ي / ه / ة dropped; numbers kept; short words ignored."""

    stems: set[str] = set()

    for token in _WORD.findall(normalize_text(text)):
        if token.isdigit():
            stems.add(token)
            continue

        forms = {token, *(token[len(p):] for p in _PREFIXES if token.startswith(p))}
        forms |= {form[:-1] for form in forms if form[-1:] in _SUFFIXES}
        stems |= {form for form in forms if len(form) >= 3 and form not in _FILLER_STEMS}

    return stems


def _question_context(
    statement: ExtractedStatement, refs: list[EvidenceRef], matched: list[TranscriptSegment], segments: Mapping[int, TranscriptSegment], mixed: set[int],
) -> set[int]:
    """Ids of the cited segments that are only the QUESTION a patient-reported statement answers. Narrow on purpose (independent review):

    * only for what the PATIENT reports (never the clinician's content: an exam, a vital sign, a plan or an assessment never rests on a question);
    * the question is a doctor's line (a confirmed or reliably identified doctor, never an unknown speaker), ending in a question and not mixed;
    * the cited answer is the patient's NEXT turn (only unlabelled lines in between), at most _ANSWER_REACH lines later;
    * the answer is a short answer ("لأ", "آه", "yes") or shares words with the statement ("4 مرات", "بيدخن", "تراب"), or states the lapse of a
      non-adherence claim: the question may name the subject, never supply content the answer does not give.
    """

    if statement.source_type is not SourceType.PATIENT_REPORTED or statement.category in DOCTOR_ONLY:
        return set()

    claim = _stems(statement.text)
    quotes: dict[int, list[str]] = {}

    for ref in refs:
        for segment_id in ref.segment_ids:
            quotes.setdefault(segment_id, []).append(ref.quote)

    def answers(segment_id: int) -> bool:
        said = quotes.get(segment_id, [])

        return bool(said) and all(
            _bare_answer(quote) or claim & _stems(quote) or (states_nonadherence(statement.text) and supports_nonadherence(quote)) for quote in said)

    def asks(question: TranscriptSegment) -> bool:
        # the question itself (the last clause, ending the line with ?/؟) must be ABOUT the statement: "So this is asthma, right?" asks
        # nothing ("right?"), "Do you have diabetes?" is not about asthma, and a tag ("..., okay?", "تمام؟") is never a question about history
        clause = question_clause(question.text)
        words = _WORD.findall(normalize_text(clause))

        return bool(clause) and bool(words) and words[-1] not in _TAG_WORDS

    context: set[int] = set()

    for question in matched:
        if question.id in mixed or effective_speaker(question) is not Speaker.DOCTOR or not asks(question):
            continue

        for later in range(question.id + 1, question.id + _ANSWER_REACH + 1):
            segment = segments.get(later)

            if segment is None or effective_speaker(segment) is Speaker.UNKNOWN and later not in quotes:
                continue                                             # an unlabelled filler ("طيب") in between

            if effective_speaker(segment) is Speaker.PATIENT and later in quotes and later not in mixed and answers(later):
                context.add(question.id)

            break                                                    # only the next turn answers the question

    return context


_REFILE_AS_HISTORY = frozenset({StatementCategory.OTHER_OBSERVATION, StatementCategory.EXAM_FINDING})


def _nonadherence_answered(asked: str, answered: str, bare: bool) -> bool:
    """Does a question and its answer state a lapse in use? The answer itself states it ("ساعات بنسى"), or a plain question answered in one
    word: regular use answered "no" ("بتستخدمه بانتظام؟" + "لأ"), or a lapse answered "yes" ("بتنساه؟" + "آه"). A negative question
    ("مش بتنساه؟") is never decided by one word; a trailing "or not" ("ولا لأ؟") is taken off first: it asks, it does not deny."""

    if supports_nonadherence(answered):
        return True

    if not bare or has_negation(asked):
        return False

    words = set(_WORD.findall(normalize_text(answered)))
    said_no, said_yes = bool(words & _NO_WORDS), bool(words & (_CLEAR_ANSWER_WORDS - _NO_WORDS))

    if said_no == said_yes:
        return False

    regular, lapse = adherence_and_lapse(asked)

    return (regular and said_no and not lapse) or (lapse and said_yes and not regular)


def _bare_answer(quote: str) -> bool:
    tokens = _WORD.findall(normalize_text(quote))

    return 0 < len(tokens) <= _SHORT_ANSWER_MAX_TOKENS and all(token in _SHORT_ANSWER_WORDS for token in tokens)



@dataclass(frozen=True)
class GroundingIssue:
    code: IssueCode
    action: Action
    flag_type: FlagType


@dataclass(frozen=True)
class StatementIssue:
    """A grounding decision about the ``index``-th statement the LLM returned.

    Carries no transcript text. ``statement`` is the model's original
    statement for withheld items (so a reviewer can see what was dropped);
    it is ``None`` when the item did not even pass schema validation.
    """

    index: int
    code: IssueCode
    action: Action
    flag_type: FlagType
    statement: ExtractedStatement | None = field(default=None, repr=False)


@dataclass(frozen=True)
class GroundingResult:
    statement: ExtractedStatement | None  # None = withheld
    issues: tuple[GroundingIssue, ...]


def _issue(code: IssueCode, action: Action) -> GroundingIssue:
    return GroundingIssue(code=code, action=action, flag_type=_FLAG_TYPE[code])


def _resolve_refs(
    statement: ExtractedStatement,
    segments: Mapping[int, TranscriptSegment],
) -> tuple[list[EvidenceRef], list[TranscriptSegment]] | IssueCode:
    """Exact quotes and the segments that really contain them."""

    refs: list[EvidenceRef] = []
    matched: dict[int, TranscriptSegment] = {}

    for ref in statement.evidence:

        if any(segment_id not in segments for segment_id in ref.segment_ids):
            return IssueCode.UNKNOWN_SEGMENT

        canonical: str | None = None
        kept: list[int] = []

        for segment_id in ref.segment_ids:
            text = segments[segment_id].text

            if canonical is None:
                found = locate_quote(ref.quote, text)

                if found is None:
                    continue

                canonical = found.text
                kept.append(segment_id)

            elif canonical in text:
                kept.append(segment_id)

        if canonical is None:
            return IssueCode.QUOTE_NOT_FOUND

        refs.append(EvidenceRef(segment_ids=kept, quote=canonical))

        for segment_id in kept:
            matched[segment_id] = segments[segment_id]

    return refs, [matched[key] for key in sorted(matched)]


def _has_script(text: str, script: Script) -> bool:
    return dominant_script(text) in (script, Script.MIXED)


def ground_statement(
    statement: ExtractedStatement,
    segments: Mapping[int, TranscriptSegment],
) -> GroundingResult:
    """Ground one statement. Never raises for bad model output."""

    issues: list[GroundingIssue] = []

    def withhold(code: IssueCode) -> None:
        issues.append(_issue(code, Action.WITHHELD))

    # 1. evidence ----------------------------------------------------------
    resolved = _resolve_refs(statement, segments)

    if isinstance(resolved, IssueCode):
        withhold(resolved)
        return GroundingResult(None, tuple(issues))

    refs, matched = resolved

    source = statement.source_type
    uncertain = statement.uncertain
    notes: list[str] = []

    def downgrade(code: IssueCode, *, to_unclear: bool = False) -> None:
        nonlocal source, uncertain
        issues.append(_issue(code, Action.DOWNGRADED))
        uncertain = True
        note = _NOTES.get(code)

        if note and note not in notes:
            notes.append(note)

        if to_unclear:
            source = SourceType.UNCLEAR

    # 2. attribution -------------------------------------------------------
    # (question context: see _question_context; a question whose own clause shares no word with the statement -- "Do you have diabetes?" for
    #  "asthma", or another language: "diabetes?" for "سكري" -- is only WEAK context: never a conflict, but the statement is marked uncertain
    #  and its numbers, frequency and drug name must be in the answer)
    answer_role = (Speaker.PATIENT if source is SourceType.PATIENT_REPORTED
                   else Speaker.DOCTOR if source in (SourceType.CLINICIAN_OBSERVED, SourceType.CLINICIAN_STATED) else None)
    mixed = turn_inside(refs, segments)
    context = _question_context(statement, refs, matched, segments, mixed)
    answers = [segment for segment in matched if segment.id not in context]
    claim_stems = _stems(statement.text)
    weak = {i for i in context if not claim_stems & _stems(question_clause(segments[i].text))}
    answer_quotes = [ref.quote for ref in refs if not set(ref.segment_ids) <= context]
    steady = [segment for segment in answers if segment.id not in mixed]
    # a line that may hold two voices never CONTRADICTS the source (the words after the question may be the other person's), and it confirms
    # it only as far as its label agrees: then the statement keeps its source but is marked for review (MIXED_SEGMENT, below). A label that
    # disagrees leaves the speaker unverified: an assessment, a plan or a prescription is then not put in the note as the clinician's.
    if steady:
        speakers = {effective_speaker(segment) for segment in steady}
    else:
        labels = {effective_speaker(segment) for segment in answers}
        speakers = labels if labels == {answer_role} else {Speaker.UNKNOWN}
    category = statement.category

    if category in DOCTOR_ONLY and source is not SourceType.CLINICIAN_STATED:
        withhold(IssueCode.CATEGORY_SOURCE_MISMATCH)

    elif source is SourceType.PATIENT_REPORTED:
        if speakers == {Speaker.PATIENT}:
            pass
        elif Speaker.DOCTOR in speakers:
            withhold(IssueCode.SPEAKER_CONFLICT)
        else:
            downgrade(IssueCode.SPEAKER_UNVERIFIED, to_unclear=True)

    elif source in (SourceType.CLINICIAN_OBSERVED, SourceType.CLINICIAN_STATED):
        if speakers == {Speaker.DOCTOR}:
            pass
        elif Speaker.PATIENT in speakers:
            withhold(IssueCode.SPEAKER_CONFLICT)
        elif category in DOCTOR_ONLY or source is SourceType.CLINICIAN_OBSERVED:
            # an examination finding or a measured sign is only ever the clinician's observation: from a speaker nobody verified it is not put
            # in the note as one (it becomes a review item instead: medscribe.core.attribution_review)
            withhold(IssueCode.SPEAKER_UNVERIFIED)
        else:
            downgrade(IssueCode.SPEAKER_UNVERIFIED, to_unclear=True)

    elif source is SourceType.UNCLEAR and not uncertain:
        issues.append(_issue(IssueCode.UNCERTAIN_NOT_FLAGGED, Action.REPAIRED))
        uncertain = True
        notes.append(_NOTES[IssueCode.UNCERTAIN_NOT_FLAGGED])

    if mixed & {segment.id for segment in answers} and not any(issue.action is Action.WITHHELD for issue in issues):
        downgrade(IssueCode.MIXED_SEGMENT)

    # 3. numbers and units -------------------------------------------------
    bare = bool(answer_quotes) and all(_bare_answer(quote) for quote in answer_quotes)
    # a question only names the subject of a ONE-WORD answer ("4 مرات?" is not asked of "آه"): when the answer says something itself, the
    # numbers, the frequency and the drug name must be in the answer ("metformin daily?" + "I take aspirin daily" never gives metformin)
    evidence_texts = [segment.text for segment in (matched if (bare and not weak) or not context else answers)]
    claim_texts = [statement.text]

    if statement.medication is not None:
        claim_texts.extend(
            value
            for value in (
                statement.medication.dose,
                statement.medication.frequency,
                statement.medication.duration,
            )
            if value
        )

    if statement.vital is not None:
        claim_texts.append(
            f"{statement.vital.value} {statement.vital.unit or ''}".strip()
        )

    for number_issue in sorted(
        compare_numbers(claim_texts, evidence_texts), key=lambda i: i.value
    ):
        code, action = _NUMBER_CODES[number_issue]
        is_medication = (
            category in MEDICATION_CATEGORIES or statement.medication is not None
        )

        if action is Action.WITHHELD:
            issue = GroundingIssue(
                code=code,
                action=action,
                flag_type=(
                    FlagType.MEDICATION_MISMATCH
                    if is_medication
                    else _FLAG_TYPE[code]
                ),
            )
            issues.append(issue)
        else:
            downgrade(code)

    # 3b. how often ----------------------------------------------------------
    is_medication = category in MEDICATION_CATEGORIES or statement.medication is not None
    frequency_claims = [statement.text]

    if statement.medication is not None and statement.medication.frequency:
        frequency_claims.append(statement.medication.frequency)

    already_withheld = any(issue.action is Action.WITHHELD for issue in issues)

    for frequency_issue in sorted(
        compare_frequencies(
            frequency_claims,
            evidence_texts,
            medication=statement.medication.name if statement.medication else None,
        ),
        key=lambda i: i.value,
    ):
        code, action = _FREQUENCY_CODES[frequency_issue]

        if action is Action.WITHHELD:
            # A number or unit problem already withholds the statement; the
            # doctor does not need a second flag for the same line.
            if not already_withheld:
                issues.append(
                    GroundingIssue(
                        code=code,
                        action=action,
                        flag_type=(
                            FlagType.MEDICATION_MISMATCH
                            if is_medication
                            else _FLAG_TYPE[code]
                        ),
                    )
                )
        else:
            downgrade(code)

    # 4. medication name ---------------------------------------------------
    if statement.medication is not None:
        name = statement.medication.name
        joined = "\n".join(evidence_texts)

        if not contains_term(name, joined):
            name_script = dominant_script(name)

            if name_script in (Script.LATIN, Script.ARABIC) and not _has_script(
                joined, name_script
            ):
                downgrade(IssueCode.MEDICATION_NAME_UNVERIFIABLE)
            else:
                withhold(IssueCode.MEDICATION_NAME_NOT_FOUND)

    # 5. polarity. With a question as context, the WHOLE question line is read (quoting part of "مفيش سكر عندك؟" never drops its negation):
    #    of the question and answer together ("No diabetes, right?" + "Right." is a denial) and of the answer alone ("diabetes?" + "لأ" never
    #    supports "has diabetes"); a negative question answered in one word must give a negated statement, "مفيش سكر؟" + "لأ" is never accepted;
    #    an answer that says neither yes nor no ("الحمد لله" alone) decides nothing. Any doubt withholds.
    asked = ". ".join(question_clause(segments[i].text) for i in sorted(context))   # the question itself, whole, never a partial quote
    line = ". ".join(_OR_NOT.sub("?", segments[i].text) for i in sorted(context))
    every = ". ".join([asked, *answer_quotes]) if context else ". ".join(ref.quote for ref in refs)
    answered = ". ".join(answer_quotes)
    clear = any(set(_WORD.findall(normalize_text(quote))) & _CLEAR_ANSWER_WORDS for quote in answer_quotes)

    if context and states_nonadherence(statement.text):
        if not _nonadherence_answered(asked, answered, bare) or (bare and not has_negation(asked) and has_negation(line)):
            withhold(IssueCode.NEGATION_CONFLICT)
    elif negation_conflict(statement.text, every) or (
            context and not (bare and has_negation(asked)) and negation_conflict(statement.text, answered)):
        withhold(IssueCode.NEGATION_CONFLICT)
    elif context and bare and not clear:
        withhold(IssueCode.ANSWER_UNCLEAR)
    elif context and bare and has_negation(asked) and (has_negation(answered) or not has_negation(statement.text)):
        withhold(IssueCode.NEGATION_CONFLICT)
    elif context and bare and has_negation(asked):
        downgrade(IssueCode.ANSWER_UNCLEAR)                       # "You don't smoke?" + "Yes.": agreement with a negative question is easy to misread
    elif context and bare and not has_negation(asked) and has_negation(line):
        withhold(IssueCode.NEGATION_CONFLICT)                     # "No chest pain, right?" + "Yes": what the "yes" confirms is unclear

    # 6. a short answer needs its question; an answer read with its question is reported ------------------
    if bare and not context and not mixed:
        downgrade(IssueCode.ANSWER_WITHOUT_QUESTION)

    if weak:
        downgrade(IssueCode.ANSWER_WITHOUT_QUESTION)              # the cited question is not shown to be the one answered
    elif context and not any(issue.action is Action.WITHHELD for issue in issues):
        issues.append(_issue(IssueCode.ANSWERED_QUESTION, Action.REPAIRED))

    # 7. what the patient said, filed as an observation ------------------------
    # The objective section holds what the clinician observes; a statement the MODEL filed as an examination finding or an observation that
    # rests only on the patient's own lines (confirmed patient, no question, no mixed line) is the patient's history: it is filed there, its
    # source unchanged, and the repair is reported. A measured value or a medicine is never moved.
    if (statement.category in _REFILE_AS_HISTORY and source is SourceType.PATIENT_REPORTED and statement.vital is None
            and statement.medication is None and not context and not mixed and matched
            and all(effective_speaker(segment) is Speaker.PATIENT and not any(m in segment.text for m in _QUESTION_MARKS) for segment in matched)):
        issues.append(_issue(IssueCode.REFILED_AS_HISTORY, Action.REPAIRED))
        refiled = True
    else:
        refiled = False

    if any(issue.action is Action.WITHHELD for issue in issues):
        return GroundingResult(None, tuple(issues))

    update: dict = {"evidence": refs}

    if refiled:
        update["category"] = StatementCategory.HPI

    if source is not statement.source_type:
        update["source_type"] = source

    if uncertain is not statement.uncertain:
        update["uncertain"] = True

    if notes:
        combined = "; ".join(
            ([statement.uncertainty_note] if statement.uncertainty_note else [])
            + notes
        )
        update["uncertainty_note"] = combined[:_MAX_NOTE_CHARS]

    return GroundingResult(statement.model_copy(update=update), tuple(issues))