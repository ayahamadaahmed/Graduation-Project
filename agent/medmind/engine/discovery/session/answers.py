"""
Global AI phase 1 (P1-B): ONE reader for the patient's answer to the question the server just asked.

Install as  agent\\medmind\\global_answer_reader.py  (new file).

The server records the question its last reply asked (PendingQuestion, P1-A). The next message is read HERE as an answer to that
question, before the planner and before the older fixed-phrase readers. Pure functions; no I/O; nothing is chosen, booked or held
here (the existing turn of global_ai does that with its own checks).

What the reader understands, for every kind of question:

  * the answer inside natural framing: courtesy («ممكن», «لو سمحت», «من فضلك», "please", "could you"), action and choice words
    («احجزلي», «عايز», «خليني مع», «هاخد», "I'd like", "I'll take", "book"), leading yes («ايوه التاني») - instead of a word cap;
  * a list number or ordinal (the shared number_reference words), «الأخير» / "last";
  * for times: a clock time ("10", "10:30", "10am", "ten in the morning", «الساعة عشرة الصبح», «12 ونص»), the earliest / latest
    («أقرب ميعاد», «أول ميعاد», «آخر ميعاد», "the earliest", "the latest") and a part of the day (the GA-7 windows: «الصبح»,
    «بعد الضهر», «بالليل», "the afternoon one");
  * a negated change («مش التاني، التالت», "not the second, the third"): the negated entry is never chosen;
  * yes / no / not now / unsure to the booking question, in Egyptian Arabic, Arabic, English, Franco and mixed forms;
  * unsure or "you choose" («مش عارف», «انت اختار», «أي ميعاد», "any") is NEVER a guess: the options again, with help.

It never picks when two or more entries fit (several candidates -> one focused question), and every word of the message must be
explained: a message that also says something new («التاني بكرة») is "not an answer" and goes on exactly as before.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any, Callable, Literal

from medmind.engine.discovery.choice.identity import (
    FILLERS, INDEFINITE_FRANCO, LAST_WORDS, NUMBER_PREFIX, NUMBER_WORDS, ORDINALS, normalize,
)

# ================================================================================================ lexicons (normalized forms)
# courtesy and framing: never an answer by themselves, never a reason to refuse one
COURTESY = frozenset({
    "ممكن", "لو", "سمحت", "سمحتي", "سمحتو", "من", "فضلك", "فضلكم", "يا", "ريت", "بقي", "طيب", "طب", "معلش", "حضرتك", "انا", "بس",
    "كده", "و", "يعني", "please", "pls", "plz", "kindly", "thanks", "thank", "you", "could", "can", "would", "may", "i", "d", "m",
    "ll", "will", "just", "then", "well", "so", "hmm", "um", "let", "s", "lets", "me", "for", "law", "samaht", "momken", "mmkn",
    "شكرا", "مرسي", "متشكر",
})
# choosing / booking verbs and their frame («احجزلي التاني», «خليني مع دكتورة سارة», "I'd like Dr. Sara", "I'll take the 2nd")
ACTION = frozenset({
    "عايز", "عايزه", "عاوز", "عاوزه", "محتاج", "محتاجه", "حابب", "حابه", "نفسي", "خليني", "خلينا", "خليها", "خليه", "خليهولي",
    "مع", "عند", "في", "فى", "اختار", "اختر", "اخترت", "هختار", "نختار", "هاخد", "ناخد", "خد", "اديني", "اديني", "عاوزين", "عايزين",
    "احجز", "احجزلي", "احجزيلي", "احجزلنا", "احجزهولي", "احجزهالي", "احجزي", "نحجز", "هحجز", "حجز", "احجزو",
    "لي", "ليا", "لنا", "لينا", "احجزيه", "احجزه", "ثبت", "ثبتلي", "ثبته", "نثبت", "هات", "هاتلي", "علي",
    "like", "want", "take", "choose", "pick", "select", "go", "with", "book", "reserve", "give", "prefer", "need", "id", "ill",
    "3ayez", "3awez", "a7gez", "ehgez", "khalini", "khalina",
})
YES = frozenset({
    "اه", "ايوه", "ايوا", "ايو", "ايوة", "ماشي", "تمام", "موافق", "موافقه", "اكيد", "طبعا", "نعم", "اوك", "اوكي", "يلا", "ياريت",
    "ok", "okay", "yes", "yeah", "yep", "yup", "sure", "aywa", "aiwa", "ah", "aah", "mashy", "mashi", "tamam", "yalla", "akid",
    "absolutely", "definitely", "fine", "alright", "right", "correct",
})
# the yes words that ONLY say "go on with the booking" («نكمل», «كمل», "confirm", "proceed")
PROCEED = frozenset({
    "نكمل", "كمل", "كملي", "كملو", "كملها", "كمله", "هنكمل", "نكملها", "خلص", "خلصها", "اكد", "تاكيد", "اكمل",
    "confirm", "continue", "proceed", "ahead", "kamel", "nkamel", "nekamel",
}) | {"احجز", "احجزلي", "احجزيلي", "احجزلنا", "احجزهولي", "احجزهالي", "احجزي", "نحجز", "حجز", "احجزو", "book", "reserve",
      "a7gez", "ehgez"}
# what a booking yes may point at («احجز الميعاد ده», "book it", "book this one")
OBJECT = frozenset({"ده", "دي", "دا", "دى", "ديه", "الميعاد", "ميعاد", "المعاد", "معاد", "الموعد", "موعد", "الحجز", "it", "this",
                    "that", "one", "the", "appointment", "slot", "time", "booking", "now", "دلوقتي", "حالا", "عليه", "عليها",
                    "علطول", "على", "طول"})
NO_FIRST = frozenset({"لا", "لاء", "لاا", "no", "nope", "nah", "la2", "laa", "la", "مش"})
NO_ALSO = frozenset({"عايز", "عاوز", "عايزه", "عاوزه", "محتاج", "احجز", "نحجز", "اكمل", "نكمل", "الحجز", "شكرا", "مرسي", "متشكر",
                     "خلاص", "don't", "dont", "do", "not", "want", "to", "book", "thanks", "thank", "you", "need", "it", "continue",
                     "الغي", "الغيه", "الغيها", "cancel", "skip", "stop"})
NEGATORS = frozenset({"مش", "مو", "not", "msh", "mesh", "mish", "isnt", "مش هو", "بلاش", "مبلاش", "dont", "don't"})
# preference words around a change («لا التالت أحسن», "the third instead", «بدله»)
PREFER = frozenset({"احسن", "better", "instead", "بدله", "بدلها", "بداله", "rather", "اولي", "افضل", "بقي"})

# phrases, matched on the normalized message (whole words)
NOT_NOW = tuple(normalize(p) for p in (
    "مش دلوقتي", "مش دلوقت", "مش الوقتي", "مش الوقت", "مش الان", "مش حالا", "مش النهارده", "بعدين", "خليها بعدين", "مش دلوقتى",
    "استنى", "استنا", "استني", "لسه", "مش لسه", "not now", "not yet", "later", "maybe later", "wait", "hold on", "not today",
    "mesh dlwa2ty", "msh dlwa2ty", "msh dlw2ty", "mesh delwa2ty", "ba3dein", "ba3den", "esstana", "lessa",
))
UNSURE = tuple(normalize(p) for p in (
    "مش عارف", "مش عارفه", "معرفش", "ماعرفش", "مش متاكد", "مش متاكده", "مش متأكد", "خليني افكر", "خليني أفكر", "هفكر", "افكر",
    "محتار", "محتاره", "انت اختار", "انتي اختاري", "اختار انت", "اختاري انتي", "اختارلي", "اختارلي انت", "اللي تشوفه",
    "زي ما تحب", "على راحتك", "not sure", "dont know", "don't know", "i don't know", "no idea", "dunno", "let me think",
    "i'll think", "you choose", "you pick", "your choice", "up to you", "you decide", "mesh 3aref", "msh 3arf", "msh 3aref",
    "mesh 3arfa", "enta ekhtar",
))
# "any of them" («أي ميعاد», "any"): also never a guess at a list of times or of doctors / services / branches (the options again);
# at a list of PLACES it is left to the existing reading («أي مكان» = every place, see global_provider_identity)
ANY = tuple(normalize(p) for p in (
    "مش فارقه", "مش فارق", "مش فارقه معايا", "مش فارق معايا", "اي ميعاد", "اي معاد", "اي وقت", "اي حاجه", "اي واحد", "اي واحده", "اي دكتور", "اي فرع", "اي خدمه",
    "any", "anything", "any time", "anytime", "whatever", "either", "doesn't matter", "doesnt matter", "any one", "anyone",
    "ay ma3ad", "ay haga", "ay wa7ed",
))
_INTENSIFIERS = frozenset({"والله", "اصلا", "خالص", "ابدا", "really", "actually", "yet", "right", "at", "all", "khales"})
_PHRASE_FILL = COURTESY | YES | OBJECT | {"خلاص", "انا", "لسه", "شويه", "بس", "ok", "okay"} | NO_FIRST - {"مش"}

# ================================================================================================ times
_CLOCK = re.compile(r"(?<!\d)(\d{1,2})\s*[:.٫]\s*(\d{2})(?!\d)")
_AMPM_GLUED = re.compile(r"(?<![\w])(\d{1,2})(am|pm|a\.m\.|p\.m\.)(?![\w])", re.I)
_EN_HOURS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "eleven": 11, "twelve": 12}
_EN_MINUTES = {"thirty": 30, "fifteen": 15, "forty-five": 45, "fortyfive": 45}
_AR_HOURS = {normalize(w): n for w, n in {
    "واحدة": 1, "وحدة": 1, "اتنين": 2, "اثنين": 2, "تلاتة": 3, "ثلاثة": 3, "اربعة": 4, "أربعة": 4, "خمسة": 5, "ستة": 6, "سبعة": 7,
    "تمانية": 8, "ثمانية": 8, "تسعة": 9, "عشرة": 10, "حداشر": 11, "احداشر": 11, "اتناشر": 12, "اثناشر": 12,
}.items()}
_MINUTE_WORDS = frozenset({"ونص", "وربع", "الا", "ربع", "الاربع", "half", "quarter", "past", "to", "oclock", "o", "clock"})
_TIME_WORD = frozenset({"الساعه", "ساعه", "at", "around", "حوالي", "on"})
_QUALIFIERS = {normalize(w): w for w in (
    "الصبح", "صباحا", "الصباح", "صبح", "الضهر", "الظهر", "العصر", "المغرب", "بالليل", "الليل", "بليل", "المسا", "مساء", "مساءا",
    "بالمسا", "ص", "م", "am", "pm", "morning", "afternoon", "evening", "night", "noon", "tonight",
)}
_QUALIFIER_TO_RESOLVER = {"morning": "الصبح", "afternoon": "الضهر", "evening": "بالليل", "night": "بالليل", "tonight": "بالليل",
                          "noon": "الضهر"}
# the GA-7 parts of the day, normalized (one source: medmind.resolvers.time)
_PART_PHRASES: dict[str, Any] = {}


def _parts_of_day() -> dict[str, Any]:
    if not _PART_PHRASES:
        from medmind.resolvers.time import _PARTS_OF_DAY

        for phrase, window in _PARTS_OF_DAY.items():
            _PART_PHRASES[normalize(phrase)] = window
    return _PART_PHRASES


def _in_window(value: time, window: Any) -> bool:
    start, end = window
    start_t = time(start.hour, start.minute)
    if end is None:
        return value >= start_t
    return start_t <= value < time(end.hour, end.minute)


_EARLIEST = frozenset({"اقرب", "اسرع", "بدري", "earliest", "soonest", "nearest", "closest", "first", "اول", "awel", "a2rab"})
_LATEST = frozenset({"latest", "اخر", "الاخير", "الاخيره", "last", "akher", "a5er", "متاخر"})
_SLOT_NOUNS = frozenset({"ميعاد", "الميعاد", "موعد", "الموعد", "معاد", "المعاد", "مواعيد", "المواعيد", "وقت", "الوقت", "slot", "slots",
                         "time", "times", "appointment", "one", "واحد", "واحده", "حاجه", "available", "free", "متاح", "المتاح", "فاضي",
                         "الفاضي", "اللي", "الي", "هو", "هي", "ده", "دي", "the", "a", "an", "in", "بعد", "عليه", "في", "فى",
                         "el", "al", "ma3ad", "el-ma3ad", "maw3ed", "mi3ad", "wa7ed", "wahed"})


# ================================================================================================ result
@dataclass(frozen=True)
class Reading:
    """
    kind: "pick" (positions: exactly one), "several" (positions: the entries that fit, 2+), "not_listed" (a reference to no entry
          of the list), "out_of_range" (a number outside it: position), "unsure" (the options again, with help), "yes", "no",
          "not_now", "change" (booking question: another entry of the list, see ``slot``), "no_list" (a list reference while no
          list is shown).
    ``excluded``: the entries the patient negated («مش التاني»), never chosen.
    """
    kind: Literal["pick", "several", "not_listed", "out_of_range", "unsure", "yes", "no", "not_now", "change", "no_list"]
    positions: tuple[int, ...] = ()
    position: int | None = None
    excluded: tuple[int, ...] = ()
    slot: "Reading | None" = None
    core: str = ""                      # the message without its framing (what the older readers get)


# ================================================================================================ the frame
def words_of(message: str) -> list[str]:
    """The normalized words of a message; a clock time stays one word ("10:30" -> "10h30"), "10am" -> "10 am"."""
    text = _CLOCK.sub(lambda m: f" {int(m.group(1))}h{m.group(2)} ", str(message or ""))
    text = _AMPM_GLUED.sub(lambda m: f"{m.group(1)} {m.group(2).replace('.', '').lower()}", text)
    text = re.sub(r"\b(i|you|we|they)'(d|ll|m|re|ve)\b", r"\1 \2", text, flags=re.I)
    return normalize(text).split()


def phrase_only(words: list[str], phrases: tuple[str, ...], allowed: frozenset[str] = frozenset()) -> bool:
    """The message is that phrase, with only courtesy / yes / no around it ("لا مش دلوقتي", "مش عارف والله", "not now, thanks")."""
    for phrase in phrases:
        parts = phrase.split()
        for i in range(len(words) - len(parts) + 1):
            if words[i:i + len(parts)] == parts:
                rest = words[:i] + words[i + len(parts):]
                if all(w in _PHRASE_FILL or w in allowed or w in _INTENSIFIERS for w in rest):
                    return True
    return False


# ================================================================================================ list references
def _ordinal_at(words: list[str], i: int) -> int | None:
    """The ordinal word i, with the shared rule: an indefinite ordinal after another word is "another" («ميعاد تاني»)."""
    w = words[i]
    if w not in ORDINALS:
        if w.startswith("و") and w[1:] in ORDINALS and w[1:].startswith("ال"):
            return ORDINALS[w[1:]]
        return None
    if i > 0 and not w.startswith("ال") and not w.isascii() and words[i - 1] not in ("ال", "رقم"):
        prev = words[i - 1]
        if prev not in COURTESY and prev not in ACTION and prev not in YES and prev not in NO_FIRST and prev not in PREFER:
            return -1                                       # «ميعاد تاني», «دكتور تاني»: another one, not the 2nd
    if i > 0 and w.isascii() and w in INDEFINITE_FRANCO and words[i - 1] not in ("el", "al", "the"):
        return -1
    return ORDINALS[w]


def number_words(words: list[str], size: int) -> tuple[set[int] | None, set[int]]:
    """(the list positions the words name by number / ordinal / last, the indexes of the words used), or (None, set()) when the
    words name another one («ميعاد تاني»)."""
    positions: set[int] = set()
    used: set[int] = set()
    i = 0
    while i < len(words):
        w = words[i]
        if w in NUMBER_PREFIX and i + 1 < len(words):
            nxt = words[i + 1]
            if nxt.isdigit() and len(nxt) <= 2:
                positions.add(int(nxt)); used |= {i, i + 1}; i += 2; continue
            if nxt in NUMBER_WORDS:
                positions.add(NUMBER_WORDS[nxt]); used |= {i, i + 1}; i += 2; continue
        ordinal = _ordinal_at(words, i)
        if ordinal == -1:
            return None, set()
        if ordinal is not None:
            positions.add(ordinal); used.add(i)
        elif i + 1 < len(words) and " ".join(words[i:i + 2]) in LAST_WORDS:
            positions.add(size); used |= {i, i + 1}; i += 2; continue
        elif w in LAST_WORDS:
            positions.add(size); used.add(i)
        i += 1
    return positions, used


# ================================================================================================ times of the list
def slot_positions(words: list[str], entries: list[Any]) -> set[int] | None:
    """
    The positions of the shown times these words point at, or None when a word is not explained (the message is not only an
    answer). An empty set: a time or part of the day that no shown entry has. Every signal (number / ordinal, clock time,
    earliest / latest, part of the day) must agree; disagreeing signals give every entry any of them names (a focused question).
    """
    from medmind.resolvers.time import resolve_time_reply_candidates

    size = len(entries)
    words = [w for w in words if w not in COURTESY and w not in ACTION and w not in YES and w not in PREFER]
    if not words:
        return None

    # «آخر» before the noun is "last" («آخر ميعاد»); after it, "another" («ميعاد آخر»)
    for i, w in enumerate(words):
        if w == "اخر" and i > 0 and words[i - 1] in _SLOT_NOUNS - {"في", "فى", "بعد", "the", "a", "an", "اللي", "الي"}:
            return None

    signals: list[set[int]] = []
    used: set[int] = set()

    numbered, number_used = number_words(words, size)
    if numbered is None:
        return None
    # a bare digit alone is a list number inside the list, else a clock time ("11" after 5 times)
    core = [w for w in words if w not in _SLOT_NOUNS]
    bare = len(core) == 1 and core[0].isdigit()
    if bare and 1 <= int(core[0]) <= size and not any(w in _TIME_WORD for w in words):
        return {int(core[0])}
    if numbered and not (bare and number_used == set()):
        signals.append(numbered)
        used |= number_used

    earliest = [i for i, w in enumerate(words) if w in _EARLIEST and i not in used]
    latest = [i for i, w in enumerate(words) if w in _LATEST and i not in used]
    if earliest:
        signals.append({1}); used |= set(earliest)
    if latest:
        signals.append({size}); used |= set(latest)

    # clock time words
    time_idx = [i for i, w in enumerate(words) if i not in used and (
        re.fullmatch(r"\d{1,2}(h\d{2})?", w) or w in _AR_HOURS or w in _EN_HOURS and w != "one" or w in _EN_MINUTES
        or w in _MINUTE_WORDS or (w == "one" and i + 1 < len(words) and words[i + 1] in ("am", "pm", "oclock", "o")))]
    if time_idx:
        qualifier_idx = [i for i, w in enumerate(words) if i not in used and w in _QUALIFIERS]
        pieces = []
        for i in sorted(set(time_idx) | set(qualifier_idx)):
            w = words[i]
            if re.fullmatch(r"\d{1,2}h\d{2}", w):
                hour, minute = w.split("h")
                pieces.append(f"{hour}:{minute}")
            elif w in _EN_HOURS:
                pieces.append(str(_EN_HOURS[w]))
            elif w in _EN_MINUTES and pieces and pieces[-1].isdigit():
                pieces[-1] = f"{pieces[-1]}:{_EN_MINUTES[w]:02d}"
            elif w in _AR_HOURS:
                pieces.append(str(_AR_HOURS[w]))
            elif w in ("half", "quarter", "past", "to", "oclock", "o", "clock"):
                continue
            else:
                pieces.append(_QUALIFIER_TO_RESOLVER.get(w, _QUALIFIERS.get(w, w)))
        said = resolve_time_reply_candidates(" ".join(pieces))
        if not said:
            return None
        times = {time.fromisoformat(c) for c in said}
        signals.append({n for n, e in enumerate(entries, start=1) if e.slot_time in times})
        used |= set(time_idx) | set(qualifier_idx)
    else:
        # a part of the day («الصبح», «بعد الضهر», "the afternoon one")
        parts = _parts_of_day()
        for length in (2, 1):
            for start in range(len(words) - length + 1):
                span = list(range(start, start + length))
                if any(i in used for i in span):
                    continue
                window = parts.get(" ".join(words[start:start + length]))
                if window is not None:
                    signals.append({n for n, e in enumerate(entries, start=1) if _in_window(e.slot_time, window)})
                    used |= set(span)

    leftover = [w for i, w in enumerate(words) if i not in used and w not in _SLOT_NOUNS and w not in FILLERS and w not in _TIME_WORD]
    if leftover or not signals:
        return None
    agreed = set.intersection(*signals)
    if agreed or len(signals) == 1:
        return agreed
    return set().union(*signals)                     # «التاني اللي الساعة 1»: two different entries named -> asked, never guessed


# ================================================================================================ the readers
def _negated(words: list[str], resolve: Callable[[list[str]], set[int] | None]) -> tuple[list[str], set[int]] | None:
    """(the words still wanted, the positions negated) for «مش التاني، التالت» / "not the second, the third"; None: no negated
    list reference (the message is read as it is)."""
    for i, w in enumerate(words):
        if w not in NEGATORS:
            continue
        rest = words[i + 1:]
        for k in range(1, len(rest) + 1):
            negated = resolve(rest[:k])
            if negated:
                wanted = words[:i] + rest[k:]
                if wanted and resolve(wanted) is None and resolve(rest[k:]) is not None:
                    wanted = rest[k:]
                return wanted, negated
        return None
    return None


def read_list_answer(message: str, size: int, resolve: Callable[[list[str]], set[int] | None], *,
                     any_is_unsure: bool = True) -> Reading | None:
    """The answer to a numbered list of ``size`` entries (``resolve``: words -> the positions they name, None if unexplained).
    ``any_is_unsure``: «أي ميعاد» / "any" is read as unsure (the options again); False for a list of places."""
    words = words_of(message)
    if not words or size < 1:
        return None
    if phrase_only(words, UNSURE) or (any_is_unsure and phrase_only(words, ANY)):
        return Reading("unsure")
    lead = 0
    while lead < len(words) and words[lead] in NO_FIRST - {"مش"} | YES | COURTESY:
        lead += 1
    body = words[lead:]
    if not body:
        return None
    negation = _negated(body, resolve)
    excluded: set[int] = set()
    if negation is not None:
        body, excluded = negation
        excluded = {p for p in excluded if 1 <= p <= size}
        if not body or all(w in COURTESY or w in PREFER or w in YES for w in body):
            left = tuple(p for p in range(1, size + 1) if p not in excluded)
            return Reading("several", positions=left, excluded=tuple(sorted(excluded)))   # even one left: asked, never assumed
    found = resolve(body)
    if found is None:
        return None
    if not found:
        return Reading("not_listed", core=" ".join(body))
    outside = sorted(p for p in found if not 1 <= p <= size)
    found = {p for p in found if 1 <= p <= size} - excluded
    if outside and not found:
        return Reading("out_of_range", position=outside[0])
    if len(found) == 1:
        return Reading("pick", positions=tuple(found), position=next(iter(found)), excluded=tuple(sorted(excluded)))
    if len(found) > 1:
        return Reading("several", positions=tuple(sorted(found)), excluded=tuple(sorted(excluded)))
    return Reading("several", positions=tuple(p for p in range(1, size + 1) if p not in excluded), excluded=tuple(sorted(excluded)))


def read_slot_answer(message: str, entries: list[Any]) -> Reading | None:
    """The answer to the numbered times (``entries``: DisplayedSlot, in list order). Any of them ("أي وقت"): the first, which is then asked about."""
    if phrase_only(words_of(message), ANY):
        return Reading("pick", positions=(1,), position=1)
    return read_list_answer(message, len(entries), lambda words: slot_positions(words, entries))


def read_day_answer(message: str, entries: list[Any], *, today: date) -> Reading | None:
    """The answer to the other days offered (``entries``: DisplayedDay): a number, a plain yes when there is one day, the day itself in words
    ("الحد", "يوم 27"), or no. None: anything else, another day too (read as usual)."""
    said = read_booking_answer(message)
    if said is not None and said.kind == "no":
        return said
    if said is not None and said.kind == "yes" and len(entries) == 1:
        return Reading("pick", positions=(1,), position=1)

    def resolve(words: list[str]) -> set[int] | None:
        core = [w for w in words if w not in COURTESY and w not in ACTION and w not in YES and w not in PREFER and w not in ("يوم", "day", "on", "yom")]
        if len(core) == 1 and core[0].isdigit() and 1 <= int(core[0]) <= len(entries):
            return {int(core[0])}
        numbered, used = number_words(core, len(entries))
        if numbered and len(used) == len(core):
            return numbered
        from medmind.resolvers.date import resolve_date_reply

        day = resolve_date_reply(" ".join(core), today=today) if core else None
        return {n for n, e in enumerate(entries, start=1) if e.day == day} or None

    found = read_list_answer(message, len(entries), resolve)
    return found if found is not None and found.kind == "pick" else None


def names_part_of_day(core: str) -> bool:
    """The words of a "not listed" reading are a part of the day («الصبح»), not a clock time (the reply says so)."""
    parts = _parts_of_day()
    words = [w for w in core.split() if w not in COURTESY and w not in ACTION and w not in _SLOT_NOUNS]
    return bool(words) and " ".join(words) in parts or (len(words) == 1 and words[0] in parts)


def read_booking_answer(message: str, entries: list[Any] | None = None) -> Reading | None:
    """
    The answer to «نكمل الحجز؟» / "Shall we continue with the booking?" after a picked time: "yes" («احجزلي», «نكمل», "book it",
    "confirm", «أيوه احجز الميعاد ده»), "no" («لا», «مش عايز أحجز», "no thanks"), "not_now" («مش دلوقتي», «استنى», «لسه», "wait"),
    "unsure" («مش متأكد», «خليني أفكر»), "change" (another time of the same list: «لا خليها الساعة 10:30», «لا التالت أحسن»), or
    None (anything else: read as before). A yes with a not-now («أيوه بس مش دلوقتي») is not now; a yes with a no is unsure.
    """
    words = words_of(message)
    if not words:
        return None
    if entries:
        slot = read_slot_answer(message, entries)
        if slot is not None and slot.kind in ("pick", "several", "not_listed", "out_of_range"):
            return Reading("change", slot=slot)
    if phrase_only(words, NOT_NOW, allowed=YES | PROCEED | NO_ALSO):
        return Reading("not_now")
    if phrase_only(words, UNSURE, allowed=PROCEED | NO_ALSO) or phrase_only(words, ANY):
        return Reading("unsure")
    said_yes = any(w in YES or w in PROCEED for w in words)
    said_no = words[0] in NO_FIRST or any(w in NEGATORS for w in words) or any(w in ("الغي", "الغيه", "الغيها", "cancel") for w in words)
    if said_no:
        if all(w in NO_FIRST or w in NO_ALSO or w in COURTESY or w in OBJECT or w in NEGATORS for w in words):
            return Reading("unsure") if said_yes and words[0] not in NO_FIRST else Reading("no")
        return None
    if said_yes and all(w in YES or w in PROCEED or w in OBJECT or w in COURTESY or w in ACTION for w in words):
        return Reading("yes")
    return None


def frame_free(words: list[str]) -> list[str]:
    """The words without courtesy, action, yes and preference words (what a list's own reader then reads)."""
    return [w for w in words if w not in COURTESY and w not in ACTION and w not in YES and w not in PREFER]


def strip_frame(message: str, *, keep: frozenset[str] = frozenset()) -> str:
    """The message without courtesy, action and yes words (what the older name / ordinal readers then read)."""
    words = words_of(message)
    lead = 0
    while lead < len(words) and (words[lead] in YES or words[lead] in COURTESY):
        lead += 1
    kept = [w for w in words[lead:] if w in keep or (w not in COURTESY and w not in ACTION and w not in PREFER)]
    return " ".join(kept)


# the kind words of a 3E list said alone («الدكتور», "the doctor", «فرع»): every entry fits -> asked, never guessed
KIND_ALONE = {
    "doctor": frozenset({"الدكتور", "دكتور", "الدكتوره", "دكتوره", "doctor", "dr", "the", "د"}),
    "service": frozenset({"الخدمه", "خدمه", "service", "the", "الكشف", "كشف"}),
    "branch": frozenset({"الفرع", "فرع", "branch", "the"}),
}


def is_list_reference(message: str) -> bool:
    """A message that is only a list reference («التاني», "the second one", «رقم 3», «الأخير»), not a bare number."""
    words = [w for w in words_of(message) if w not in COURTESY and w not in ACTION and w not in YES and w not in FILLERS]
    if not words or (len(words) == 1 and words[0].isdigit()):
        return False
    found, used = number_words(words, 99)                 # «الأخير»: the last entry of whatever list (none is shown)
    return bool(found) and len(used) == len(words)


# ================================================================================================ the pending question
def pending_kind_of(response: dict[str, Any], context: Any, *, booking_asked: bool, which_place: bool = False) -> dict[str, Any] | None:
    """
    The question the final reply of a turn asked, from the server's own state of the turn (never from the reply's wording): the
    fields of a PendingQuestion, or None. ``booking_asked``: the turn asked «نكمل الحجز؟» about the picked time.
    """
    from medmind.engine.discovery.choice.providers import choices_are_current
    from medmind.engine.discovery.choice.slots import slots_are_current

    if context is None or getattr(context, "handoff", None) is not None:
        return None
    base = {"for_revision": context.revision, "language": getattr(context, "conversation_language", None)}
    if booking_asked and context.selected_option_id is not None and slots_are_current(context):
        return {**base, "kind": "booking", "option_id": context.selected_option_id}
    if response.get("offer") and getattr(context, "pending_offer", None) is not None:
        return {**base, "kind": "offer"}
    if response.get("slot_choices") and slots_are_current(context):
        return {**base, "kind": "slots"}
    if getattr(context, "last_list", None) == "days" and getattr(context, "displayed_days", None) is not None \
            and "day_choice" in (response.get("pending_filters") or ()):
        return {**base, "kind": "days"}
    if response.get("choices") and choices_are_current(context):
        return {**base, "kind": "choices", "choice_kind": context.displayed_choices.kind}
    if response.get("services") and getattr(context, "last_list", None) == "services" and getattr(context, "displayed_services", None):
        return {**base, "kind": "services"}
    if which_place:
        return {**base, "kind": "which_place"}
    if response.get("displayed_providers") and getattr(context, "last_list", None) == "providers":
        return {**base, "kind": "providers"}
    waiting = response.get("pending_filters") or ()
    if "doctor_of_list" in waiting and getattr(context, "displayed_doctors", None) is not None:
        return {**base, "kind": "doctors"}
    if "service_name" in waiting and getattr(context, "service_options", ()):
        return {**base, "kind": "service_names"}
    if waiting and (response.get("action") == "clarify" or "another_day" in waiting or "search_again" in waiting or any(str(f).startswith("widen:") for f in waiting)):
        about = tuple(str(f) for f in response["pending_filters"] if f not in ("booking_not_available", "availability"))[:12]
        if about:
            return {**base, "kind": "clarify", "about": about}
    return None


def pending_is_current(context: Any, kind: str) -> bool:
    """The recorded question is still the one the patient answers: same search revision, and its list still the current one."""
    from medmind.engine.discovery.choice.providers import choices_are_current
    from medmind.engine.discovery.choice.slots import slots_are_current

    pending = getattr(context, "pending_question", None)
    if pending is None or pending.kind != kind or pending.for_revision != context.revision:
        return False
    if kind == "booking":
        return context.selected_option_id is not None and pending.option_id == context.selected_option_id and slots_are_current(context)
    if kind == "slots":
        return slots_are_current(context)
    if kind == "choices":
        return choices_are_current(context) and context.displayed_choices.kind == pending.choice_kind
    if kind == "offer":
        return getattr(context, "pending_offer", None) is not None
    return True


@dataclass
class Lexicon:
    """The lexicons, for the unit tests (every entry is read as documented)."""
    courtesy: frozenset = COURTESY
    action: frozenset = ACTION
    yes: frozenset = YES
    proceed: frozenset = PROCEED
    no_first: frozenset = NO_FIRST
    not_now: tuple = NOT_NOW
    unsure: tuple = UNSURE
    any_of_them: tuple = ANY
    extra: dict = field(default_factory=dict)
