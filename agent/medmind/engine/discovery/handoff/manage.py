"""Rescheduling and cancelling from the Global AI chat (decision D1).

Global decides only two things, in code: that the patient wants to change or cancel an appointment they ALREADY have, and at which
place. Everything else (phone, one-time code, which appointment, new time, confirmation, the write) is the existing booking engine's
cancel / reschedule flow for that place, reached through the same handoff bridge as a booking. An appointment belongs to one
provider, so the place has to be known before anything can be looked up.

Which appointment is meant, the strongest first: the booking number the patient wrote; the place, the doctor or the kind ("حجز المعمل") the
patient named; what this conversation itself booked. A number or a kind that fits nothing known is ASKED about: the place chosen last, or the
last booking, never stands in for it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field

from medmind.entity_ids import EntityId
from medmind.entity_resolution import to_ascii_digits
from medmind.engine.discovery.choice.identity import normalize
from medmind.engine.discovery.handoff.links import HandoffLink

ManageKind = Literal["cancel", "reschedule", "view"]
MAX_FOUND = 10                        # appointments of a mobile listed at once, the nearest first
LAB_ORG_TYPE = "diagnostic_lab"
MAX_LISTED = 8


class FoundBooking(BaseModel):
    """One appointment of a mobile that was proved, as it is listed. Kept in the sealed conversation only while the choice is open."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider_id: EntityId
    reference: str = Field(min_length=1, max_length=60)
    lab: bool = False
    place: str | None = Field(default=None, max_length=400)
    doctor: str | None = Field(default=None, max_length=400)
    service: str | None = Field(default=None, max_length=600)
    day: str = Field(max_length=10)
    at: str = Field(max_length=5)
    status: str | None = Field(default=None, max_length=20)


class ManageRequest(BaseModel):
    """What the Global session remembers while it is still finding out which place the appointment is at."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: ManageKind
    candidates: tuple[EntityId, ...] = Field(default=(), max_length=MAX_LISTED)    # numbered as listed in the last question
    asked: int = Field(default=1, ge=1, le=3)
    reference: str | None = Field(default=None, max_length=60)        # the booking number the patient gave, not known here
    wanted: Literal["doctor", "lab"] | None = None                     # "the laboratory booking"
    # by a number this conversation did not make (turn/by_reference.py): what is being asked for, wrong codes so far, and the real step when the number
    # and the mobile fitted an appointment. ``link`` is server-side only: nothing the patient sees tells whether it is there
    # without a number (turn/by_mobile.py): the mobile, its code, whose appointments they are when the mobile is shared, and which one
    step: Literal["place", "phone", "code", "identity", "choose"] = "place"
    found: tuple[FoundBooking, ...] = Field(default=(), max_length=MAX_FOUND)
    picked: int | None = Field(default=None, ge=0, lt=MAX_FOUND)
    wrong: int = Field(default=0, ge=0, le=20)
    link: HandoffLink | None = None
    new_day: str | None = Field(default=None, max_length=10)            # the new time that was asked for with the wish ("... لبعد بكرة الساعة 5"): kept until its
    new_time: str | None = Field(default=None, max_length=60)          # place's own step takes it over, whatever is asked in between (the place, the mobile, the code)
    confirm_cancel: bool = False            # not used any more (laboratory times can be moved); kept so a conversation stored before is still readable


class BookedHere(BaseModel):
    """An appointment this conversation made: its number and its place, so that a change or a cancellation goes to the right one. Never shown, and it
    opens nothing: the place still sends its own code to the mobile of the appointment."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: str = Field(min_length=1, max_length=60)
    provider_id: EntityId
    kind: Literal["doctor", "lab"] = "doctor"
    doctor: str | None = Field(default=None, max_length=200)
    status: Literal["booked", "cancelled"] = "booked"
    earlier: tuple[str, ...] = Field(default=(), max_length=5)          # its numbers before it was moved


MAX_BOOKED = 10


def after_operation(booked: Sequence[BookedHere], *, operation: str, provider_id: str, kind: str, reference: str | None, before: str | None = None,
                    doctor: str | None = None) -> tuple[BookedHere, ...]:
    """The list after a write that was confirmed."""
    kept = list(booked)
    if not reference:
        return tuple(kept)
    if operation == "book" or not any(str(i.provider_id) == str(provider_id) and i.reference in (reference, before) for i in kept):       # one made before this conversation is known from now on
        earlier = (before,) if operation == "reschedule" and before and before != reference else ()
        kept.append(BookedHere(reference=reference, provider_id=provider_id, kind=kind, doctor=doctor, status="cancelled" if operation == "cancel" else "booked", earlier=earlier))
    else:
        for i, item in enumerate(kept):
            if str(item.provider_id) != str(provider_id) or item.reference not in (reference, before):
                continue
            kept[i] = item.model_copy(update={"status": "cancelled"} if operation == "cancel" else
                                      {"reference": reference, "earlier": (*item.earlier, item.reference)[-5:] if item.reference != reference else item.earlier})
    return tuple(kept[-MAX_BOOKED:])


# "APT-261226-AB12CD34", also with spaces or without the dashes; a laboratory booking has the same form
_REFERENCE = re.compile(r"(?<![A-Za-z0-9])((?:APT|LAB)(?:\s*[-–—_]\s*[A-Za-z0-9]{3,8}\s*[-–—_]\s*[A-Za-z0-9]{4,12}|[\s\-–—_]*\d{6}[\s\-–—_]*[0-9A-F]{8}))(?![A-Za-z0-9])", re.IGNORECASE)


def _plain(reference: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", to_ascii_digits(reference).upper())


def reference_in(message: str) -> str | None:
    """The booking number written in the message, as it is stored."""
    found = _REFERENCE.search(to_ascii_digits(message))
    if found is None:
        return None
    words = [w for w in re.split(r"[\s_\-–—]+", found.group(1).upper()) if w]
    plain = "".join(words)
    return "-".join(words) if len(words) == 3 else f"{plain[:3]}-{plain[3:9]}-{plain[9:]}"


def without_reference(message: str) -> str:
    return _REFERENCE.sub(" ", to_ascii_digits(message))


def same_reference(one: str | None, other: str | None) -> bool:
    return bool(one and other) and _plain(one) == _plain(other)


def booked_as(reference: str, booked: Sequence[BookedHere]) -> BookedHere | None:
    return next((b for b in reversed(booked) if any(same_reference(reference, r) for r in (b.reference, *b.earlier))), None)


_LAB_WORDS = re.compile(r"\b(?:ال|لل|بال)?(?:معمل|مختبر|تحليل|تحاليل)\w*|\b(?:lab|laboratory|tests?|ta7(?:lil|alil)|ma3mal)\b")
_DOCTOR_WORDS = re.compile(r"\b(?:ال|لل|بال)?(?:دكتور|دكتوره|كشف|عياده)\b|\b(?:doctor|dr|clinic|consultation|doktor)\b")


def kind_wanted(message: str) -> str | None:
    """"حجز المعمل" or "ميعاد الدكتور"; None when neither or both are said."""
    text = normalize(message)
    lab, doctor = bool(_LAB_WORDS.search(text)), bool(_DOCTOR_WORDS.search(text))
    return "lab" if lab and not doctor else "doctor" if doctor and not lab else None


_LAST = re.compile(r"\b(?:اخر|الاخير\w*)\b|\b(?:last|latest|a5er|akher)\b")
_FIRST = re.compile(r"\b(?:اول|الاول\w*)\b|\bfirst\b")


def own_bookings_meant(message: str, booked: Sequence[BookedHere]) -> list[BookedHere]:
    """This conversation's own appointments that fit what the message says; all of them when it says nothing about which."""
    left = [b for b in booked if b.status == "booked"]
    kind, said = kind_wanted(message), set(normalize(message).split())
    if kind is not None:
        left = [b for b in left if b.kind == kind]
    by_name = [b for b in left if b.doctor and any(w in said for w in _tokens(b.doctor) if len(w) > 2)]
    left = by_name or left
    if len(left) > 1 and _LAST.search(normalize(message)):
        return left[-1:]
    if len(left) > 1 and _FIRST.search(normalize(message)):
        return left[:1]
    return left


@dataclass(frozen=True, slots=True)
class Intent:
    kind: ManageKind
    explicit: bool      # names an appointment the patient already has ("my booking", "حجزي", "reschedule"), not the choice in progress


@dataclass(frozen=True, slots=True)
class Place:
    id: str
    name: str
    name_ar: str | None
    org_type: str

    def shown(self, language: str) -> str:
        return (self.name_ar or self.name) if language == "ar" else self.name


# ---------------------------------------------------------------------------------------------- the intent (patterns on normalize())
_NOUN = r"(?:ال)?(?:حجز\w*|ميعاد\w*|معاد\w*|موعد\w*|مواعيد\w*|كشف\w*)|\b(?:7agz\w*|hagz\w*|m(?:i|e|a|ee)?3ad\w*|maw3ed\w*)\b|\b(?:appointments?|bookings?|reservations?|visit)\b"
_POSSESSIVE = (r"\b(?:حجزي|ميعادي|معادي|موعدي|كشفي|الحجز|بتاعي|بتاعتي)\b|\bاللي (?:انا )?حجزت\w*|\bmy\b|\bi (?:booked|made)\b|\b(?:bt|bet)a3[iy]\w*|\b(?:7agz|hagz|m(?:i|e|a|ee)?3ad)[iy]\b"
               r"|\bحجز (?:عندكم|قديم|سابق)\b")
_CANCEL = r"(?:\b(?:[اتن]?لغي\w*|الغا\w*)|\b2?[aeint]?l(?:gh|8)[aeiy]\w*|\bcancel(?:l?ed|l?ing|lation)?\b)"
_WANT = r"(?:\b(?:عايز|عايزه|عاوز|عاوزه|محتاج|محتاجه|ممكن|اريد|3ay[ez]z?\w*|3aw[ez]z?\w*|momken)\b|\b(?:want|need|like) to\b|\bcan you\b|\bplease\b|\bلو سمحت\b)"
_MOVE = (r"(?:\b(?:اغير|نغير|تغير|تغيير|غيرلي|اجل|ااجل|ناجل|تاجل|تاجيل|اجلي|انقل|ننقل)\w*|\b(?:change|move|postpone|delay|shift)\b"
         r"|\b2?[an]?(?:gh|8)a?y[ae]?r\w*|\b2?[an]a?2?a?g[ae]l\w*|\bخلي(?:لي)? (?=(?:ميعادي|معادي|موعدي|حجزي)\b)"
         r"|(?:^|\b(?:عايز|عايزه|عاوز|عاوزه|ممكن|طب|طيب|سمحت|فضلك|لا) )غير (?=(?:ال)?(?:ميعاد|معاد|موعد|حجز))|\bغير (?=(?:ميعادي|معادي|موعدي|حجزي|الحجز)))")
_NOT = (r"\b(?:مش|ما|لا|من غير|بدون|m[eio]?sh|don t|do not|dont|not)\b(?:\s+\w+){0,2}\s+(?:" + _CANCEL + "|" + _MOVE + ")"
        r"|\bمت(?:لغي|غير|اجل)\w*"
        r"|سياس|رسوم|غرامه|مصاريف|\bpolicy\b|\bfees?\b|\bcharges?\b|\brefund"
        r"|\bلو (?:ا?لغيت|اجلت|غيرت)|\bif i (?:cancel|change|reschedule)"
        r"|فلتر|\bfilter|\bsearch\b|البحث|\bمن اجل\b")


def manage_intent(message: str) -> Intent | None:
    """"الغي حجزي", "عايز أأجل ميعادي", "cancel my appointment", "I need to reschedule". Questions about the policy, refusals
    ("don't cancel") and another search are not it. A bare "cancel" / "الغي" answers a question and is left to it."""
    text = normalize(message)
    if not text or len(text) > 300 or re.search(_NOT, text):
        return None
    numbered = reference_in(message) is not None                       # "الغي APT-261226-AB12CD34" names an appointment the patient has
    noun = numbered or re.search(_NOUN, text)
    mine = numbered or bool(re.search(_POSSESSIVE, text))
    if re.search(r"\breschedul\w*", text):
        return Intent("reschedule", True)
    if re.search(_CANCEL, text) and (noun or re.search(_WANT + r".{0,30}" + _CANCEL, text)):
        return Intent("cancel", mine)
    if noun and re.search(_MOVE, text) and (mine or re.search(r"\b(?:ا?اجل|ناجل|تاجل|تاجيل)\w*|\b2?[an]a?2?a?g[ae]l\w*|\bpostpone\b", text)):
        return Intent("reschedule", True)
    if noun and re.search(_MOVE, text) and not re.search(r"\b(?:دكتور|مكان|عياده|مستشفي|معمل|doctor|place|clinic|hospital|lab) (?:تاني|تانيه|غير)\b|\banother (?:doctor|place|clinic|hospital|lab)\b", text):
        return Intent("reschedule", False)                             # "عايز أغير الميعاد", "غير ميعاد الدكتور": of a booking, unless a time is being chosen (``of_a_booking``)
    return None


def of_a_booking(intent: Intent, message: str, context: Any) -> bool:
    """A wish that does not say "my booking" is about one when nothing is being chosen now, or when it names one this conversation made. Without this such a
    message waited for the language model, and a slow model ended the turn."""
    if intent.explicit or context is None or getattr(context, "manage", None) is not None:
        return True
    if kind_wanted(message) and own_bookings_meant(message, context.booked):
        return True
    choosing = context.selected_option_id is not None or context.displayed_slots is not None
    if intent.kind != "reschedule":
        return not choosing
    looking = choosing or context.last_list is not None or context.pending_question is not None or \
        context.criteria.booking_type != "discovery" and not any(b.status == "booked" for b in context.booked)
    return not looking


_TARGET = re.compile(r"(?:^|\s)(?=لل\S|ل(?:بعد|بكر|يوم|غد|الساع|ساع|\d)|(?:الي|الى|إلى|to|le|li)\s|خليه|خليها)", re.IGNORECASE)
_SOURCE = re.compile(r"(?:^|\s)(?:من|from)\s", re.IGNORECASE)
_CLOCK = re.compile(r"\b(?:الساعه|الساعة|ساعه|ساعة|at)\b|\d{1,2}(?::\d{2})?\s*(?:am|pm|الصبح|الضهر|الظهر|العصر|المغرب|بالليل|مساء|صباحا)|\d{1,2}:\d{2}", re.IGNORECASE)
_MOBILE = re.compile(r"(?:\+?2)?01\d{9}")


def wanted_when(message: str) -> tuple[str | None, str | None]:
    """(the new day as a date, the new time in the patient's words) of "عايز أغير ميعادي لبعد بكرة الساعة 5". "من الخميس للسبت" leads to Saturday. Read by the
    readers of every other step; what they are not sure of is not kept, and the step asks for it."""
    from medmind.resolvers.date import resolve_date, without_day
    from medmind.resolvers.franco import franco_to_arabic
    from medmind.resolvers.time import resolve_time_candidates

    def read(text: str) -> tuple[str | None, str | None]:
        day = resolve_date(text)
        rest = without_day(text) if day is not None else text
        clock = _CLOCK.search(rest)
        said = rest[clock.start():].strip(" .،,؟?!")[:60] if clock else None
        return (day.isoformat() if day is not None else None), (said if said and resolve_time_candidates(said) else None)

    text = _MOBILE.sub(" ", franco_to_arabic(without_reference(message)))
    for start in reversed([m.start() for m in _TARGET.finditer(text)]):
        tail = re.sub(r"^\s*(?:(?:الي|الى|إلى|to|le|li)\s+|خليه\S*\s+|ل(?=الساع|ساع)|لل(?=ساع))", " ", text[start:], flags=re.IGNORECASE)
        if len(tail.split()) <= 8 and not re.search(_NOUN, normalize(tail)) and any(found := read(tail)):
            return found
    source = _SOURCE.search(text)
    return read(text[:source.start()] if source and any(read(text[source.start():])) else text)


_MINE = re.compile(r"\b(?:حجوزاتي|مواعيدي|معاديي?|مواعدي|7ogoz?aty|7agozaty|mawa3?3?edy|mawa3idi)\b|\bmy (?:\w+ )?(?:appointments|bookings|reservations)\b"
                   r"|\b(?:عندي|ليا|لي)\s+(?:اي |كام |انهي )?(?:حجوزات|مواعيد)\b|\b(?:ال)?(?:حجوزات|مواعيد) (?:ايه |اللي |الي )*(?:عندي|ليا|بتاعتي)\b|\b(?:appointments|bookings) (?:do i|i) have\b|\bdo i have (?:any )?(?:\w+ )?(?:appointments?|bookings?)\b")
_ONE_MINE = re.compile(r"\b(?:حجزي|ميعادي|معادي|موعدي)\b.{0,12}\b(?:امتي|ايه|فين|الساعه كام|يوم ايه)\b|\b(?:امتي|فين)\b.{0,12}\b(?:حجزي|ميعادي|معادي|موعدي)\b|\b(?:when|where|what) (?:is|s) my (?:appointment|booking)\b"
                       r"|\b(?:عندي|ليا) (?:حجز|ميعاد|معاد)\b.{0,8}\b(?:امتي|ايه|ولا لا)\b|\b(?:mi?3a?di|ma3adi|7agzy)\b.{0,8}\b(?:emta|eh|fein|fen)\b")
_FREE = re.compile(r"\b(?:احجز|نحجز|متاح\w*|فاضي\w*|available|book)\b")


def view_intent(message: str) -> Intent | None:
    """"إيه حجوزاتي؟", "عندي مواعيد إيه", "ميعادي إمتى؟", "show my appointments". What a doctor or a place has free is a search, not this."""
    text = normalize(message)
    if not text or len(text) > 200 or _FREE.search(text) or re.search(_NOT, text) or manage_intent(message) is not None:
        return None
    if _MINE.search(text):
        return Intent("view", True)
    return Intent("view", False) if _ONE_MINE.search(text) else None


def operation_said(message: str) -> str | None:
    """What a word about a listed appointment asks for: "الغي التاني", "غير الأول", "move the second"."""
    text = normalize(message)
    if re.search(_NOT, text):
        return None
    if re.search(_CANCEL, text):
        return "cancel"
    return "reschedule" if re.search(_MOVE, text) or re.search(r"\b(?:غير|غيره|غيري|غيرها|reschedul\w*)\b", text) else None


def found_booking(row: Any, places: Sequence["Place"], language: str) -> FoundBooking:
    """A row of the Backend's list, in the words of the conversation's language."""
    def said(name: str) -> str | None:
        ar, en = row.get(f"{name}_ar"), row.get(f"{name}_en")
        return (en or ar) if language == "en" else (ar or en)

    place = next((p for p in places if p.id == str(row["provider_id"])), None)
    lab = row.get("appointment_kind") == "lab_test"
    tests = [t for ar, en in row.get("tests") or [] if (t := (en or ar) if language == "en" else (ar or en))]
    service = ("، " if language != "en" else ", ").join(tests)[:600] if lab else said("service_name")
    return FoundBooking(provider_id=str(row["provider_id"]), reference=str(row["appointment_reference"]).upper(), lab=lab, place=place.shown(language) if place else said("lab_name"),
                        doctor=None if lab else said("doctor_name"), service=service or None, day=str(row["scheduled_date"])[:10], at=str(row["start_time"])[:5], status=row.get("status"))


def found_text(booking: FoundBooking, language: str, *, plain: bool = False) -> str:
    """One line. ``plain`` (voice): without the booking number."""
    from medmind.engine.discovery.replies.doctor import say_date, say_time

    en = language == "en"
    lang = "en" if en else "ar"
    what = booking.service if booking.lab else booking.doctor or booking.service
    when = (say_date(booking.day, lang) or booking.day, say_time(booking.at, lang) or booking.at)
    parts = [p for p in (what, booking.place, f"{when[0]} at {when[1]}" if en else f"{when[0]} الساعة {when[1]}") if p]
    return (", " if en else "، ").join(parts) + ("" if plain else f" ({booking.reference})")


def pick_found(message: str, found: Sequence[FoundBooking], places: Sequence["Place"]) -> int | None:
    """The one listed appointment the words point at: its number in the list, a name, its place, its kind, its day or its time. Never a guess."""
    from medmind.state.models import AppointmentSnapshot
    from medmind.workflows.appointment_selection import narrow, pick_appointment

    rows = [AppointmentSnapshot(appointment_reference=str(i), kind="lab_test" if b.lab else None, doctor_name=b.doctor or b.place, service_name=b.service, branch_name=b.place if b.doctor else None,
                                scheduled_date=b.day, start_time=b.at) for i, b in enumerate(found)]
    said = re.sub(_CANCEL + "|" + _MOVE + r"|\b(?:غير|غيره|غيري|غيرها|reschedul\w*|عايز|عايزه|ميعاد|حجز|رقم|the|number|appointment|booking)\b", " ", normalize(message))
    index = next((i for text in (message, said) if (i := pick_appointment(text, rows)) is not None), None)
    if index is not None:
        return index
    kind, named = kind_wanted(message), {p.id for p in places_named(message, [p for p in places if p.id in {str(b.provider_id) for b in found}])}
    left = [r for r in rows if kind is None or found[int(r.appointment_reference)].lab == (kind == "lab")]
    left = [r for r in left if str(found[int(r.appointment_reference)].provider_id) in named] if named else left
    if re.search(r"[^\W\d]", message):                                       # a bare number is a place in the list, not an hour
        left = narrow(narrow(left, date_text=message), time_text=message)
    return int(left[0].appointment_reference) if len(left) == 1 and len(rows) > 1 else None


_REFUSED = re.compile(r"\b(?:مش|ما|لا|متلغيش|don t|do not|dont|not|m[eio]?sh)\b(?:\s+\w+){0,2}?\s+(?:" + _CANCEL + "|" + _MOVE + r")|\bمت(?:لغي|غير|اجل)\w*")


def refused(message: str) -> bool:
    """"مش عايز ألغي", "mesh 3ayez alghy", "don't cancel it", with no other wish about the appointment in the message."""
    parts = [normalize(part) for part in re.split(r"[،,.;؛\n]|\bبس\b|\bلكن\b|\bbut\b", message)]
    return any(_REFUSED.search(p) for p in parts) and not any(re.search(_CANCEL + "|" + _MOVE, _REFUSED.sub(" ", p)) for p in parts)


def is_stop(message: str) -> bool:
    return bool(re.fullmatch(r"(?:لا |خلاص |طب |ok )*(?:لا|لأ|لا خلاص|خلاص|سيبها|سيبك|مش مهم|مش عايز|مش عايزه|مش عايز الغي|no|nope|never ?mind|stop|forget it)(?:\s+(?:خلاص|شكرا|thanks))?",
                             normalize(message)))


# ---------------------------------------------------------------------------------------------- which place
_GENERIC = {normalize(w) for w in (
    "مستشفى", "المستشفى", "عيادة", "العيادة", "عيادات", "معمل", "المعمل", "معامل", "مركز", "المركز", "طبي", "الطبي", "تخصصي", "التخصصي",
    "دكتور", "د", "hospital", "clinic", "clinics", "lab", "laboratory", "labs", "center", "centre", "medical", "the", "dr", "al", "el")}


def _tokens(name: str | None) -> list[str]:
    words = normalize(name or "").split()
    return [w for w in words if w not in _GENERIC] or words


_WHEN = re.compile(r"\s(?:يوم|السبت|الاحد|الحد|الاتنين|الاثنين|التلات|الثلاثاء|الاربع|الاربعاء|الخميس|الجمعة|بكرة|بكره|النهاردة|النهارده|(?:satur|sun|mon|tues|wednes|thurs|fri)day|today|tomorrow)\s",
                   re.IGNORECASE)
_IN = re.compile(r"(?:^|\s)(?:في|فى|عند|at|in|fi|fel|3and)\s+", re.IGNORECASE)


def _place_words(message: str) -> list[str]:
    """The words that may be a place's name: after its kind ("معمل المنار"), after "في" / "at", or the whole of a short answer."""
    from medmind.engine.discovery.search.names import quoted_place

    said = " ".join(re.sub(r"[؟?!.,،]", " ", message).split())
    found = [quoted_place(said)]
    for prefix in ("بال", "لل", "ب", "ل", "ف", "و"):                                       # "بمستشفى النور", "لمعمل المنار"
        found += [quoted_place(" ".join(w[len(prefix):] if w.startswith(prefix) and len(w) > len(prefix) + 3 else w for w in said.split()))]
    after = _IN.split(said)
    found += [after[-1]] if len(after) > 1 and len(after[-1].split()) <= 5 else [said] if len(said.split()) <= 5 and manage_intent(message) is None else []
    found = [w for w in found if w and not _WHEN.search(f" {w} ")]                      # "الحد" is Sunday, not a place that sounds like it
    return [w for w in dict.fromkeys(found) if w]


def _match(message: str, places: Sequence[Place]) -> tuple[str, list[Place]]:
    """What the search's own reader of place names makes of it ("الهناء" / "الهنا", "المنار" of "معمل المنار العام", "el manar"): found | which | none."""
    from medmind.engine.discovery.search.names import has_kind_word, match_place

    by_id, unsure = {p.id: p for p in places}, []
    rows = [{"id": p.id, "name": p.name, "name_ar": p.name_ar, "org_type": p.org_type} for p in places]
    for words in _place_words(message):
        match = match_place(words, rows)
        if match.kind == "found":
            return "found", [by_id[str(match.rows[0]["id"])]]
        if match.kind == "which" and not unsure and (has_kind_word(words) or manage_intent(message) is None):
            unsure = [by_id[str(row["id"])] for row in match.rows]
    return ("which", unsure) if unsure else ("none", [])


def places_like(message: str, places: Sequence[Place]) -> list[Place]:
    """Places the message may mean: to ask about, never to choose."""
    kind, found = _match(message, places)
    return found if kind == "which" else []


def places_named(message: str, places: Sequence[Place]) -> list[Place]:
    """The places whose name the message says: the whole name, every distinctive word of it, or what the search reads as that one place."""
    said = f" {normalize(message)} "
    said_words = set(said.split())
    said_words |= {w[1:] for w in said_words if len(w) > 3 and w[0] in "بلفو"}          # "بمستشفى", "لمعمل"
    exact, partial = [], []
    for place in places:
        for name in (place.name, place.name_ar):
            if not name:
                continue
            if f" {normalize(name)} " in said:
                exact.append(place)
                break
            tokens = _tokens(name)
            if tokens and all(t in said_words for t in tokens):
                partial.append(place)
                break
    if exact or partial:
        return exact or partial
    kind, found = _match(message, places)
    return found if kind == "found" else []


_ORDINAL = {normalize(w): n for n, words in enumerate((
    ("1", "واحد", "الاول", "الأولى", "اول", "first", "one"), ("2", "اتنين", "التاني", "التانية", "second", "two"),
    ("3", "تلاتة", "التالت", "التالتة", "third", "three"), ("4", "اربعة", "الرابع", "fourth", "four"),
    ("5", "خمسة", "الخامس", "fifth", "five"), ("6", "ستة", "السادس", "sixth", "six"),
    ("7", "سبعة", "السابع", "seventh", "seven"), ("8", "تمانية", "التامن", "eighth", "eight")), 1) for w in words}


def numbered_choice(message: str, candidates: Sequence[str]) -> str | None:
    words = [w for w in normalize(message).split() if w not in ("رقم", "number", "no", "the", "بتاع")]
    if len(words) != 1:
        return None
    number = _ORDINAL.get(words[0])
    return candidates[number - 1] if number and number <= len(candidates) else None


# ---------------------------------------------------------------------------------------------- the server's words
def _verb(kind: str, language: str) -> str:
    if language == "ar":
        return "تلغي" if kind == "cancel" else "تغير ميعاد"
    return "cancel" if kind == "cancel" else "reschedule"


def do_you_mean_text(language: str, places: Sequence[Place]) -> str:
    if len(places) == 1:
        return f"Do you mean {places[0].shown(language)}?" if language == "en" else f"المقصود {places[0].shown(language)}؟"
    lines = [f"{i}. {p.shown(language)}" for i, p in enumerate(places, 1)]
    return "\n".join(["Which one do you mean?" if language == "en" else "المقصود أنهي مكان فيهم؟", *lines])


def ask_place_text(kind: str, language: str, places: Sequence[Place], *, again: bool = False, reference: str | None = None) -> str:
    lines = [f"{i}. {p.shown(language)}" for i, p in enumerate(places, 1)]
    if language == "ar":
        head = "مش لاقي المكان ده. " if again else ""
        head += f"الحجز رقم {reference} كان في أنهي مكان؟" if reference else "الحجز ده كان في أنهي مكان؟"
        return "\n".join([head, *lines]) if lines else head + " اسم المستشفى أو العيادة أو المعمل يكفي."
    head = "I could not find that place. " if again else ""
    head += f"Where is appointment {reference}?" if reference else f"Where is the appointment you want to {_verb(kind, language)}?"
    return "\n".join([head, *lines]) if lines else head + " Please write the name of the hospital, clinic or laboratory."


def already_cancelled_text(language: str, reference: str) -> str:
    return f"Appointment {reference} is already cancelled. Nothing else was changed." if language == "en" else f"الحجز رقم {reference} ملغي بالفعل، ومفيش حاجة تانية اتغيرت."


def doing_text(kind: str, language: str, place: str, reference: str | None = None) -> str:
    """What is about to be changed, said before anything is asked."""
    if language == "ar":
        return f"تمام، {'هنلغي' if kind == 'cancel' else 'هنغير ميعاد'} الحجز{f' رقم {reference}' if reference else ''} في {place}."
    return f"Sure, let's {'cancel' if kind == 'cancel' else 'reschedule'} your appointment{f' {reference}' if reference else ''} at {place}."


def start_text(kind: str, language: str, place: str, reference: str | None = None) -> str:
    """The engine's own first question of its cancel / reschedule flow, naming the place."""
    lead = doing_text(kind, language, place, reference)
    if language == "ar":
        return f"{lead} ممكن رقم الموبايل اللي اتحجز بيه؟"
    return f"{lead} Please send the mobile number the booking was made with."


def stopped_text(language: str) -> str:
    return "تمام، مفيش حاجة اتغيرت." if language == "ar" else "Okay, nothing was changed."


def unavailable_text(language: str) -> str:
    if language == "ar":
        return "إلغاء وتغيير المواعيد من هنا مش متاح دلوقتي، ومفيش حاجة اتغيرت."
    return "Cancelling or rescheduling from here is not available right now; nothing was changed."
