"""How often: frequency read from text and compared as a typed fact.

Why this module exists
----------------------
``core.evidence.compare_numbers`` compares bare numbers. For a frequency that is
not enough, in two ways:

* "once" and "مرة" are not numbers, so "twice daily" turned into "once daily"
  was not noticed.
* "three" in "once daily for three days" is a number that is in the evidence, so
  "three times daily" looked supported, although the three belongs to the
  duration.

Here a frequency is read as a fact (a count and a period, or an interval) and
only another frequency can support it. The check is additive: it runs next to
``compare_numbers`` and can only add findings.

Which medicine does a frequency belong to?
------------------------------------------
When the evidence mentions the claim's medicine, the frequency must be the one
said in the same clause as the medicine (clauses end at . ; ! ? , and at "and",
"but", "then", "و", "ثم" ...), or, when that clause says none, in the next clause
if that clause names no dose of its own ("metformin 500 mg, twice daily").
"metformin twice daily and aspirin once daily" therefore gives metformin
"twice" and aspirin "once". A frequency that only another medicine has does
not support the claim.

Limits (stated, not hidden)
---------------------------
* An approximate count said with both ends is read as a range: "4 to 5 times", "4-5 times", "4 أو 5 مرات", "4 إلى 5 مرات", "أربع
  خمس مرات", and a count corrected upwards in passing, "4 مرات ويمكن 5" / "4 times, maybe 5". A range is supported only by the same
  range; a single count inside the evidence's range is "not stated" (more exact than what was said); anything else is a mismatch.
  Interval ranges ("every 6 to 8 hours") and free wording ("in the morning and at
  night", "when needed") are not read. A claim that has a frequency this module
  reads and an evidence this module cannot read is reported as a mismatch, the
  safe direction.
* "once daily" and "every 24 hours", or "three times daily" and "every 8
  hours", are different representations and are treated as different.
* Drug names are matched by their first word. When the evidence names the
  medicine but gives it no frequency of its own, a claim that matches a
  frequency elsewhere is kept but marked uncertain (``AMBIGUOUS``) unless that
  frequency stands alone in a clause without a dose ("Twice daily, that is how
  I take metformin"). The same holds when several different frequencies are
  given and none can be tied to the medicine.
* Clause splitting is lexical. A medicine that is joined to a preceding word
  without a space ("وأسبرين") is not seen as the start of a new clause.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Sequence

# The tokeniser and the number readers are shared with ``core.evidence`` so that
# digits, Arabic-Indic digits and number words mean the same here.
from medscribe.core.evidence import (
    _DUALS,
    _TOKEN,
    _UNITS,
    _read_word_number,
    _split_waw,
    normalize_text,
)

_FREQUENCY_TOKEN = re.compile(_TOKEN.pattern + r"|[.;!?,،؛؟]")

_SENTENCE_END = frozenset({".", ";", "!", "?", "؛", "؟"})
_CLAUSE_BREAK = frozenset(
    {",", "،"}
    | {
        normalize_text(word)
        for word in ("and", "but", "then", "plus", "also", "or", "و", "ثم", "او", "بس", "لكن", "كمان")
    }
)

_TIMES_WORDS = frozenset(
    {normalize_text(word) for word in ("times", "time", "مرات", "مرة", "مره")}
)

_ONE_WORDS = frozenset({normalize_text(word) for word in ("واحدة", "واحده", "واحد")})

_ABBREVIATIONS = {"bid": 2, "tid": 3, "qid": 4, "qd": 1}

_PERIOD_ADVERBS = {
    normalize_text(word): period
    for word, period in (
        ("daily", "day"), ("everyday", "day"), ("nightly", "day"),
        ("weekly", "week"), ("monthly", "month"), ("hourly", "hour"),
        ("يوميا", "day"), ("يومي", "day"), ("باليوم", "day"),
        ("اسبوعيا", "week"), ("بالاسبوع", "week"),
        ("شهريا", "month"), ("بالشهر", "month"),
    )
}

_PERIOD_NOUNS = {
    normalize_text(word): period
    for word, period in (
        ("day", "day"), ("يوم", "day"), ("اليوم", "day"),
        ("week", "week"), ("اسبوع", "week"), ("الاسبوع", "week"),
        ("month", "month"), ("شهر", "month"), ("الشهر", "month"),
        ("hour", "hour"), ("ساعة", "hour"), ("ساعه", "hour"), ("الساعة", "hour"),
    )
}

_PERIOD_LEADS = frozenset(
    {normalize_text(word) for word in ("a", "an", "per", "each", "every", "في", "كل")}
)

_EVERY_WORDS = frozenset({normalize_text(word) for word in ("every", "each", "كل")})

# Words that may follow "once" when it is a frequency and not "when".
_ONCE_FOLLOWERS = frozenset(
    {normalize_text(word) for word in ("at", "in", "before", "after", "during", "with")}
)

_DOSE_UNITS = frozenset({"mg", "g", "mcg", "ml", "l", "unit"})
_INTERVAL_UNITS = frozenset({"hour", "day", "week", "month"})


# "every N <unit>": the unit may be singular or plural, in either language
_INTERVAL_NOUNS = {
    token: unit for token, unit in _UNITS.items() if unit in _INTERVAL_UNITS
}
_INTERVAL_NOUNS.update(_PERIOD_NOUNS)


@dataclass(frozen=True)
class Frequency:
    """How often something happens.

    ``kind == "times"``: ``count`` times per ``period`` ("twice daily" is 2 and
    "day"; "daily" is no count and "day"; "three times" is 3 and no period).

    ``kind == "every"``: once every ``count`` ``period`` ("every 8 hours").
    """

    kind: str
    count: Decimal | None
    period: str | None
    high: Decimal | None = None          # the upper end of an approximate count said as a range ("4 to 5 times"); None for one count


@dataclass(frozen=True)
class _Mention:
    frequency: Frequency
    start: int
    end: int


class FrequencyIssue(str, Enum):
    MISMATCH = "frequency_mismatch"      # the frequency differs from, or is not in, the evidence
    NOT_STATED = "frequency_not_stated"  # the claim is more exact than the evidence
    AMBIGUOUS = "frequency_ambiguous"    # several frequencies in the evidence, none tied to the medicine


# --- reading --------------------------------------------------------------------------------


def _tokens(text: str) -> list[str]:
    return _split_waw(_FREQUENCY_TOKEN.findall(normalize_text(text)))


def _as_number(tokens: list[str], i: int) -> tuple[Decimal, int] | None:
    token = tokens[i]

    if token[0].isdigit():
        try:
            return Decimal(token.replace(",", ".")), i + 1
        except InvalidOperation:
            return None

    return _read_word_number(tokens, i)


def _period_at(tokens: list[str], j: int) -> tuple[str, int] | None:
    """"daily", "a day", "per week", "في اليوم", "كل يوم" at ``tokens[j]``."""

    if j >= len(tokens):
        return None

    if tokens[j] in _PERIOD_ADVERBS:
        return _PERIOD_ADVERBS[tokens[j]], j + 1

    if (
        tokens[j] in _PERIOD_LEADS
        and j + 1 < len(tokens)
        and tokens[j + 1] in _PERIOD_NOUNS
    ):
        return _PERIOD_NOUNS[tokens[j + 1]], j + 2

    return None


def _every_at(tokens: list[str], i: int) -> tuple[Frequency, int] | None:
    """"every 8 hours", "every day", "every other day", "كل ساعتين", "كل يوم"."""

    n = len(tokens)
    j = i + 1

    if j >= n:
        return None

    if tokens[j] == "other" and j + 1 < n and tokens[j + 1] in _INTERVAL_NOUNS:
        return Frequency("every", Decimal(2), _INTERVAL_NOUNS[tokens[j + 1]]), j + 2

    dual = _DUALS.get(tokens[j])

    if dual is not None and dual[1] in _INTERVAL_UNITS:
        return Frequency("every", dual[0], dual[1]), j + 1

    number = _as_number(tokens, j)

    if number is not None:
        value, k = number

        if k < n and tokens[k] in _INTERVAL_NOUNS:
            period = _INTERVAL_NOUNS[tokens[k]]

            if value == 1:
                return Frequency("times", None, period), k + 1

            return Frequency("every", value, period), k + 1

        return None

    if tokens[j] in _PERIOD_NOUNS:
        return Frequency("times", None, _PERIOD_NOUNS[tokens[j]]), j + 1

    return None


def _count_at(tokens: list[str], i: int) -> tuple[Decimal, int] | None:
    """A count that says how many times: "twice", "مرتين", "once", "three times"."""

    n = len(tokens)
    token = tokens[i]
    dual = _DUALS.get(token)

    if dual is not None and dual[1] is None:
        if token == "twice" and i + 1 < n and tokens[i + 1] == "as":
            return None  # "twice as much"

        return dual[0], i + 1

    if token == "once":
        j = i + 1

        if (
            j >= n
            or tokens[j] in _SENTENCE_END
            or tokens[j] in _CLAUSE_BREAK
            or tokens[j] in _ONCE_FOLLOWERS
            or _period_at(tokens, j) is not None
        ):
            return Decimal(1), j

        return None  # "once it improves"

    if token == "مرة" or token == normalize_text("مرة"):
        j = i + 1

        if j < n and tokens[j] in _ONE_WORDS:
            return Decimal(1), j + 1

        if _period_at(tokens, j) is not None:
            return Decimal(1), j

        return None  # "مرة أخرى" (once more), "كل مرة" (every time)

    if token == "one" and i + 1 < n and tokens[i + 1] in _TIMES_WORDS:
        return Decimal(1), i + 2  # "one time a day" ("one" alone is not read as a number)

    number = _as_number(tokens, i)

    if number is None:
        return None

    value, k = number

    if k < n and tokens[k] in _TIMES_WORDS:
        return value, k + 1

    if k < n and tokens[k] == "x":
        j = k + 1

        if j < n and tokens[j] == "/":
            j += 1

        if j < n and (tokens[j] in _PERIOD_NOUNS or tokens[j] in _PERIOD_ADVERBS):
            return value, k + 1

    return None


# Between the two ends of a range: "4 to 5", "4 or 5", "4 إلى 5", "4 أو 5", "من 4 ل 5" (a dash is dropped by the tokeniser: "4-5" is "4 5").
_RANGE_JOINERS = frozenset(normalize_text(word) for word in ("to", "or", "الى", "إلى", "او", "أو", "ل", "لـ", "لحد", "ولا"))
# After "N times": "maybe M", "or M": "4 مرات ويمكن 5", "4 times, maybe 5".
_RANGE_AFTER = frozenset(normalize_text(word) for word in ("maybe", "or", "perhaps", "يمكن", "ويمكن", "ممكن", "وممكن", "او", "أو", "ولا", "يعني"))


def _plausible_range(low: Decimal, high: Decimal) -> bool:
    """Two ends of an approximate count ("4 or 5", "2 to 3"), not two unrelated numbers ("3 ... 30")."""

    return low < high <= low * 2 + 1


def _second_end_at(tokens: list[str], k: int, low: Decimal) -> tuple[Decimal, int] | None:
    """The upper end at ``tokens[k]``: a number, followed by a times word, the end of the text or a clause break; never a dose, a duration
    or anything else ("4 times or 5 mg", "2 times, or 3 days ago", "4 مرات يعني 5 أيام" are not ranges)."""

    second = _as_number(tokens, k) if k < len(tokens) else None

    if second is None:
        return None

    high, m = second

    if not _plausible_range(low, high):
        return None

    if m < len(tokens) and tokens[m] in _TIMES_WORDS:
        return high, m + 1

    if m >= len(tokens) or tokens[m] in _SENTENCE_END or tokens[m] in _CLAUSE_BREAK:
        return high, m

    return None


def _range_at(tokens: list[str], i: int) -> tuple[Decimal, Decimal, int] | None:
    """An approximate count with both ends at ``tokens[i]``: (low, high, the index after it). Only a rising, close pair followed by a times
    word ("4 to 5 times", "4 5 مرات"), or "N times" followed by "maybe / or M" ("4 مرات ويمكن 5"), is read as a range."""

    n = len(tokens)
    first = _as_number(tokens, i)

    if first is None:
        return None

    low, j = first

    # "4 to 5 times", "4 5 مرات"
    k = j + 1 if j < n and tokens[j] in _RANGE_JOINERS else j

    if k < n and k > i:
        second = _as_number(tokens, k)

        if second is not None:
            high, m = second

            if _plausible_range(low, high) and m < n and (tokens[m] in _TIMES_WORDS or tokens[m] == "x"):
                return low, high, m + 1

    # "4 مرات ويمكن 5", "4 times, maybe 5"
    if j < n and tokens[j] in _TIMES_WORDS:
        m = j + 1

        if m < n and tokens[m] in {",", "،"}:
            m += 1

        if m < n and tokens[m] in _RANGE_AFTER:
            found = _second_end_at(tokens, m + 1, low)

            if found is not None:
                return low, found[0], found[1]

    return None


def _period_after(tokens: list[str], j: int) -> tuple[str, int] | None:
    """The period after a count or a range: "daily", "a day", "/day", "x/day" (shared, so a range keeps its period as a count does)."""

    if j < len(tokens) and tokens[j] == "/":
        j += 1

    period = _period_at(tokens, j)

    if period is None and j < len(tokens) and tokens[j] in _PERIOD_NOUNS and j > 0 and tokens[j - 1] in ("x", "/"):
        period = (_PERIOD_NOUNS[tokens[j]], j + 1)

    return period


def _mention_at(tokens: list[str], i: int) -> tuple[Frequency, int] | None:
    token = tokens[i]

    ranged = _range_at(tokens, i)

    if ranged is not None:
        low, high, j = ranged
        period = _period_after(tokens, j)

        if period is not None:
            return Frequency("times", low, period[0], high), period[1]

        return Frequency("times", low, None, high), j

    if token in _ABBREVIATIONS:
        return Frequency("times", Decimal(_ABBREVIATIONS[token]), "day"), i + 1

    if token in _EVERY_WORDS:
        return _every_at(tokens, i)

    counted = _count_at(tokens, i)

    if counted is not None:
        count, j = counted
        period = _period_after(tokens, j)

        if period is not None:
            return Frequency("times", count, period[0]), period[1]

        return Frequency("times", count, None), j

    if token in _PERIOD_ADVERBS:
        return Frequency("times", None, _PERIOD_ADVERBS[token]), i + 1

    return None


def _scan(tokens: list[str]) -> list[_Mention]:
    mentions: list[_Mention] = []
    i = 0

    while i < len(tokens):
        found = _mention_at(tokens, i)

        if found is None:
            i += 1
            continue

        frequency, j = found
        mentions.append(_Mention(frequency, i, j))
        i = max(j, i + 1)

    return mentions


def frequencies_in(text: str) -> tuple[Frequency, ...]:
    """Every frequency the text states, in order and without repeats."""

    seen: list[Frequency] = []

    for mention in _scan(_tokens(text)):
        if mention.frequency not in seen:
            seen.append(mention.frequency)

    return tuple(seen)


# --- which medicine ------------------------------------------------------------------------------


def _clause_ids(tokens: list[str]) -> tuple[list[int], list[int]]:
    """(clause number, sentence number) of every token."""

    clause = sentence = 0
    clauses: list[int] = []
    sentences: list[int] = []

    for token in tokens:
        clauses.append(clause)
        sentences.append(sentence)

        if token in _SENTENCE_END:
            clause += 1
            sentence += 1
        elif token in _CLAUSE_BREAK:
            clause += 1

    return clauses, sentences


def _drug_positions(tokens: list[str], name: str) -> list[int]:
    words = [w for w in _FREQUENCY_TOKEN.findall(normalize_text(name)) if w[0].isalnum()]

    if not words or len(words[0]) < 3:
        return []

    return [p for p, token in enumerate(tokens) if words[0] in token]


def _has_dose(tokens: list[str], clause: int, clauses: list[int]) -> bool:
    return any(
        clauses[p] == clause and _UNITS.get(token) in _DOSE_UNITS
        for p, token in enumerate(tokens)
    )


def _own_mentions(
    tokens: list[str], mentions: list[_Mention], positions: list[int]
) -> list[_Mention]:
    """The mentions that belong to the medicine at ``positions``."""

    clauses, sentences = _clause_ids(tokens)
    drug_clauses = {clauses[p] for p in positions}
    own = [m for m in mentions if clauses[m.start] in drug_clauses]

    if own:
        return own

    # "metformin 500 mg, twice daily": the next clause, if it has no dose of its own
    for p in positions:
        sentence = sentences[p]
        following = sorted({c for c in clauses if c > clauses[p]})

        for clause in following:
            members = [q for q, c in enumerate(clauses) if c == clause]

            if sentences[members[0]] != sentence:
                break

            if not [q for q in members if tokens[q] not in _CLAUSE_BREAK]:
                continue

            if _has_dose(tokens, clause, clauses):
                break

            found = [m for m in mentions if clauses[m.start] == clause]

            if found:
                return found

            break

    return []


# --- comparing -----------------------------------------------------------------------------------

_SUPPORTED, _UNSTATED, _CONTRADICTED = "supported", "unstated", "contradicted"


def _compatible(claim: Frequency, evidence: Frequency) -> str:
    if claim.kind != evidence.kind:
        return _CONTRADICTED

    unstated = False

    if claim.count is not None:
        if evidence.count is None:
            unstated = True
        else:
            low, high = claim.count, claim.high if claim.high is not None else claim.count
            said_low, said_high = evidence.count, evidence.high if evidence.high is not None else evidence.count

            if (low, high) != (said_low, said_high):
                # inside what was said, but more exact ("4 times" from "4 or 5 times"): not stated; anything else contradicts it
                if said_low <= low and high <= said_high:
                    unstated = True
                else:
                    return _CONTRADICTED

    if claim.period is not None:
        if evidence.period is None:
            unstated = True
        elif claim.period != evidence.period:
            return _CONTRADICTED

    return _UNSTATED if unstated else _SUPPORTED


def _verdict(claim: Frequency, candidates: Sequence[Frequency]) -> str:
    if not candidates:
        exact = claim.kind == "every" or claim.count is not None
        return _CONTRADICTED if exact else _UNSTATED

    best = _CONTRADICTED

    for evidence in candidates:
        result = _compatible(claim, evidence)

        if result == _SUPPORTED:
            return _SUPPORTED

        if result == _UNSTATED:
            best = _UNSTATED

    return best


def compare_frequencies(
    claim_texts: Sequence[str],
    evidence_texts: Sequence[str],
    *,
    medication: str | None = None,
) -> frozenset[FrequencyIssue]:
    """Does every frequency the claim states agree with the evidence?

    ``claim_texts`` are the statement text and the structured frequency field.
    ``evidence_texts`` are the cited segments. ``medication`` is the drug name
    for a medication statement; with it, a frequency must belong to that drug.

    * ``MISMATCH``    the claim's frequency is not one the evidence gives (for the
                      medicine), including a frequency only another medicine has
    * ``NOT_STATED``  the claim adds a count or a period the evidence does not say
    * ``AMBIGUOUS``   the evidence gives several frequencies, none tied to the
                      medicine, and the claim matches one of them

    A claim without a frequency has nothing to check. Frequencies in the
    evidence that the claim leaves out are not reported.
    """

    claims: list[Frequency] = []

    for text in claim_texts:
        for frequency in frequencies_in(text):
            if frequency not in claims:
                claims.append(frequency)

    if not claims:
        return frozenset()

    candidates: list[Frequency] = []
    # Frequencies of a text that names the medicine but gives none to it. The
    # flag says the frequency sits in a clause with a dose of its own, so it
    # may belong to another medicine ("start metformin 500 mg, aspirin 75 mg
    # once daily") or be shared by both.
    pool: list[tuple[Frequency, bool]] = []

    for text in evidence_texts:
        tokens = _tokens(text)
        mentions = _scan(tokens)
        positions = _drug_positions(tokens, medication) if medication else []

        if not positions:
            candidates.extend(m.frequency for m in mentions)
            continue

        own = _own_mentions(tokens, mentions, positions)

        if own:
            candidates.extend(m.frequency for m in own)
            continue

        clauses, _ = _clause_ids(tokens)
        pool.extend(
            (m.frequency, _has_dose(tokens, clauses[m.start], clauses)) for m in mentions
        )

    unbound = bool(pool) and not candidates
    ambiguous = False

    if unbound:
        candidates = [frequency for frequency, _ in pool]
        ambiguous = len(set(candidates)) > 1

    plain = [frequency for frequency, shared in pool if not shared]

    issues: set[FrequencyIssue] = set()

    for claim in claims:
        verdict = _verdict(claim, candidates)

        if verdict == _CONTRADICTED:
            issues.add(FrequencyIssue.MISMATCH)
        elif verdict == _UNSTATED:
            issues.add(FrequencyIssue.NOT_STATED)
        elif ambiguous or (unbound and _verdict(claim, plain) != _SUPPORTED):
            issues.add(FrequencyIssue.AMBIGUOUS)

    return frozenset(issues)