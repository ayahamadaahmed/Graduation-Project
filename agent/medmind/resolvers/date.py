"""The day a patient names, in Egyptian Arabic, English or Franco ("بكرة", "الحد الجاي", "next friday", "yom el gom3a", "28 ديسمبر").

``resolve_date`` reads the day anywhere in a text; ``resolve_date_reply`` accepts it only when the text says nothing else. Both use the
one normalizer (entity_resolution.normalize) and the one Franco table (resolvers.franco).

The rules (Component 4). A day is never guessed: what names no single day ("الاسبوع الجاي", "آخر الاسبوع", "قبل الخميس", "31 نوفمبر", a
weekday that is not that date's weekday) is None, and the patient is asked.
  الجمعة / friday / الجمعة دي            the nearest one, today included
  الجمعة الجاية / next friday            the nearest one AFTER today: said on a Friday it is never today
  الجمعة اللي بعدها / friday after next  the one after the day already being discussed (``previous``), else the second one after today
  الاحد الاسبوع الجاي / sunday next week that day of the next week (the week starts on Saturday)
  الاتنين او الخميس                      the nearer of the days named
  مش الاحد، الاتنين                      a refused day is dropped
  بعد الجمعة / after friday              the day after it
  يوم 5 / the 5th / الخميس 31            that day of this month, else of the next one
  اول يوم متاح / first available         today: the search looks at the following days by itself
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from medmind.entity_resolution.normalize import normalize, to_ascii_digits
from medmind.resolvers.franco import franco_to_arabic

CAIRO_TZ = ZoneInfo("Africa/Cairo")
MAX_OFFSET_DAYS = 90


def cairo_today() -> date:
    return datetime.now(CAIRO_TZ).date()


# ------------------------------------------------------------------------------------------------ words (all in normalize() form)
def _any(*words: str) -> str:
    return "(?:" + "|".join(sorted({re.escape(normalize(w)) for w in words}, key=len, reverse=True)) + ")"


def _word(pattern: str) -> re.Pattern:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")


# Python weekday(): Monday=0 ... Sunday=6. The article may be missing only after "يوم" ("يوم حد"): "حد" alone means "someone".
_WEEKDAYS = {
    0: (("اتنين", "اثنين", "الاتنيين"), ("monday", "mon")),
    1: (("تلات", "ثلاثاء", "ثلاثا", "تلاتاء", "تلاتا"), ("tuesday", "tue", "tues")),
    2: (("اربع", "اربعاء", "اربعا"), ("wednesday", "wed", "wednsday")),
    3: (("خميس",), ("thursday", "thu", "thurs")),
    4: (("جمعه", "جمعة"), ("friday", "fri")),
    5: (("سبت",), ("saturday", "sat")),
    6: (("احد", "حد"), ("sunday", "sun")),
}
_WEEKDAY_OF: dict[str, int] = {}
for _number, (_arabic, _english) in _WEEKDAYS.items():
    for _name in _arabic:
        _WEEKDAY_OF["ال" + normalize(_name).removeprefix("ال")] = _number
        _WEEKDAY_OF["يوم " + normalize(_name).removeprefix("ال")] = _number
    for _name in _english:
        _WEEKDAY_OF[_name] = _number
_WD = "(?:" + "|".join(sorted(map(re.escape, _WEEKDAY_OF), key=len, reverse=True)) + ")"
_NEXT = _any("الجاي", "الجاية", "اللي جاي", "اللي جاية", "القادم", "القادمة", "المقبل", "المقبلة", "الجي")
_THIS = _any("ده", "دي", "دا", "هذا")
_SECOND = _any("اللي بعد الجاي", "اللي بعد الجاية", "بعد الجاي", "بعد الجاية", "اللي بعده", "اللي بعدها", "اللي بعديه", "اللي بعديها",
               "after next", "after that", "after this")
_NEXT_WEEK = rf"(?:(?:(?:في|من)\s+)?(?:ال)?اسبوع\s+{_NEXT}|next\s+week|the\s+following\s+week)"

# one named weekday with what is said about it: "next <day>", "<day> الجاي", "<day> الاسبوع الجاي", "<day> 31"
_NAMED_DAY = _word(rf"(?:(?P<refused>مش|مو|غير|بلاش|not|except)\s+)?(?:(?P<limit>قبل|لحد|لغايه|until|till|by|before)\s+)?(?:(?P<past>بعد|after)\s+)?"
                   rf"(?:(?P<nextweek1>{_NEXT_WEEK})\s+)?(?:on\s+)?(?:(?P<next1>next|the\s+following|coming)\s+|(?P<this1>this|the)\s+)?"
                   rf"(?:يوم\s+(?=ال)|كل\s+(?=يوم))?و?(?P<day>{_WD})"
                   rf"(?:\s+(?:(?P<nextweek2>{_NEXT_WEEK})|(?P<second>{_SECOND})|(?P<next2>{_NEXT})|(?P<this2>{_THIS})|"
                   rf"(?:the\s+)?(?P<number>\d{{1,2}})(?:st|nd|rd|th)?(?!\s*(?:ص|م|am|pm|الصبح|العصر|الضهر|الظهر|بالليل|المغرب|و|\d))))?")

_RELATIVE = (                                                    # longer meanings first: "بعد بكرة" before "بكرة"
    (_word(_any("بعد بكرة", "بعد بكره", "بعد بكرا", "بعد غد", "بعد غدا", "the day after tomorrow", "day after tomorrow")), 2),
    (_word(_any("النهارده", "النهاردة", "النهاردا", "انهارده", "انهاردة", "النهردة", "اليوم", "الليلة", "الليلادي", "today", "tonight")), 0),
    (_word(_any("بكرة", "بكره", "بكرا", "بكرى", "بوكرا", "بوكرة", "غدا", "غد", "tomorrow", "tmrw", "tmr", "2morrow", "tomorow", "tommorow",
                "tommorrow")), 1),
)
_FIRST_AVAILABLE = _word(r"(?:اول|اقرب|اسرع)\s+(?:يوم|ميعاد|معاد|موعد|وقت|حاجه)(?:\s+(?:متاح|فاضي|موجود|ممكن|عندكم|يكون\s+متاح))?|"
                         r"في\s+اقرب\s+وقت|(?:the\s+)?(?:first|earliest|nearest|soonest|next)\s+(?:available|free|possible)(?:\s+(?:day|date|slot|time|one|appointment))?|"
                         r"as\s+soon\s+as\s+possible|asap")
# no day is named and any will do: never a day by itself (resolve_date answers None), see means_soonest
_ANY_DAY = _word(r"(?:the\s+)?(?:first|earliest|nearest|soonest|closest)\s+(?:day|date|slot|time|one|appointment)|"
                 r"(?:في\s+)?اي\s+(?:يوم|وقت|ميعاد|معاد|موعد)(?:\s+(?:مناسب|متاح|فاضي|ينفع|كويس|يناسبكم|عندكم|موجود))?|"
                 r"any\s*(?:day|time|date)(?:\s+(?:works?|is\s+(?:fine|ok|okay)|you\s+have))?|whenever|"
                 r"(?:a[2q]?rab|awel|asra3)\s+(?:ma3ad|me3ad|mi3ad|yom|yoom|wa2t|7aga)|(?:ay|ai|aii|ayy)\s+(?:yom|yoom|wa2t|ma3ad|me3ad)")
_NO_PREFERENCE = _word(r"(?:(?:ال)?يوم\s+)?(?:مش|مو)\s+(?:فارق|فارقه|مهم)(?:\s+(?:معايا|معانا))?(?:\s+(?:ال)?يوم)?|اللي\s+يناسبكم|زي\s+ما\s+تشوفوا|"
                       r"(?:it\s+)?doesn\s*t\s+matter|no\s+preference|m[ei]?sh\s+far[2q]a?")


def means_soonest(value: str | None, *, asked: bool = False) -> bool:
    """"أقرب ميعاد", "أي يوم مناسب", "any day": the patient names no day and wants the first one with a time. ``asked``: the day was just asked, so
    "مش فارقة" answers it too."""
    said = normalize(value)
    found = _FIRST_AVAILABLE.search(said) or _ANY_DAY.search(said) or (asked and _NO_PREFERENCE.search(said))
    rest = (said[:found.start()] + " " + said[found.end():]).split() if found else ["-"]
    return all(word in _AROUND_SOONEST for word in rest)


_AROUND_SOONEST = frozenset(normalize("ايه هو هي عايز عايزه عاوز ممكن لو سمحت من فضلك طب طيب خلاص انا في عندكم عندك متاح فاضي ليه ليها يكون بس و يعني كده تمام اه ايوه "
                                      "what is the please ok okay then fine works for me with him her eh howa 3ayez 3ayza momken tab").split())

# "بعد 3 ايام", "كمان يومين", "in two weeks": today plus a counted number of days or weeks
_COUNT_WORDS = {"يوم": 1, "يومين": 2, "اسبوع": 1, "اسبوعين": 2, "تلات": 3, "ثلاث": 3, "تلت": 3, "اربع": 4, "خمس": 5, "ست": 6, "سبع": 7,
                "تمان": 8, "ثمان": 8, "تسع": 9, "عشر": 10, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_COUNTED = _word(r"(?:بعد|كمان|after|in)\s+(?:(\d{1,2})|(" + "|".join(sorted(_COUNT_WORDS, key=len, reverse=True)) + r"))"
                 r"\s*(?:(يومين|اسبوعين)|(ايام|يوم|اسابيع|اسبوع|days?|weeks?))?")

_MONTHS = {normalize(name): number for number, names in enumerate((
    "يناير january jan", "فبراير february feb", "مارس march mar", "ابريل april apr", "مايو may", "يونيو يونيه june jun", "يوليو يوليه july jul",
    "اغسطس august aug", "سبتمبر september sep sept", "اكتوبر october oct", "نوفمبر november nov", "ديسمبر december dec"), 1)
    for name in names.split()}
_MONTH = "(?:" + "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True)) + ")"
_ORDINAL = r"\d{1,2}(?:st|nd|rd|th)?"
# dates that say their month. The first two are read before punctuation is removed.
_ISO = re.compile(r"(?<!\d)(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)")
_SLASHED = re.compile(r"(?<!\d)(?P<d>\d{1,2})[-/](?P<m>\d{1,2})(?:[-/](?P<y>\d{4}))?(?!\d)")
_WITH_MONTH = (
    _word(rf"(?:يوم\s+)?(?:the\s+)?(?P<d>{_ORDINAL})\s+(?:of\s+)?(?P<m>{_MONTH})(?:\s+(?P<y>\d{{4}}))?"),
    _word(rf"(?P<m>{_MONTH})\s+(?:the\s+)?(?P<d>{_ORDINAL})(?:\s+(?P<y>\d{{4}}))?"),
    _word(r"(?:يوم\s+)?(?P<d>\d{1,2})\s+شهر\s+(?P<m>\d{1,2})(?:\s+(?P<y>\d{4}))?"),
)
_DAY_OF_MONTH = _word(r"(?:يوم|on\s+the|the|on)\s+(?P<d>\d{1,2})(?P<suffix>st|nd|rd|th)?|(?P<d2>\d{1,2})(?:st|nd|rd|th)")


# ------------------------------------------------------------------------------------------------ calendar arithmetic
def _calendar(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _coming(month: int, day: int, today: date) -> date | None:
    """That day and month, this year or, when it has passed, next year."""
    found = _calendar(today.year, month, day)
    return found if found is None or found >= today else _calendar(today.year + 1, month, day)


def _day_of_month(day: int, today: date) -> date | None:
    """The next date with that day number (the months that have it)."""
    year, month = today.year, today.month
    for _ in range(3):
        found = _calendar(year, month, day)
        if found is not None and found >= today:
            return found
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return None


def _on_or_after(weekday: int, day: date) -> date:
    return day + timedelta(days=(weekday - day.weekday()) % 7)


def _weekday_date(match: re.Match, today: date, previous: date | None) -> date | None:
    weekday, said = _WEEKDAY_OF[match["day"]], match.groupdict()
    if said["nextweek1"] or said["nextweek2"]:
        saturday = _on_or_after(5, today + timedelta(days=1))
        found = _on_or_after(weekday, saturday)
    elif said["second"]:
        found = _on_or_after(weekday, previous + timedelta(days=1)) if previous is not None and previous >= today else \
            _on_or_after(weekday, today + timedelta(days=1)) + timedelta(days=7)
    elif said["next1"] or said["next2"]:
        found = _on_or_after(weekday, today + timedelta(days=1))
    else:
        found = _on_or_after(weekday, today)
        if said["number"]:                                       # "الخميس 31": only when that date is a Thursday; else the number is ignored
            numbered = _day_of_month(int(said["number"]), today)
            found = numbered if numbered is not None and numbered.weekday() == weekday else found
    return found + timedelta(days=1) if said["past"] else found


# ------------------------------------------------------------------------------------------------ reading
def _dated(text: str, today: date) -> tuple[date | None, str] | None:
    """(date or None when it is not a real one, the rest of the text) when the text names a day AND its month."""
    for match in (_ISO.search(text), _SLASHED.search(text)):
        if match:
            break
    else:
        text = normalize(text)
        match = next((m for m in (pattern.search(text) for pattern in _WITH_MONTH) if m), None)
        if match is None:
            return None
    day, month = int(re.match(r"\d+", match["d"]).group()), match["m"]
    month = int(month) if month.isdigit() else _MONTHS[month]
    found = _calendar(int(match["y"]), month, day) if match["y"] else _coming(month, day, today)
    return found, normalize(text[:match.start()] + " " + text[match.end():])


def _counted(match: re.Match) -> int | None:
    """The number of days of "بعد 3 ايام" / "in 2 weeks" (None: it is not a count of days, or more than 90)."""
    number = int(match[1]) if match[1] else _COUNT_WORDS[match[2]]
    dual, unit = match[3], match[4] or ""
    if match[2] == "يوم" and re.match(r"\s+ال", match.string[match.end():]):
        return None                                              # "بعد يوم الجمعة": after Friday, not after one day
    if dual:                                                     # يومين / اسبوعين say the number and the unit
        days = 2 if dual == "يومين" else 14
    elif unit.startswith(("اسب", "اسا", "week")) or match[2] in ("اسبوع", "اسبوعين"):
        days = number * 7
    elif unit or match[2] in ("يوم", "يومين"):
        days = number
    else:
        return None
    return days if 0 < days <= MAX_OFFSET_DAYS else None


def _weekdays(text: str, today: date, previous: date | None) -> tuple[set[date], bool, str]:
    """(the days named by weekday, whether one was only a limit, the rest of the text)."""
    found, limited, rest = set(), False, text
    for match in _NAMED_DAY.finditer(text):
        rest = rest.replace(match.group(0), " ", 1)
        if match["refused"]:
            continue
        if match["limit"]:
            limited = True
            continue
        found.add(_weekday_date(match, today, previous))
    return found, limited, rest


# "ل" written onto the day it leads to: "لبعد بكرة" was read as "بكرة" (its "بعد" was not seen), and "للخميس" as nothing
_FOR = re.compile(r"(?<!\S)ل(?=(?:بعد|بكر|بوكر|يوم|غد|النه|انه|اول|أول|اخر|آخر|\d))")
_FOR_THE = re.compile(r"(?<!\S)لل(?=(?:سبت|[اأ]?حد|[اإ]?تنين|[اإ]?ثنين|تلات|ثلاث|[اأ]ربع|خميس|جمع)\w*(?!\S))")


def _read(value: str | None, today: date, previous: date | None) -> tuple[date | None, str]:
    """(the day, the words that were not part of it)."""
    text = _FOR_THE.sub("ال", _FOR.sub("", to_ascii_digits(franco_to_arabic(str(value or "")))))
    dated = _dated(text, today)
    if dated is not None:
        named, rest = dated
        weekdays, _, rest = _weekdays(rest, today, previous)
        if named is None or any(day.weekday() != named.weekday() for day in weekdays):
            return None, rest
        return named, rest
    text = normalize(text)
    match = _COUNTED.search(text)
    if match and (days := _counted(match)) is not None:
        return today + timedelta(days=days), text[:match.start()] + text[match.end():]
    for pattern, offset in _RELATIVE:
        if match := pattern.search(text):
            return today + timedelta(days=offset), text[:match.start()] + text[match.end():]
    days, limited, rest = _weekdays(text, today, previous)
    if days or limited:
        return (None if limited else min(days)), rest
    if match := _DAY_OF_MONTH.search(rest):
        number = int(match["d"] or match["d2"])
        return _day_of_month(number, today) if 1 <= number <= 31 else None, rest[:match.start()] + rest[match.end():]
    if match := _FIRST_AVAILABLE.search(rest):
        return today, rest[:match.start()] + rest[match.end():]
    return None, rest


def resolve_date(value: str | None, *, today: date | None = None, previous: date | None = None) -> date | None:
    """The day the text names, or None. ``previous``: the day being discussed, for "the one after it"."""
    return _read(value, today or cairo_today(), previous)[0] if value else None


_FILLER = frozenset(normalize("يوم ال ده دي on this the of at في").split())


def resolve_date_reply(value: str | None, *, today: date | None = None, previous: date | None = None) -> date | None:
    """The day of a message that is ONLY a day ("بكرة", "يوم الخميس الجاي", "20/8"). A sentence that contains one ("احجزلي بكرة عند دكتور
    احمد", "مفيش حد يوم الخميس") goes to the planner."""
    if not value:
        return None
    found, rest = _read(value, today or cairo_today(), previous)
    return found if found is not None and all(word in _FILLER for word in rest.split()) else None


def without_day(text: str) -> str:
    """The text without the day it names ("بكرة بعد العصر" -> "بعد العصر"); unchanged when it names none."""
    found, rest = _read(text, cairo_today(), None)
    return " ".join(word for word in rest.split() if word not in ("يوم", "على", "علي")) if found is not None else text
