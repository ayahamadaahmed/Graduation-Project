"""Why was each statement of a model's reply accepted or withheld?

The pipeline reports a withheld statement only as "malformed" or "quote not
found", which is right for a doctor but too little for the person tuning a
model. This module sends nothing: it takes the RAW reply text and explains it,
statement by statement, with the same schema and grounding rules the pipeline
uses. It names fields and rule codes, never statement text.

``extraction_prompts`` rebuilds the exact prompts the extractor sends (a test
pins them to the extractor's own), so an inspected reply is the reply the
pipeline would have received.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from medscribe.core.clinical_extractor import _parse, build_prompts
from medscribe.core.grounding import ground_statement
from medscribe.domain.consultation import ProcessedTranscript
from medscribe.domain.enums import OutputLanguage
from medscribe.domain.extraction import ExtractedStatement

ACCEPTED, KEPT_WITH_WARNING, WITHHELD, MALFORMED = "accepted", "kept with a warning", "withheld", "malformed"
HEAD_CHARS = 60


@dataclass(frozen=True)
class StatementDiagnosis:
    index: int
    outcome: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReplyDiagnosis:
    problem: str                                     # empty when the reply has the right overall shape
    starts_with: str
    statements: tuple[StatementDiagnosis, ...] = field(default=())

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}

        for item in self.statements:
            counts[item.outcome] = counts.get(item.outcome, 0) + 1

        return counts

    def reason_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}

        for item in self.statements:
            for reason in item.reasons:
                counts[reason] = counts.get(reason, 0) + 1

        return counts


def extraction_prompts(
    transcript: ProcessedTranscript, statement_language: OutputLanguage | None = None
) -> tuple[str, str]:
    """The system and user prompt exactly as ``ClinicalExtractor`` builds them.

    It calls the extractor's own ``build_prompts``, so the two cannot drift apart.
    """

    return build_prompts(transcript, statement_language)


def _schema_reasons(error: ValueError) -> tuple[str, ...]:
    """Field paths and rule names from a pydantic ``ValidationError`` (a ``ValueError``).

    The domain models hide the offending input in their errors, so no text is exposed.
    """

    found: list[str] = []

    for item in error.errors():  # type: ignore[attr-defined]
        place = ".".join(str(part) for part in item["loc"]) or "(statement)"
        reason = f"{place}: {item['type']}"

        if reason not in found:
            found.append(reason)

    return tuple(found)


def diagnose_reply(raw: str, transcript: ProcessedTranscript) -> ReplyDiagnosis:
    starts_with = " ".join(raw.strip().split())[:HEAD_CHARS]

    try:
        items, _concerns = _parse(raw)
    except json.JSONDecodeError:
        return ReplyDiagnosis("the reply is not valid JSON", starts_with)
    except (ValueError, TypeError) as error:
        return ReplyDiagnosis(f"the reply has the wrong overall shape ({error})", starts_with)

    segments = {segment.id: segment for segment in transcript.segments}
    results: list[StatementDiagnosis] = []

    for index, item in enumerate(items):
        try:
            statement = ExtractedStatement.model_validate(item)
        except ValueError as error:
            results.append(StatementDiagnosis(index, MALFORMED, _schema_reasons(error)))
            continue

        grounded = ground_statement(statement, segments)
        codes = tuple(issue.code.value for issue in grounded.issues)

        if grounded.statement is None:
            results.append(StatementDiagnosis(index, WITHHELD, codes))
        elif grounded.issues:
            results.append(StatementDiagnosis(index, KEPT_WITH_WARNING, codes))
        else:
            results.append(StatementDiagnosis(index, ACCEPTED))

    return ReplyDiagnosis("", starts_with, tuple(results))


def render_diagnosis(raw: str, diagnosis: ReplyDiagnosis, *, label: str) -> str:
    lines = [f"Raw reply from {label} (synthetic consultation):", raw.strip(), ""]

    if diagnosis.problem:
        lines += [f"Problem: {diagnosis.problem}.", f"The reply starts with: {diagnosis.starts_with!r}"]

        return "\n".join(lines)

    counts = diagnosis.counts()
    lines.append("Statements: " + (", ".join(f"{n} {name}" for name, n in sorted(counts.items())) or "none"))

    for item in diagnosis.statements:
        detail = "; ".join(item.reasons) if item.reasons else "no problem"
        lines.append(f"  #{item.index}: {item.outcome} - {detail}")

    reasons = diagnosis.reason_counts()

    if reasons:
        lines += ["", "Most common reasons:"]
        lines += [f"  {n} x {reason}" for reason, n in sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0]))[:8]]

    return "\n".join(lines)