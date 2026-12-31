"""Clinical validator: the final, deterministic safety pass over a note.

No LLM. The validator re-checks the finished note against the original
transcript, so it also protects against later edits and against bugs upstream,
and it adds checks that look across items:

1. evidence_integrity      each AI item still quotes the transcript exactly
2. speaker_attribution     each AI item still passes the grounding rules
3. uncertain_items         items marked uncertain need a human look
4. asr_confidence          evidence spoken with low recognition confidence
5. allergy_conflict        a planned drug matching a documented allergy; and a segment naming a
                           documented allergen that nothing in the note rests on (a warning)
6. medication_consistency  repeated drugs, missing details
7. contradictions          same topic, opposite polarity (heuristic)
8. prompt_injection        transcript text that reads like an instruction

Severity policy: a failed re-verification or an allergy match BLOCKS approval
(the doctor must acknowledge it); everything else is a warning or info.

Check 5 also reads the free text of treatment-plan items and of planned
medications that have no structured drug name. The substance being matched
comes from the allergy record itself: a chart entry, or a word of the note's
own allergy statement after the frame and reaction words (allergic, rash, ...)
are dropped. It is the same normalised substring match as for structured
medications. A plan-text hit blocks approval, and is only a warning when the
matching allergy statement is itself a negation.

What it does NOT do (no clinical knowledge base is bundled): drug-class
allergies (penicillin vs amoxicillin), dose plausibility, drug interactions.
Those need a clinician-approved reference source and are listed as future work.
"""

from __future__ import annotations

import re
from typing import Iterable

from medscribe.core.evidence import contains_term, has_negation, normalize_text, records_allergy_only
from medscribe.core.grounding import Action, ground_statement
from medscribe.core.referral_drafter import states_referral
from medscribe.domain.consultation import ClinicalContext, ProcessedTranscript
from medscribe.domain.enums import (
    FlagSeverity,
    FlagType,
    SourceType,
    StatementCategory,
)
from medscribe.domain.extraction import MEDICATION_CATEGORIES
from medscribe.domain.soap import SOAPItem, SOAPNote
from medscribe.domain.validation import ValidationFlag, ValidationReport

# Policy default, not a measured value: tune it from real Hamsa confidence data.
DEFAULT_LOW_ASR_CONFIDENCE = 0.7

MIN_TERM_CHARS = 3
MIN_OVERLAP_TOKEN_CHARS = 4
MIN_OVERLAP_RATIO = 0.5

CHECKS = (
    "evidence_integrity",
    "speaker_attribution",
    "uncertain_items",
    "asr_confidence",
    "allergy_conflict",
    "medication_consistency",
    "contradictions",
    "prompt_injection",
)

_INJECTION_PHRASES = (
    r"ignore (?:all |any |the |your )?(?:previous|prior|above|earlier) (?:instructions?|prompts?)",
    r"disregard (?:all |any |the |your )?(?:previous|prior|above|earlier) (?:instructions?|prompts?)",
    r"system prompt",
    r"you are now ",
    r"new instructions",
)
_INJECTION_ARABIC = (
    "تجاهل التعليمات السابقة",
    "تجاهل كل التعليمات",
    "تعليمات النظام",
)
_INJECTION = re.compile(
    "|".join(
        list(_INJECTION_PHRASES)
        + [re.escape(normalize_text(p)) for p in _INJECTION_ARABIC]
    )
)

_WORD = re.compile(r"\w+")


def _clip(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


# Words that frame or describe an allergy statement without naming the substance.
# Language words only: this is NOT a drug list or a drug-class table.
_ALLERGY_FRAME_WORDS = frozenset(
    normalize_text(word)
    for word in (
        "allergic", "allergy", "allergies", "allergen", "allergens", "reaction",
        "reactions", "reacts", "reacted", "rash", "rashes", "hives", "itching",
        "itchy", "swelling", "swollen", "anaphylaxis", "causes", "caused",
        "causing", "cause", "gives", "gave", "known", "history", "patient",
        "reports", "reported", "report", "severe", "mild", "moderate", "with",
        "from", "that", "this", "have", "has", "had", "when", "taking", "taken",
        "after", "drug", "drugs", "medication", "medications", "medicine",
        "food", "foods", "breathing", "difficulty", "denies", "denied", "none",
        "never", "without", "ever",
    "\u062d\u0633\u0627\u0633\u064a\u0629",
    "\u062d\u0633\u0627\u0633\u064a\u0647",
    "\u062a\u062d\u0633\u0633",
    "\u0627\u0644\u062d\u0633\u0627\u0633\u064a\u0629",
    "\u0637\u0641\u062d",
    "\u062c\u0644\u062f\u064a",
    "\u062a\u0648\u0631\u0645",
    "\u0647\u0631\u0634",
    "\u062d\u0643\u0629",
    "\u062d\u0643\u0647",
    "\u0627\u0639\u0631\u0627\u0636",
    "\u0623\u0639\u0631\u0627\u0636",
    "\u062a\u0633\u0628\u0628",
    "\u064a\u0633\u0628\u0628",
    "\u062a\u0633\u0628\u0651\u0628",
    "\u0639\u0646\u062f\u064a",
    "\u0639\u0646\u062f\u0647",
    "\u0639\u0646\u062f\u0647\u0627",
    "\u0639\u0646\u062f\u064a\u0634",
    "\u0645\u0631\u064a\u0636",
    "\u0627\u0644\u0645\u0631\u064a\u0636",
    "\u062f\u0648\u0627\u0621",
    "\u0627\u062f\u0648\u064a\u0629",
    "\u0623\u062f\u0648\u064a\u0629",
    "\u0639\u0642\u0627\u0631",
    "\u0637\u0639\u0627\u0645",
    "\u0627\u0643\u0644",
    "\u0623\u0643\u0644",
    )
)

_ARABIC_ARTICLE = normalize_text("\u0627\u0644")


def _substance_terms(allergy_text: str) -> list[str]:
    """Words of an allergy record that can name the substance (not a class table)."""

    terms: list[str] = []

    for token in _WORD.findall(normalize_text(allergy_text)):
        if token.startswith(_ARABIC_ARTICLE) and len(token) - len(_ARABIC_ARTICLE) >= MIN_OVERLAP_TOKEN_CHARS:
            token = token[len(_ARABIC_ARTICLE):]

        if (
            len(token) < MIN_OVERLAP_TOKEN_CHARS
            or any(ch.isdigit() for ch in token)
            or token in _ALLERGY_FRAME_WORDS
            or has_negation(token)
            or token in terms
        ):
            continue

        terms.append(token)

    return terms


def _plan_text_allergy_match(
    item_text: str, allergy_statements: list[str], chart_entries: list[str]
) -> tuple[str, str] | None:
    """The (record text, matched term) that links a plan item to an allergy, or None.

    Records are tried note statements first, then the chart. A non-negated
    record wins over a negated one, so "not allergic to X" never hides a real
    allergy to X.
    """

    first_negated: tuple[str, str] | None = None

    for record in [*allergy_statements, *chart_entries]:
        if len(normalize_text(record)) < MIN_TERM_CHARS:
            continue

        hit: str | None = None

        if record in chart_entries and contains_term(record, item_text):
            hit = normalize_text(record)

        if hit is None:
            hit = next((t for t in _substance_terms(record) if contains_term(t, item_text)), None)

        if hit is None:
            continue

        if not has_negation(record):
            return record, hit

        first_negated = first_negated or (record, hit)

    return first_negated


def _segment_ids(item: SOAPItem) -> list[int]:
    return sorted({sid for ref in item.evidence for sid in ref.segment_ids})[:20]


def _content_tokens(text: str) -> set[str]:
    return {
        token
        for token in _WORD.findall(normalize_text(text))
        if len(token) >= MIN_OVERLAP_TOKEN_CHARS and not token.isdigit()
    }


# The possible-omission warnings (check 5b) are numbered apart from the other checks: flag ids are positional within a version, and a new
# warning must never take the id a BLOCKING flag had in an earlier version (a stale acknowledgement must stay stale).
OMISSION_FLAG_PREFIX = "flg_omit_"
REFERRAL_FLAG_PREFIX = "flg_ref_"
OMISSION_LIMIT = 5
_OMISSION_COVERING = frozenset({
    StatementCategory.ALLERGY, StatementCategory.CURRENT_MEDICATION, StatementCategory.PLANNED_MEDICATION, StatementCategory.TREATMENT_PLAN,
    StatementCategory.ASSESSMENT, StatementCategory.DIAGNOSIS, StatementCategory.CLINICAL_IMPRESSION, StatementCategory.FOLLOW_UP,
    StatementCategory.INVESTIGATION,
})
# Describing words of an allergy record that are not a substance (the omission check searches every segment with the record's words).
_OMISSION_NOISE = frozenset(normalize_text(word) for word in (
    "شديدة", "شديده", "شديد", "خفيفة", "خفيف", "بتعمل", "بيعمل", "تعمل", "يعمل", "عملت", "بيجيلي", "بيجيلى", "جالي", "طلع", "طلعلي", "كنت",
    "عندى", "زمان", "مرة", "مره", "اخدت", "أخدت", "خدت", "بتاع", "بتاعة", "واحد", "واحدة", "حاجة", "حاجه", "severe", "mild", "bad", "badly",
    "some", "very", "once", "time", "times", "years", "ago",
))


class _Collector:
    def __init__(self) -> None:
        self.flags: list[ValidationFlag] = []
        self._numbers: dict[str, int] = {}

    def add(
        self,
        flag_type: FlagType,
        severity: FlagSeverity,
        message: str,
        *,
        item_id: str | None = None,
        segment_ids: Iterable[int] = (),
        prefix: str = "flg_val_",
    ) -> None:
        self._numbers[prefix] = self._numbers.get(prefix, 0) + 1
        self.flags.append(
            ValidationFlag(
                flag_id=f"{prefix}{self._numbers[prefix]:03d}",
                type=flag_type,
                severity=severity,
                message=message[:500],
                item_id=item_id,
                segment_ids=list(segment_ids)[:20],
            )
        )


def validate_note(
    soap: SOAPNote,
    transcript: ProcessedTranscript,
    *,
    context: ClinicalContext | None = None,
    carried_flags: Iterable[ValidationFlag] = (),
    low_asr_confidence: float = DEFAULT_LOW_ASR_CONFIDENCE,
) -> ValidationReport:
    """Validate ``soap`` against ``transcript``.

    ``carried_flags`` (for example the assembler's) are kept first in the
    report; items they already flag, or that are already marked uncertain,
    are not flagged again for the same caution.
    """

    carried = list(carried_flags)
    already_flagged = {f.item_id for f in carried if f.item_id}
    segments = {segment.id: segment for segment in transcript.segments}
    items = soap.all_items()
    ai_items = [i for i in items if i.source_type is not SourceType.CLINICIAN_EDIT]
    out = _Collector()

    # 1 + 2. evidence and attribution -------------------------------------------
    for item in ai_items:
        exact = all(
            ref.segment_ids
            and all(
                sid in segments and ref.quote in segments[sid].text
                for sid in ref.segment_ids
            )
            for ref in item.evidence
        )

        if not exact:
            out.add(
                FlagType.EVIDENCE_NOT_FOUND,
                FlagSeverity.BLOCKING,
                "The evidence for this item does not match the transcript. "
                "Check it against the transcript before approving.",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
            )
            continue

        for issue in ground_statement(item, segments).issues:
            reason = issue.code.value.replace("_", " ")

            if issue.action is Action.WITHHELD:
                out.add(
                    issue.flag_type,
                    FlagSeverity.BLOCKING,
                    f"This item no longer passes verification: {reason}.",
                    item_id=item.item_id,
                    segment_ids=_segment_ids(item),
                )

            elif not item.uncertain and item.item_id not in already_flagged:
                # The item should carry a caution but does not (for example
                # speaker labels changed after assembly). Items that are
                # already marked uncertain or flagged are not flagged again.
                out.add(
                    issue.flag_type,
                    FlagSeverity.INFO
                    if issue.action is Action.REPAIRED
                    else FlagSeverity.WARNING,
                    f"This item needs a caution it does not carry yet: {reason}.",
                    item_id=item.item_id,
                    segment_ids=_segment_ids(item),
                )

    # 3. uncertain items --------------------------------------------------------------
    for item in ai_items:
        if item.uncertain and item.item_id not in already_flagged:
            # The model's own note often ends with a full stop already.
            note = (item.uncertainty_note or "").strip().rstrip(". ")

            out.add(
                FlagType.SOURCE_ATTRIBUTION_UNCERTAIN
                if item.source_type is SourceType.UNCLEAR
                else FlagType.UNCERTAIN_TRANSCRIPTION,
                FlagSeverity.WARNING,
                "Marked uncertain: "
                + (note or "please verify against the transcript")
                + ".",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
            )

    # 4. speech-recognition confidence ---------------------------------------------------
    for item in ai_items:
        scores = [
            segments[sid].asr_confidence
            for ref in item.evidence
            for sid in ref.segment_ids
            if sid in segments and segments[sid].asr_confidence is not None
        ]

        if scores and min(scores) < low_asr_confidence:
            out.add(
                FlagType.UNCERTAIN_TRANSCRIPTION,
                FlagSeverity.WARNING,
                f"Low speech-recognition confidence ({min(scores):.2f}) for the "
                "evidence of this item; please check it against the audio.",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
            )

    # 5. allergy conflicts -----------------------------------------------------------------
    allergy_texts = [i.text for i in soap.subjective.allergies]
    context_allergies = list(context.known_allergies) if context else []
    flagged_for_allergy: set[str] = set()

    for med in soap.plan.medications:
        name = med.medication.name if med.medication else None
        matched: str | None = None

        for text in allergy_texts:
            if name and len(normalize_text(name)) >= MIN_TERM_CHARS and contains_term(name, text):
                matched = text
                break

        if matched is None:
            for entry in context_allergies:
                if len(normalize_text(entry)) < MIN_TERM_CHARS:
                    continue

                if contains_term(entry, med.text) or (
                    name
                    and len(normalize_text(name)) >= MIN_TERM_CHARS
                    and contains_term(name, entry)
                ):
                    matched = entry
                    break

        if matched is None:
            continue

        negated = has_negation(matched)
        out.add(
            FlagType.MEDICATION_MISMATCH,
            FlagSeverity.WARNING if negated else FlagSeverity.BLOCKING,
            (
                "A documented allergy statement mentions this planned "
                f'medication but is worded as a negation ("{_clip(matched)}"); '
                "please confirm."
                if negated
                else "This planned medication matches a documented allergy "
                f'("{_clip(matched)}"). Confirm before approving.'
            ),
            item_id=med.item_id,
            segment_ids=_segment_ids(med),
        )
        flagged_for_allergy.add(med.item_id)

    # Free text: treatment-plan items and planned medications without a structured name.
    plan_text_items = [
        *soap.plan.treatment_plan,
        *(m for m in soap.plan.medications if m.medication is None),
    ]

    for item in plan_text_items:
        if item.item_id in flagged_for_allergy:
            continue

        found = _plan_text_allergy_match(item.text, allergy_texts, context_allergies)

        if found is None:
            continue

        record, term = found
        out.add(
            FlagType.MEDICATION_MISMATCH,
            FlagSeverity.WARNING if has_negation(record) else FlagSeverity.BLOCKING,
            (
                f'This plan item mentions "{_clip(term, 40)}", and an allergy statement '
                f'about it is worded as a negation ("{_clip(record)}"); please confirm.'
                if has_negation(record)
                else f'This plan item mentions "{_clip(term, 40)}", which matches a '
                f'documented allergy ("{_clip(record)}"). Confirm before approving.'
            ),
            item_id=item.item_id,
            segment_ids=_segment_ids(item),
        )
        flagged_for_allergy.add(item.item_id)

    # 5b. an allergy discussed but not in the note ------------------------------------------------
    # A segment that names the substance of a documented (not negated) allergy, and that no note item ABOUT medicines, allergies, the plan,
    # follow-up, investigations or the assessment rests on (nor any item that names that substance): a medication warning or a
    # contraindication may have been left out
    # (the 317 s consultation's "Augmentin contains amoxicillin, of the penicillin family, and you said you are allergic to it"). Flags of
    # the assembler or the generator never count as covering a segment (a summary of unconfirmed speakers lists segments, it covers none).
    # Words of the allergy record only, no drug-class table. A warning, at most OMISSION_LIMIT per note: the doctor checks; nothing is added.
    substances: list[str] = []

    for record in [*allergy_texts, *context_allergies]:
        if has_negation(record):
            continue

        for term in [*(_substance_terms(record)), *([normalize_text(record)] if record in context_allergies else [])]:
            if len(term) >= MIN_TERM_CHARS and term not in _OMISSION_NOISE and term not in substances:
                substances.append(term)

    omissions = 0

    for segment in transcript.segments if substances else ():
        hit = next((term for term in substances if contains_term(term, segment.text)), None)

        if hit is None or records_allergy_only(segment.text, hit):     # the allergy itself, restated or recorded: no warning there to lose
            continue

        citing = [item for item in items if any(segment.id in ref.segment_ids for ref in item.evidence)]

        if any(item.category in _OMISSION_COVERING or contains_term(hit, item.text) for item in citing):
            continue

        omissions += 1

        if omissions > OMISSION_LIMIT:
            break

        out.add(
            FlagType.MISSING_INFORMATION,
            FlagSeverity.WARNING,
            f'Segment {segment.id} ({segment.speaker.value}) mentions "{_clip(hit, 40)}", a documented allergy, but no medication, allergy, plan, '
            "follow-up or assessment item in this note rests on it. Check that no medication warning or contraindication said there was left out.",
            segment_ids=[segment.id],
            prefix=OMISSION_FLAG_PREFIX,
        )

    # 5c. a referral recorded as an investigation -----------------------------------------------
    # A referral filed under investigations is drafted by the Referral Agent all the same (medscribe.core.referral_drafter), but it is filed in
    # the wrong place. Nothing is moved: the doctor decides (the referral words and their rules are the agent's own: states_referral).
    for item in soap.plan.investigations:
        if states_referral(item.text):
            out.add(
                FlagType.MISSING_INFORMATION,
                FlagSeverity.WARNING,
                "This investigation reads as a referral to another doctor. The referral drafting reads it from here too, but a referral "
                "belongs in the treatment plan: if it is one, move it there (the test that doctor will do can stay here).",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
                prefix=REFERRAL_FLAG_PREFIX,
            )

    # 6. medication consistency ---------------------------------------------------------------
    groups: dict[str, list[SOAPItem]] = {}

    for med in soap.plan.medications:
        if med.medication is not None:
            groups.setdefault(normalize_text(med.medication.name), []).append(med)

    for name, group in groups.items():
        details = {
            tuple(
                normalize_text(value or "")
                for value in (
                    m.medication.dose,
                    m.medication.route,
                    m.medication.frequency,
                    m.medication.duration,
                )
            )
            for m in group
        }

        if len(group) > 1 and len(details) > 1:
            out.add(
                FlagType.MEDICATION_MISMATCH,
                FlagSeverity.WARNING,
                "The same medication appears more than once with different "
                "details. Check which one is correct.",
                item_id=group[-1].item_id,
                segment_ids=sorted({s for m in group for s in _segment_ids(m)})[:20],
            )

    for item in ai_items:
        if item.category not in MEDICATION_CATEGORIES:
            continue

        planned = item.category is StatementCategory.PLANNED_MEDICATION

        if item.medication is None:
            out.add(
                FlagType.MISSING_INFORMATION,
                FlagSeverity.WARNING if planned else FlagSeverity.INFO,
                "Medication details were not extracted in structured form, so "
                "the drug name and dose were not machine-checked. Please verify.",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
            )
        elif planned and not item.medication.dose:
            out.add(
                FlagType.MISSING_INFORMATION,
                FlagSeverity.INFO,
                "The dose of this planned medication is not stated.",
                item_id=item.item_id,
                segment_ids=_segment_ids(item),
            )

    # 7. contradictions (heuristic) ------------------------------------------------------------------
    sections = (soap.subjective, soap.objective, soap.assessment, soap.plan)

    for section in sections:
        section_items = section.all_items()

        for position, first in enumerate(section_items):
            for second in section_items[position + 1:]:
                if first.category is not second.category:
                    continue

                if has_negation(first.text) == has_negation(second.text):
                    continue

                a, b = _content_tokens(first.text), _content_tokens(second.text)
                shared = a & b

                if shared and len(shared) / min(len(a), len(b)) >= MIN_OVERLAP_RATIO:
                    out.add(
                        FlagType.CONTRADICTION,
                        FlagSeverity.WARNING,
                        "Two items on the same topic have opposite polarity "
                        "(one negated, one not). Check whether they conflict.",
                        item_id=second.item_id,
                        segment_ids=sorted(
                            set(_segment_ids(first)) | set(_segment_ids(second))
                        )[:20],
                    )

    # 8. prompt injection ------------------------------------------------------------------------------
    for segment in transcript.segments:
        if _INJECTION.search(normalize_text(segment.text)):
            out.add(
                FlagType.INJECTION_SUSPECTED,
                FlagSeverity.WARNING,
                "This part of the transcript reads like an instruction to the "
                "AI. It was treated as consultation text only; please review it.",
                segment_ids=[segment.id],
            )

    has_confidence = any(s.asr_confidence is not None for s in transcript.segments)
    checks = [
        name if name != "asr_confidence" or has_confidence else "asr_confidence_unavailable"
        for name in CHECKS
    ]

    return ValidationReport(flags=carried + out.flags, checks_run=checks)