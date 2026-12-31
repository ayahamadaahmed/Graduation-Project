"""What the receptionist says around a day and a time: short, warm, one question, and never a word about the machinery.

The facts (names, days, times) come from the caller, which read them from the catalog in this turn. No reply here repeats that nothing is
booked yet: the question that ends it says where the conversation stands. No word is aimed at a man or a woman only.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from medmind.engine.discovery.replies.doctor import say_date, say_time

# names that are said with the word after them ("عبد الرحمن", "أبو زيد", "Abd El-Rahman")
_WITH_NEXT = frozenset({"عبد", "أبو", "ابو", "أم", "ام", "بنت", "abd", "abdel", "abdul", "abou", "abu", "aboul", "om", "umm"})
_TITLES = frozenset({"د.", "د", "دكتور", "دكتورة", "دكتوره", "أ.د.", "ا.د.", "dr", "dr.", "prof", "prof."})


_THANKS = ("شكرا", "شكراً", "مرسي", "متشكر", "متشكره", "تسلم", "تسلمي", "thanks", "thank", "you", "thx", "shokran", "shukran", "merci", "اوي", "جدا",
           "جزيلا", "very", "much", "so", "لحضرتك", "ليك")


def said_thanks(message: str) -> bool:
    """The whole message is thanks."""
    from medmind.entity_resolution import normalize

    said = set(normalize(message).split())
    return bool(said) and said <= {normalize(word) for word in _THANKS} and said != {"you"}


def welcome_back(language: str) -> str:
    return "You're welcome. I'm here if anything else is needed." if language == "en" else "العفو. لو فيه أي حاجة تانية أنا موجود."


# a greeting or a wish to book, and nothing else that a reply could take up
_OPENING = ("السلام", "عليكم", "سلام", "سلامو", "عليكو", "ورحمة", "الله", "وبركاته", "اهلا", "أهلا", "اهلين", "وسهلا", "مرحبا", "هاي", "هالو", "الو", "ألو", "صباح", "مساء",
            "الخير", "النور", "الفل", "ازيك", "إزيك", "ازيكم", "عامل", "عاملين", "ايه", "إيه", "يا", "لو", "سمحت", "سمحتي", "سمحتوا", "من", "فضلك", "ممكن", "عايز", "عايزة",
            "عاوز", "عاوزة", "محتاج", "محتاجة", "حابب", "حابة", "اريد", "أريد", "ابغى", "نفسي", "احجز", "أحجز", "نحجز", "حجز", "الحجز", "اعمل", "أعمل", "ميعاد", "معاد", "موعد", "تاخد", "اخد", "آخد",
            "hi", "hello", "hey", "good", "morning", "afternoon", "evening", "salam", "alo", "ahlan", "sabah", "masa2", "masaa", "elkheir", "el", "kheir", "i", "want", "to", "would",
            "like", "need", "can", "could", "book", "booking", "make", "an", "a", "appointment", "please", "3ayz", "3ayez", "3ayza", "3awz", "3awez", "ayez", "a7gez", "ahgez", "mi3ad",
            "me3ad", "ma3ad", "momken", "law", "sama7t", "samaht")


def only_opening(message: str) -> bool:
    """The whole message is a greeting or "عايز احجز": the answer is the receptionist's one question, not a text to compose."""
    from medmind.entity_resolution import normalize

    said = set(normalize(message).split())
    return bool(said) and said <= {normalize(word) for word in _OPENING}


def opening(message: str, language: str, *, first: bool) -> str:
    """Nothing to search yet: thanks are answered; otherwise one question, with a welcome the first time only."""
    if said_thanks(message):
        return welcome_back(language)
    if language == "en":
        return ("Welcome. " if first else "Sure. ") + "Is it for a doctor or a lab test?"
    return ("أهلًا بحضرتك. " if first else "تمام. ") + "الحجز لدكتور ولا تحاليل؟"


def short_name(name: str, others: Sequence[str] = ()) -> str:
    """"د. نرمين" for "د. نرمين عادل": the title and the first name, as a receptionist says it. The full name when another doctor of the same
    place shares it, so it always means one person."""
    def first(full: str) -> str:
        words = full.split()
        lead = 1 if len(words) > 1 and words[0].casefold() in _TITLES else 0
        size = lead + (2 if len(words) > lead + 1 and words[lead].casefold() in _WITH_NEXT else 1)
        return " ".join(words[:size])

    called = first(name)
    return name if any(first(other) == called for other in others if other != name) else called


def clock(value: Any, language: str) -> str:
    return say_time(value if isinstance(value, str) else value.strftime("%H:%M"), language)


def slot_question(*, time_: Any, doctor: str, language: str) -> str:
    """After a time is picked."""
    if language == "ar":
        return f"تمام، معاد حضرتك الساعة {clock(time_, language)} مع {doctor}. نكمل الحجز؟"
    return f"Great, that's {clock(time_, language)} with {doctor}. Shall we continue with the booking?"


def lab_slot_question(*, time_: Any, place: str, language: str) -> str:
    if language == "ar":
        return f"تمام، معاد حضرتك الساعة {clock(time_, language)} في {place}. نكمل الحجز؟"
    return f"Great, that's {clock(time_, language)} at {place}. Shall we continue with the booking?"


def booking_off(*, time_: Any, day: date, place: str, language: str, doctor: str | None = None, again: bool = False,
                another_time: bool = False, lab: bool = False) -> str:
    """Booking from the chat is switched off: said once, with what the patient needs to book at the place itself. ``again``: a second yes;
    ``another_time``: another time picked after it was said."""
    if another_time:
        return (f"الساعة {clock(time_, language)} متاحة كمان، والحجز مع {place} مباشرة." if language == "ar"
                else f"{clock(time_, language)} is free too; please book it with {place} directly.")
    if language == "ar":
        if again:
            return f"الحجز ده لازم يتم مع {place} مباشرة. لو محتاجين نشوف ميعاد أو {'معمل' if lab else 'دكتور'} تاني، أنا موجود."
        return (f"الميعاد متاح: {say_date(day, language)} الساعة {clock(time_, language)}" + (f" مع {doctor}" if doctor else "") +
                f". بس الحجز من هنا مش شغال دلوقتي، وممكن يتم مع {place} مباشرة.")
    if again:
        return f"This booking has to be made with {place} directly. I can still look for another time or {'laboratory' if lab else 'doctor'}."
    return (f"That time is free: {say_date(day, language)} at {clock(time_, language)}" + (f" with {doctor}" if doctor else "") +
            f". Booking from here is not available right now, so please book it with {place} directly.")


def no_times(*, day: date, language: str, days: Sequence[dict[str, Any]], doctor: str | None = None, place: str | None = None,
             at: str | None = None, days_searched: int = 0,
             all_read: bool = True, in_these_hours: bool = False, only_this_day: bool = False, what: str | None = None) -> str:
    """Nobody has a free time on the day asked for: said plainly, then the nearest days that do (``bookable.alternative_days``), apart from it.
    ``days``: at most the ones that will be numbered, the nearest first; an entry of the same day means other hours of it. ``place``: the
    chosen place; ``at``: where the nearest time is, when no place is chosen yet."""
    when, arabic = say_date(day, language), language == "ar"
    who = (f" مع {doctor}" if doctor else f" في {place}" if place else "") if arabic else (f" with {doctor}" if doctor else f" at {place}" if place else "")
    where = "" if not at else f" في {at}" if arabic else f" at {at}"
    of = "" if doctor or not what else f" {what}"
    lead = (f"للأسف مفيش مواعيد{of} متاحة{who} {'في الوقت ده ' if in_these_hours else ''}يوم {when}" if arabic
            else f"Unfortunately there are no{of} appointments{who} {'at that time ' if in_these_hours else ''}on {when}")

    def said(row: dict[str, Any]) -> str:
        at = clock(row["time"], language)
        if row["date"] == day.isoformat():
            return f"نفس اليوم الساعة {at}" if arabic else f"the same day at {at}"
        return f"يوم {say_date(row['date'], language)} الساعة {at}" if arabic else f"{say_date(row['date'], language)} at {at}"

    if len(days) == 1:
        return (f"{lead}. أقرب ميعاد متاح {said(days[0])}{where}. يناسب حضرتك؟" if arabic
                else f"{lead}. The nearest one is {said(days[0])}{where}. Would that suit you?")
    if days:
        lines = [f"{n}. {said(row)[0].upper() + said(row)[1:] if not arabic else said(row)}" for n, row in enumerate(days, start=1)]
        return "\n".join([f"{lead}." + (f"\nأقرب المواعيد المتاحة{where}:" if arabic else f"\nThe nearest ones{where}:"), *lines,
                          "أنهي يوم يناسب حضرتك؟" if arabic else "Which day suits you?"])
    if not all_read:
        return ("معلش، مقدرتش أراجع كل المواعيد دلوقتي. نجرب تاني بعد شوية؟" if arabic
                else "Sorry, I couldn't check all the appointments just now. Shall we try again in a moment?")
    if only_this_day or days_searched < 1:
        return f"{lead}. نشوف يوم تاني؟" if arabic else f"{lead}. Shall we look at another day?"
    after = f" ولا في الـ{days_searched} {'أيام' if days_searched <= 10 else 'يوم'} اللي بعده" if days_searched > 1 else " ولا في اليوم اللي بعده"
    after_en = f" or in the {days_searched} days after it" if days_searched > 1 else " or the day after"
    if place:
        return f"{lead}{after}. نشوف مكان تاني؟" if arabic else f"{lead}{after_en}. Shall we look at another place?"
    return f"{lead}{after}. نشوف يوم تاني؟" if arabic else f"{lead}{after_en}. Shall we look at another day?"


def time_gone(language: str) -> str:
    return "معلش، الميعاد ده اتحجز حالًا." if language == "ar" else "Sorry, that time has just been taken."


def time_not_checked(language: str) -> str:
    return ("معلش، مقدرتش أراجع الميعاد ده دلوقتي. ممكن نختاره تاني بعد لحظات؟" if language == "ar"
            else "Sorry, I couldn't check that time just now. Could you pick it again in a moment?")


def another(kind: str, *, named: str, day: date, language: str) -> str:
    """The patient wants another doctor, service or branch, and on that day there is only this one."""
    when = say_date(day, language)
    if language == "ar":
        return f"المتاح يوم {when} {named} بس. نشوف يوم تاني؟"
    return f"On {when} there is only {named}. Shall we look at another day?"
