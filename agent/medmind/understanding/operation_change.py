"""
Which appointment operations a patient ASKS for, and which they say they do NOT want.

detect_operations() looks for words only, so "don't cancel it, move it" read as a request to cancel, and the Arabic
"متلغيش الحجز، غيره بدل ما تلغيه" as no request at all. The tool-plan validator uses this reading to decide whether a
model may leave the flow in progress; nothing here chooses an operation, confirms anything or writes anything.
"""
from __future__ import annotations

import re


# plain wording of each operation (a word list, not a model); read_operation_change() below is what the validator uses
_BOOK_SIGNALS = ("احجز", "أحجز", "حجز جديد", "book ", "new appointment")
_CANCEL_SIGNALS = ("الغي", "ألغي", "الغاء", "إلغاء", "cancel")
_RESCHEDULE_SIGNALS = ("غير الميعاد", "غيّر الميعاد", "غيره لل", "غيرها لل", "أجل", "أجّل", "reschedule", "move appointment",
                       "change appointment")


def detect_operations(message: str) -> set[str]:
    """The operations whose plain wording appears in a (lower-cased) message."""
    return {name for name, signals in (("appointment.create", _BOOK_SIGNALS), ("appointment.cancel", _CANCEL_SIGNALS),
                                       ("appointment.reschedule", _RESCHEDULE_SIGNALS)) if any(s in message for s in signals)}


_A = "[اأإآ]"
_MARKS = re.compile(r"[ً-ٰٟـ]")                      # harakat and tatweel
_START = r"(?<!\w)(?:[وف])?"

# a cancel word: الغي، تلغيه، هلغي، اتلغي، الالغاء، لغيت ...  (not لغة، غالي، لغاية، بلغني)
_CANCEL_AR = rf"(?:(?:ال)?(?:[هح])?(?:{_A}|ت|ن|ي|{_A}ت|يت|تت)لغ(?:ي|و|{_A}ء)\w*|لغي\w*)"
# a change / move word: غيره، اغيرها، تأجله، انقله ...
_CHANGE_AR = (rf"(?:ال)?(?:[هح])?(?:{_A}|ت|ن|ي|{_A}ت|يت|تت)?"
              rf"(?:(?:غي[ّ]?ر|{_A}?جل|نقل)(?:ه|ها|و|ي|يه|يها|يلي|ولي|هولي|لي|هالي)?|(?:تغيير|ت{_A}جيل)(?:ه|ها)?)(?!\w)")
_CHANGE_WORD = re.compile(rf"(?<!من ){_START}{_CHANGE_AR}|\b(?:change|move|reschedul|postpon|shift|push)\w*")

# "not / don't / instead of / without" directly before the word (only a few "I want to" words may stand between)
_NOT_AR = (rf"{_START}(?:مش|موش|بلاش|بدل|من غير|مفيش داعي|مافيش داعي|(?:ما ?|م)ع[{_A[1:-1]}]?[يو]?ز\w{{0,3}}ش|"
           rf"(?:ما ?|م)ع[او][يز]\w{{0,3}}ش|لا {_A}ريد|لا {_A}رغب في|لن)"
           rf"(?: (?:ما|لازم|داعي|ع{_A}يز\w{{0,2}}|ع{_A}وز\w{{0,2}}|حابب|حابه|حابة|ناوي\w?|محتاج\w?|{_A}ن|{_A}ني|{_A}نك|{_A}نا|خالص|بقى|بقي))*"
           r" (?:ل)?")
_NOT_EN = (r"\b(?:do ?n[o']?t|don’t|does ?n[o']?t|not|never|without|instead of|rather than|no need to|no longer)\b"
           r"(?: (?:want|wanna|need|wish|going|mean|meant|to|you|i|we|please|actually|really|be|have))* ")

_NEGATED = {
    "appointment.cancel": [
        re.compile(rf"{_START}(?:م{_A} ?|ما ?|م)(?:{_A}|ت|ن|ي)?لغ[^\s،,.؟?!]{{0,8}}ش(?!\w)"),      # متلغيش، ما تلغهوش
        re.compile(rf"{_NOT_AR}{_CANCEL_AR}"),                                                       # مش عايز ألغي، بدل ما تلغيه
        re.compile(rf"{_START}لا ت?لغ[يو]?\w*|{_START}لا تقم ب{_A}لغ{_A}ء"),                           # لا تلغ
        re.compile(_NOT_EN + r"cancel\w*"),
    ],
    "appointment.reschedule": [
        re.compile(rf"{_START}(?:ما ?|م)(?:{_A}|ت|ن|ي)(?:غي[ّ]?ر|{_A}?جل|نقل)[^\s،,.؟?!]{{0,8}}ش(?!\w)"),   # متغيرش
        re.compile(rf"{_NOT_AR}{_CHANGE_AR}"),
        re.compile(rf"{_START}لا ت(?:غي[ّ]?ر|{_A}?جل|نقل)\w*"),
        re.compile(_NOT_EN + r"(?:change|move|reschedul|postpon|shift)\w*"),
    ],
}

_MANAGING = ("appointment.cancel", "appointment.reschedule")


def read_operation_change(message: str, active_capability: str | None) -> tuple[set[str], set[str]]:
    """(requested, negated). An operation only spoken of with "not" in front of it is never in ``requested``."""
    text = " ".join(_MARKS.sub("", str(message or "").lower()).split())
    negated: set[str] = set()
    for operation, patterns in _NEGATED.items():
        for pattern in patterns:
            text, found = pattern.subn(" ؛ ", text)
            if found:
                negated.add(operation)
    requested = detect_operations(" ".join(text.split()))
    # "don't cancel, change it": while cancelling or rescheduling, the change word left over means reschedule. Not while a
    # NEW booking is being made, where "change it" means changing the draft.
    if ("appointment.cancel" in negated and "appointment.reschedule" not in negated
            and active_capability in _MANAGING and _CHANGE_WORD.search(text)):
        requested.add("appointment.reschedule")
    return requested, negated - requested
