from __future__ import annotations

import re

from medmind.entity_resolution.normalize import ASCII_DIGITS as ARABIC_DIGITS       # the one digit table (Arabic-Indic and Persian)
from medmind.entity_resolution.normalize import normalize


# ============================================================
# ARABIC / EGYPTIAN SPOKEN HOUR WORDS
# ============================================================

ARABIC_HOUR_WORDS = {
    # --------------------------------------------------------
    # 1
    # --------------------------------------------------------
    "واحد": "1",
    "واحدة": "1",
    "واحده": "1",

    # --------------------------------------------------------
    # 2
    # --------------------------------------------------------
    "اتنين": "2",
    "إتنين": "2",
    "اثنين": "2",
    "إثنين": "2",

    # --------------------------------------------------------
    # 3
    # --------------------------------------------------------
    "تلاتة": "3",
    "تلاته": "3",
    "ثلاثة": "3",
    "ثلاثه": "3",

    # --------------------------------------------------------
    # 4
    # --------------------------------------------------------
    "اربعة": "4",
    "أربعة": "4",
    "اربعه": "4",
    "أربعه": "4",

    # --------------------------------------------------------
    # 5
    # --------------------------------------------------------
    "خمسة": "5",
    "خمسه": "5",

    # --------------------------------------------------------
    # 6
    # --------------------------------------------------------
    "ستة": "6",
    "سته": "6",

    # --------------------------------------------------------
    # 7
    # --------------------------------------------------------
    "سبعة": "7",
    "سبعه": "7",

    # --------------------------------------------------------
    # 8
    # --------------------------------------------------------
    "تمانية": "8",
    "تمانيه": "8",
    "ثمانية": "8",
    "ثمانيه": "8",

    # --------------------------------------------------------
    # 9
    # --------------------------------------------------------
    "تسعة": "9",
    "تسعه": "9",

    # --------------------------------------------------------
    # 10
    # --------------------------------------------------------
    "عشرة": "10",
    "عشره": "10",

    # --------------------------------------------------------
    # 11
    # --------------------------------------------------------
    "حداشر": "11",
    "حدعشر": "11",
    "احداشر": "11",
    "أحداشر": "11",

    # --------------------------------------------------------
    # 12
    # --------------------------------------------------------
    "اتناشر": "12",
    "إتناشر": "12",
    "اثناشر": "12",
    "إثناشر": "12",
}


def _replace_arabic_hour_words(
    value: str,
) -> str:
    """
    Convert spoken Arabic / Egyptian hour words into digits.

    Examples:

    خمسة
        -> 5

    خمسة ونص
        -> 5 ونص

    اتناشر
        -> 12

    سبعة الصبح
        -> 7 الصبح
    """

    words = value.split()

    normalized_words = [
        ARABIC_HOUR_WORDS.get(
            word,
            word,
        )
        for word in words
    ]

    return " ".join(
        normalized_words
    )


# ============================================================
# TEXT NORMALIZATION
# ============================================================

def _normalize(
    value: str,
) -> str:
    """
    Normalize spoken / written time input.

    Examples:

    الساعة خمسة
        -> 5

    خمسة ونص
        -> 5 ونص

    الساعة سبعة الصبح
        -> 7 الصبح

    ٥ العصر
        -> 5 العصر
    """

    # --------------------------------------------------------
    # Arabic-Indic digits -> Western digits
    # --------------------------------------------------------

    value = value.translate(
        ARABIC_DIGITS
    )

    # 07C-3: Egyptian Arabic in Latin letters ("el sa3a 5 el 3asr") is read as its Arabic spelling
    from medmind.resolvers.franco import franco_to_arabic

    value = franco_to_arabic(value)
    value = re.sub(r"(?i)(?<![\w:])(\d{1,2}(?::\d{2})?)\s*([ap])\.?m\b\.?", r"\1 \2m", value)          # "5pm", "5 p.m."

    # --------------------------------------------------------
    # Basic text normalization
    # --------------------------------------------------------

    value = (
        value
        .strip()
        .lower()
    )

    # --------------------------------------------------------
    # Remove conversational hour prefix.
    #
    # "الساعة خمسة"
    # -> "خمسة"
    # --------------------------------------------------------

    value = (
        value
        .replace("الساعة", "")
        .replace("الساعه", "")
    )

    # --------------------------------------------------------
    # Normalize spaces before word parsing
    # --------------------------------------------------------

    value = re.sub(
        r"\s+",
        " ",
        value,
    ).strip()

    # --------------------------------------------------------
    # Spoken Arabic hour words -> digits
    #
    # "خمسة"
    # -> "5"
    #
    # "خمسة ونص"
    # -> "5 ونص"
    #
    # "ستة بالليل"
    # -> "6 بالليل"
    # --------------------------------------------------------

    value = (
        _replace_arabic_hour_words(
            value
        )
    )

    # --------------------------------------------------------
    # Final whitespace normalization
    # --------------------------------------------------------

    value = re.sub(
        r"\s+",
        " ",
        value,
    )

    return value.strip()


# ============================================================
# PERIOD DETECTION
# ============================================================

def _detect_period(
    text: str,
) -> str | None:
    """
    Detect whether the user explicitly means AM or PM.

    Returns:

        "am"
        "pm"
        None
    """

    am_words = {
        "ص",
        "صباح",
        "الصبح",
        "صباحا",
        "صباحًا",
        "الصباح",
        "الفجر",
        "فجرا",
        "morning",
        "am",
        "a.m.",
    }

    pm_words = {
        "م",
        "العصر",
        "الظهر",
        "الضهر",
        "المساء",
        "مساء",
        "مساءا",
        "مساءً",
        "بالليل",
        "الليل",
        "المغرب",
        "العشاء",
        "العشا",
        "ليلا",
        "evening",
        "afternoon",
        "night",
        "pm",
        "p.m.",
    }

    words = set(
        text.split()
    )

    if words & am_words:
        return "am"

    if words & pm_words:
        return "pm"

    return None


# ============================================================
# 24-HOUR CONVERSION
# ============================================================

def _to_24_hour(
    hour: int,
    minute: int,
    period: str | None,
) -> list[str]:
    """
    Convert a parsed hour/minute into one or more possible
    normalized HH:MM values.

    If AM/PM is explicit, return exactly one interpretation.

    If no period is supplied and the hour is between 1 and 11,
    return both AM and PM possibilities. The workflow later
    compares these candidates against REAL available slots.
    """

    if not (
        0 <= minute <= 59
    ):
        return []

    # --------------------------------------------------------
    # Explicit AM
    # --------------------------------------------------------

    if period == "am":

        if not (
            1 <= hour <= 12
        ):
            return []

        if hour == 12:
            hour = 0

        return [
            f"{hour:02d}:{minute:02d}"
        ]

    # --------------------------------------------------------
    # Explicit PM
    # --------------------------------------------------------

    if period == "pm":

        if not (
            1 <= hour <= 12
        ):
            return []

        if hour != 12:
            hour += 12

        return [
            f"{hour:02d}:{minute:02d}"
        ]

    # --------------------------------------------------------
    # Already 24-hour format
    # --------------------------------------------------------

    if hour > 12:

        if hour > 23:
            return []

        return [
            f"{hour:02d}:{minute:02d}"
        ]

    # --------------------------------------------------------
    # No AM / PM supplied.
    #
    # Return BOTH possible interpretations when appropriate.
    #
    # Example:
    #
    # "خمسة"
    #
    # -> 05:00
    # -> 17:00
    #
    # Booking / Reschedule workflow decides which candidate
    # matches the actual available slots.
    # --------------------------------------------------------

    if hour == 0:

        return [
            f"00:{minute:02d}"
        ]

    if hour == 12:

        return [
            f"12:{minute:02d}",
            f"00:{minute:02d}",
        ]

    if 1 <= hour <= 11:

        return [
            f"{hour:02d}:{minute:02d}",
            f"{hour + 12:02d}:{minute:02d}",
        ]

    return []


# ============================================================
# TIME RESOLVER
# ============================================================

def resolve_time_candidates(
    value: str | None,
) -> list[str]:
    """
    Return possible normalized HH:MM values.

    Supports numeric and Egyptian / Arabic spoken forms.

    Examples:

    13:30
        -> ["13:30"]

    1:30 pm
        -> ["13:30"]

    1 ونص
        -> ["01:30", "13:30"]

    خمسة ونص
        -> ["05:30", "17:30"]

    الساعة خمسة
        -> ["05:00", "17:00"]

    خمسة العصر
        -> ["17:00"]

    ستة بالليل
        -> ["18:00"]

    سبعة الصبح
        -> ["07:00"]

    2 العصر
        -> ["14:00"]

    اتناشر
        -> ["12:00", "00:00"]

    The Booking / Reschedule workflow decides which candidate
    matches the real available slots.
    """

    if not value:
        return []

    text = _normalize(
        value
    )

    if not text:
        return []

    period = _detect_period(
        text
    )

    # noon and midnight say the time by themselves
    if re.fullmatch(r"(?:12 )?(?:noon|midday)|نص النهار", text):
        return ["12:00"]

    if re.fullmatch(r"(?:12 )?midnight|(?:12 بالليل)|نص الليل|منتصف الليل", text):
        return ["00:00"]

    # ========================================================
    # HH:MM
    #
    # Examples:
    #
    # 13:30
    # 5:30
    # 5:30 pm
    # ========================================================

    match = re.search(
        r"\b(\d{1,2})"
        r":"
        r"(\d{2})\b",
        text,
    )

    if match:

        hour = int(
            match.group(1)
        )

        minute = int(
            match.group(2)
        )

        return _to_24_hour(
            hour,
            minute,
            period,
        )

    # ========================================================
    # MINUTES TO / PAST THE HOUR
    #
    # "7 الا ربع" is 6:45 (never 7:00), "7 الا 5" 6:55, "7 الا تلت" 6:40,
    # "7 وتلت" 7:20, "7 و10 دقايق" 7:10. A bare "5 و 10" is not read as
    # 5:10: it may be two hours the patient lists.
    # ========================================================

    match = re.search(
        r"\b(\d{1,2})\s*(?:الا|إلا)\s*(ربع|تلت|ثلث|(\d{1,2}))(?!\d|\s*:)",
        text,
    )

    if match:

        hour = int(match.group(1))

        minutes = {"ربع": 15, "تلت": 20, "ثلث": 20}.get(match.group(2)) or int(match.group(3))

        if not (1 <= hour <= 12 and 0 < minutes < 60):
            return []

        return _to_24_hour(
            12 if hour == 1 else hour - 1,
            60 - minutes,
            period,
        )

    match = re.search(
        r"\b(\d{1,2})\s*و\s*(?:(تلت|ثلث)|(\d{1,2})\s*(?:دقيقة|دقيقه|دقايق|دقائق|min|mins|minutes))(?!\w)",
        text,
    )

    if match:

        minutes = 20 if match.group(2) else int(match.group(3))

        if not (0 < minutes < 60):
            return []

        return _to_24_hour(
            int(match.group(1)),
            minutes,
            period,
        )

    # ========================================================
    # HALF HOUR
    #
    # Numeric:
    #
    # 1 ونص
    # 1 ونصف
    #
    # Spoken Arabic is already normalized:
    #
    # خمسة ونص
    # -> 5 ونص
    # ========================================================

    match = re.search(
        r"\b(\d{1,2})"
        r"\s*"
        r"(?:و\s*)?"
        r"(?:نص|نصف)\b",
        text,
    )

    if match:

        hour = int(
            match.group(1)
        )

        return _to_24_hour(
            hour,
            30,
            period,
        )

    # ========================================================
    # QUARTER PAST
    #
    # Numeric:
    #
    # 1 وربع
    #
    # Spoken Arabic:
    #
    # خمسة وربع
    # -> 5 وربع
    # ========================================================

    match = re.search(
        r"\b(\d{1,2})"
        r"\s*"
        r"(?:و\s*)?"
        r"ربع\b",
        text,
    )

    if match:

        hour = int(
            match.group(1)
        )

        return _to_24_hour(
            hour,
            15,
            period,
        )

    # ========================================================
    # SIMPLE HOUR
    #
    # Examples:
    #
    # 1
    # 2 العصر
    # 12
    #
    # Spoken Arabic is already normalized:
    #
    # خمسة
    # -> 5
    #
    # خمسة العصر
    # -> 5 العصر
    # ========================================================

    match = re.search(
        r"\b(\d{1,2})\b",
        text,
    )

    if match:

        hour = int(
            match.group(1)
        )

        return _to_24_hour(
            hour,
            0,
            period,
        )

    return []

# ============================================================
# TIME-ONLY REPLY RESOLVER
# ============================================================

_TIME_REPLY_EDGE_PUNCTUATION = (
    " \t\r\n"
    ".,"
    "،"
    "!?"
    "؟"
    ";"
    "؛"
)


_WHOLE_TIME_WORDS = frozenset({"noon", "midnight", "نص الليل", "منتصف الليل", "نصف الليل", "نص الليله", "منتصف الليله"})
_MINUTE_FRACTIONS = frozenset({"ربع", "تلت", "ثلث", "نص", "نصف", "خمسه", "عشره", "عشرين", "خمسة", "عشرة"})
_MINUTE_UNITS = frozenset({"دقيقه", "دقيقة", "دقايق", "دقائق", "minutes", "minute", "min", "mins"})


def _without_spoken_minutes(tokens: list[str]) -> list[str]:
    """"7 الا ربع", "8 وتلت", "7 و10 دقايق": the minutes part of a spoken time is dropped (the resolver reads it)."""
    head = tokens[0]
    if head in {"الا", "إلا"} and len(tokens) >= 2 and (tokens[1] in _MINUTE_FRACTIONS or tokens[1].isdigit()):
        rest = tokens[2:]
    elif head in {"وتلت", "وثلث"}:
        rest = tokens[1:]
    elif head.startswith("و") and head[1:].isdigit() and len(tokens) >= 2 and tokens[1] in _MINUTE_UNITS:       # "و10 دقايق": a unit says minutes
        rest = tokens[1:]
    elif head == "و" and len(tokens) >= 3 and tokens[1].isdigit() and tokens[2] in _MINUTE_UNITS:
        rest = tokens[2:]
    elif head == "و" and len(tokens) >= 2 and tokens[1] in {"تلت", "ثلث"}:
        rest = tokens[2:]
    else:
        return tokens
    return rest[1:] if rest and rest[0] in _MINUTE_UNITS else rest


def _is_time_only_expression(
    value: str,
) -> bool:
    """
    Return True only when the normalized text is a standalone
    time reply, not a conversational sentence that happens to
    contain a time.

    Examples accepted:

        5
        17:00
        5 مساء
        5 ونص
        5 و نص العصر

    Examples rejected:

        هل الدكتور موجود 5
        هل فيه موعد 5
        عايز احجز 5
    """

    tokens = value.split()

    if not tokens:
        return False

    if value in _WHOLE_TIME_WORDS:
        return True

    # --------------------------------------------------------
    # The expression must START with the actual time value.
    # --------------------------------------------------------

    time_token = tokens[0]

    if (
        re.fullmatch(
            r"\d{1,2}(?::\d{2})?",
            time_token,
        )
        is None
    ):
        return False

    remaining = list(
        tokens[1:]
    )

    # --------------------------------------------------------
    # Optional spoken fraction.
    #
    # Examples:
    #   5 ونص
    #   5 و نص
    #   5 وربع
    #   5 و ربع
    #
    # Fractions are only valid with an hour-only token.
    # --------------------------------------------------------

    if ":" not in time_token:

        if (
            remaining
            and
            remaining[0]
            in {
                "ونص",
                "ونصف",
                "نص",
                "نصف",
                "وربع",
                "ربع",
            }
        ):

            remaining.pop(0)

        elif (
            len(remaining) >= 2
            and
            remaining[0] == "و"
            and
            remaining[1]
            in {
                "نص",
                "نصف",
                "ربع",
            }
        ):

            remaining = (
                remaining[2:]
            )

    if ":" not in time_token and remaining:
        remaining = _without_spoken_minutes(remaining)

    # --------------------------------------------------------
    # No text left:
    #
    #   5
    #   17:00
    #   5 ونص
    # --------------------------------------------------------

    if not remaining:
        return True

    # --------------------------------------------------------
    # The only remaining token may be an AM/PM marker that
    # the existing resolver already understands.
    #
    # Reuse _detect_period() rather than duplicating the
    # Arabic/English period vocabulary here.
    # --------------------------------------------------------

    if (
        len(remaining) == 1
        and
        _detect_period(
            remaining[0]
        )
        is not None
    ):
        return True

    # Any additional conversational words make this unsafe
    # for a deterministic fast path.
    return False


def resolve_time_reply_candidates(
    value: str | None,
) -> list[str]:
    """
    Resolve a standalone time reply for deterministic agent
    routing.

    This is intentionally stricter than resolve_time_candidates().

    resolve_time_candidates():
        extracts/interprets time from general text.

    resolve_time_reply_candidates():
        accepts only a standalone time response suitable for
        bypassing LLM understanding safely.

    Provider schedules are NOT handled here. The caller must
    still validate returned candidates against trusted backend
    slots for the current tenant/provider.
    """

    if not value:
        return []

    cleaned = (
        value
        .strip()
        .strip(
            _TIME_REPLY_EDGE_PUNCTUATION
        )
        .strip()
    )

    if not cleaned:
        return []

    normalized = _normalize(
        cleaned
    )

    if not normalized:
        return []

    if not _is_time_only_expression(
        normalized
    ):
        reordered = _part_after_clock(cleaned)
        return resolve_time_reply_candidates(reordered) if reordered is not None else []

    candidates = resolve_time_candidates(
        cleaned
    )
    reordered = _part_after_clock(cleaned) if not candidates else None
    return resolve_time_reply_candidates(reordered) if reordered is not None else candidates


# "الصبح 9", "الصبح الساعة 9", "بالليل 8", "morning 9", "9 in the morning", "3 بعد الضهر": the part of the day said before the clock, or in
# words the clock reader does not know. Only the order and the word change; what cannot be read then stays unread.
_PART_SAID = {"بعد الضهر": "العصر", "بعد الظهر": "العصر", "المسا": "بالليل", "المساء": "بالليل", "الصباح": "الصبح", "صبح": "الصبح", "ليل": "بالليل", "الليل": "بالليل",
              "afternoon": "العصر", "evening": "بالليل", "night": "بالليل", "morning": "الصبح", "noon": "الضهر"}
_PART_NAMES = "|".join(sorted((*_PART_SAID, "الصبح", "الضهر", "الظهر", "العصر", "المغرب", "العشا", "بالليل", "بليل"), key=len, reverse=True))
_PART_FIRST = re.compile(rf"(?:في |the |in the )?({_PART_NAMES})(?: بدري)?\s+(?:على |علي |ع )?(?:الساعة |الساعه |at )?(.*\S)")
_PART_LAST = re.compile(rf"(?:الساعة |الساعه |at )?(.*?\S)\s+(?:في |in the |at )?({_PART_NAMES})")


def _part_after_clock(text: str) -> str | None:
    """The same time as "<clock> <part of the day>", or None when the text is not a clock and a part of the day."""
    from medmind.resolvers.franco import franco_to_arabic

    said = " ".join((text if re.search(r"[a-z]", text.casefold()) is None else franco_to_arabic(text) if re.search(r"[2-9][a-z]|[a-z][2-9]", text.casefold())
                     else text).casefold().split())
    first, last = _PART_FIRST.fullmatch(said), _PART_LAST.fullmatch(said)
    part, clock = (first[1], first[2]) if first else (last[2], last[1]) if last else (None, None)
    if part is None:
        return None
    again = f"{clock} {_PART_SAID.get(part, part)}"
    return again if again != said and re.search(_PART_NAMES, clock) is None else None


# ============================================================
# GLOBAL AVAILABILITY TIME CONSTRAINTS
# ============================================================

from dataclasses import dataclass
from datetime import time as ClockTime
from typing import Literal


class TimeConstraintError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TimeWindow:
    start: ClockTime | None = None
    end: ClockTime | None = None

    include_start: bool = True
    include_end: bool = True

    def __post_init__(self) -> None:
        if self.start is None and self.end is None:
            raise ValueError("Time window needs a boundary")

        if (
            self.start is not None
            and self.end is not None
            and self.start > self.end
        ):
            raise ValueError("Overnight or reversed time range")

    def matches(self, slot_start: ClockTime) -> bool:
        if self.start is not None:
            if slot_start < self.start or (
                slot_start == self.start
                and not self.include_start
            ):
                return False

        if self.end is not None:
            if slot_start > self.end or (
                slot_start == self.end
                and not self.include_end
            ):
                return False

        return True


@dataclass(frozen=True, slots=True)
class TimeConstraint:
    kind: Literal[
        "exact",
        "after",
        "before",
        "between",
    ]

    alternatives: tuple[TimeWindow, ...]

    @property
    def ambiguous(self) -> bool:
        return len(self.alternatives) != 1


_TIME_RANGE_RE = re.compile(
    r"^(?:من|بين|from|between)\s+(?P<start>.+?)\s+"
    r"(?:لغاية|لحد|إلى|الى|لـ|ل|و|to|and|until|till)\s*"
    r"(?P<end>.+)$",
    re.IGNORECASE,
)

_TIME_AFTER_RE = re.compile(
    r"^(?:بعد|after)\s+(.+)$",
    re.IGNORECASE,
)

_TIME_BEFORE_RE = re.compile(
    r"^(?:قبل|لحد|لغاية|لغايه|before|until|till|by)\s+(.+)$",
    re.IGNORECASE,
)


def _time_options(
    fragment: str,
) -> tuple[ClockTime, ...]:
    """
    Reuse the existing time resolver.

    Preserve AM/PM alternatives.
    """

    values = resolve_time_reply_candidates(fragment)

    if not values:
        raise TimeConstraintError(
            "Unrecognized time; ask for clarification"
        )

    return tuple(
        dict.fromkeys(
            ClockTime.fromisoformat(value)
            for value in values
        )
    )


# The parts of a day (GA-7, completed in Component 4). Each is a window of slot START times (the end is excluded), so "morning" never
# silently becomes one exact hour and never an AM/PM guess. The hours of العصر / المغرب / العشا are fixed and wide enough for every season.
#   morning 06-12      noon 12-15       afternoon (بعد الضهر) 12-17       late afternoon (العصر) 15-18
#   المغرب 17-20       العشا from 19    evening / night from 17           late (متأخر) from 19
# "بعد" / "قبل" beside one of them: after العصر = from 16, after المغرب = from 18, after العشا = from 20; before = until it starts.
_PARTS_OF_DAY: dict[str, tuple[ClockTime, ClockTime | None]] = {}
_AFTER_PART: dict[str, ClockTime] = {}
for _words, _start, _end, _after in (
    ("الصبح|صباحا|الصباح|صبح|الصبحية|بدري|الصبح بدري|بدري الصبح|اول النهار|قبل الضهر|قبل الظهر|morning|early morning|early|before noon", 6, 12, None),
    ("الضهر|الظهر|noon|midday|lunch time|lunchtime", 12, 15, None),
    ("بعد الضهر|بعد الظهر|afternoon|after noon|after lunch|بعد الغدا", 12, 17, None),
    ("العصر|العصرية|late afternoon|اخر النهار", 15, 18, 16),
    ("المغرب|sunset", 17, 20, 18),
    ("العشا|العشاء", 19, None, 20),
    ("المسا|مساء|مساءا|المساء|بالمسا|بالليل|الليل|بليل|evening|night|at night|tonight|after work|بعد الشغل|بعد شغلي", 17, None, None),
    ("متاخر|وقت متاخر|بالليل متاخر|متاخر بالليل|late|late evening|late at night", 19, None, None),
):
    for _word in _words.split("|"):
        _PARTS_OF_DAY[normalize(_word)] = (ClockTime(_start, 0), None if _end is None else ClockTime(_end, 0))
        if _after is not None:
            _AFTER_PART[normalize(_word)] = ClockTime(_after, 0)

_PART_FILLER = re.compile(r"(?<!\w)(?:in the|in|the|on|this|في|ف|علي|وقت|الوقت|كده|شويه|بشويه|حوالي|ناحيه|يكون)(?!\w)")
_PART_WORDS = "|".join(sorted(map(re.escape, _PARTS_OF_DAY), key=len, reverse=True))
_PART_RANGE = re.compile(rf"(?:من|بين|from|between)\s+({_PART_WORDS})\s+(?:لحد|لغايه|الي|to|and|until|till|ل|و)\s*(?:ال)?({_PART_WORDS})")


def _part_window(start: ClockTime | None, end: ClockTime | None) -> TimeConstraint:
    if end is None:
        return TimeConstraint(kind="after", alternatives=(TimeWindow(start=start, include_start=True),))
    if start is None:
        return TimeConstraint(kind="before", alternatives=(TimeWindow(end=end, include_end=False),))
    return TimeConstraint(kind="between", alternatives=(TimeWindow(start=start, end=end, include_end=False),))


def part_of_day(expression: str) -> TimeConstraint | None:
    """The window of a part of the day ("الصبح", "بعد العصر", "between العصر and المغرب", "tomorrow afternoon", "ba3d el maghrib"), or None
    when the text says anything else too."""
    from medmind.resolvers.date import without_day
    from medmind.resolvers.franco import franco_to_arabic

    text = re.sub(r"(?<!\w)لل(?=\w)", "ل ال", normalize(franco_to_arabic(expression)))              # "للعصر" = "ل العصر"
    for words in (text, " ".join(_PART_FILLER.sub(" ", without_day(text)).split())):
        if words in _PARTS_OF_DAY:
            return _part_window(*_PARTS_OF_DAY[words])
        side, _, part = words.partition(" ")
        if part in _PARTS_OF_DAY:
            if side in ("بعد", "after"):
                return _part_window(_AFTER_PART.get(part) or _PARTS_OF_DAY[part][1] or _PARTS_OF_DAY[part][0], None)
            if side in ("قبل", "before", "لحد", "لغايه", "until", "till", "by"):
                return _part_window(None, _PARTS_OF_DAY[part][0])
        between = _PART_RANGE.fullmatch(words)
        if between:
            (first, _), (second, ends) = _PARTS_OF_DAY[between[1]], _PARTS_OF_DAY[between[2]]
            return _part_window(first, second if second > first else ends)
    return None


def parse_time_constraint(
    value: str | None,
) -> TimeConstraint | None:
    """``_read_time_constraint``, and the same time with its part of the day said first ("الصبح 9") when that is not read as it is."""
    if value and re.match(r"\s*(?:بعد الضهر|بعد الظهر)\s+\S", value) and (clocks := resolve_time_reply_candidates(value)) and len(clocks) == 1:
        clock = ClockTime.fromisoformat(clocks[0])                  # "بعد الضهر الساعة 3" is 3 PM, not "after ..."
        return TimeConstraint(kind="exact", alternatives=(TimeWindow(start=clock, end=clock),))
    try:
        return _read_time_constraint(value)
    except TimeConstraintError:
        candidates = resolve_time_reply_candidates(value) if value and len(value) <= 120 else []
        if len(candidates) != 1:
            raise
        clock = ClockTime.fromisoformat(candidates[0])
        return TimeConstraint(kind="exact", alternatives=(TimeWindow(start=clock, end=clock),))


_FIRST_USUAL_HOUR = ClockTime(7, 0)


def _anchor(window: TimeWindow) -> ClockTime:
    return window.start if window.start is not None else window.end


def usual_hours(constraint: TimeConstraint | None) -> TimeConstraint | None:
    """"الساعة 1" for an appointment is 1 in the afternoon: no place sees patients at 1 at night, so it is not asked. Seven to eleven can be
    either, and stay a question. A part of the day the patient said is never changed (then there is only one reading)."""
    if constraint is None or not constraint.ambiguous:
        return constraint
    left = tuple(w for w in constraint.alternatives if _anchor(w) >= _FIRST_USUAL_HOUR)
    return TimeConstraint(kind=constraint.kind, alternatives=left) if len(left) == 1 else constraint


def time_text_for(constraint: TimeConstraint | None, answer: str) -> str | None:
    """The answer to "الصبح ولا بالليل؟" ("الضهر", "الصبح", "pm", "1 الضهر"): the time that was asked about, now with one reading. None when the
    whole message is not that answer."""
    if constraint is None or not constraint.ambiguous:
        return None
    clocks = resolve_time_reply_candidates(answer)
    if clocks:
        return answer if len(clocks) == 1 else None
    words = " ".join(w for w in _normalize(answer).strip(" .،,!؟?").split() if normalize(w) not in _ANSWER_FILLERS)
    part = _PARTS_OF_DAY.get(normalize(words))                              # the whole answer, so "بكرة الصبح" goes on to be read with its day
    period = ("am" if part[0] < ClockTime(12, 0) else "pm") if part is not None else _detect_period(words) if len(words.split()) == 1 else None
    if period is None:
        return None
    fits = [w for w in constraint.alternatives if (_anchor(w) < ClockTime(12, 0)) == (period == "am")]
    if len(fits) != 1 or (part is not None and part[1] is not None and period == "pm" and _anchor(fits[0]) > ClockTime(20, 0)):      # "9" and "الضهر"
        return None
    window, clock = fits[0], lambda value: value.strftime("%I:%M %p").lstrip("0").lower()
    if constraint.kind == "between":
        return f"from {clock(window.start)} to {clock(window.end)}"
    return {"after": "after ", "before": "before "}.get(constraint.kind, "") + clock(_anchor(window))


_ANSWER_FILLERS = frozenset(normalize(w) for w in ("طبعا", "أكيد", "اكيد", "ايوه", "أيوه", "اه", "آه", "لا", "في", "يعني", "قصدي", "أقصد", "بتاعة", "بتاعت", "the", "in", "at", "yes", "no",
                                                   "i", "mean", "of", "course", "please", "لو", "سمحت"))


def _read_time_constraint(
    value: str | None,
) -> TimeConstraint | None:
    """
    Interpret a standalone time preference.

    Supports:
    - Exact time
    - After
    - Before
    - Between

    Ambiguous times must not be silently selected.
    """

    if value is None or not value.strip():
        return None

    if len(value) > 120:
        raise TimeConstraintError(
            "Time expression too long"
        )

    expression = " ".join(
        value.casefold().split()
    )

    # GA-7: a part of the day is a window (checked first: "بعد الضهر" is not "after an hour")
    window = part_of_day(expression)

    if window is not None:
        return window

    # --------------------------------------------------------
    # BETWEEN
    # --------------------------------------------------------

    match = _TIME_RANGE_RE.fullmatch(expression)

    if match:
        starts = _time_options(
            match.group("start")
        )

        ends = _time_options(
            match.group("end")
        )

        # Avoid guessing when one boundary has AM/PM
        # but the other boundary remains ambiguous.
        if len(starts) != len(ends):
            raise TimeConstraintError(
                "Specify AM/PM for both range endpoints"
            )

        windows = tuple(
            TimeWindow(
                start=start,
                end=end,
            )
            for start, end in zip(starts, ends)
            if start <= end
        )

        if not windows or len(windows) != len(starts):
            raise TimeConstraintError(
                "Invalid or overnight time range"
            )

        return TimeConstraint(
            kind="between",
            alternatives=windows,
        )

    # --------------------------------------------------------
    # AFTER / BEFORE
    # --------------------------------------------------------

    for kind, pattern in (
        ("after", _TIME_AFTER_RE),
        ("before", _TIME_BEFORE_RE),
    ):
        match = pattern.fullmatch(expression)

        if match is None:
            continue

        clocks = _time_options(
            match.group(1)
        )

        windows = tuple(
            TimeWindow(
                start=clock,
                include_start=False,
            )
            if kind == "after"
            else TimeWindow(
                end=clock,
                include_end=False,
            )
            for clock in clocks
        )

        return TimeConstraint(
            kind=kind,
            alternatives=windows,
        )

    # --------------------------------------------------------
    # EXACT TIME
    # --------------------------------------------------------

    about = re.fullmatch(r"(?:حوالي|على|علي|تقريبا|في حدود|around|about)\s+(.+)|(.+)\s+(?:تقريبا|كده)", expression)

    if about:                                # "around 5": the hour before to the hour after
        windows = []
        for clock in _time_options(about.group(1) or about.group(2)):
            minutes = clock.hour * 60 + clock.minute
            low, high = max(0, minutes - 60), min(23 * 60 + 59, minutes + 60)
            windows.append(TimeWindow(start=ClockTime(low // 60, low % 60), end=ClockTime(high // 60, high % 60)))
        return TimeConstraint(kind="between", alternatives=tuple(windows))

    expression = re.sub(
        r"^at\s+",
        "",
        expression,
    )

    clocks = _time_options(expression)

    return TimeConstraint(
        kind="exact",
        alternatives=tuple(
            TimeWindow(
                start=clock,
                end=clock,
            )
            for clock in clocks
        ),
    )    
