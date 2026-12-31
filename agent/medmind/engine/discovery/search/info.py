"""p50: grounded answers to information questions about the places of a Global AI conversation (Phase 1, Global AI).

Install as  agent\\medmind\\global_info.py.

"موجودين فين؟" after a list of hospitals, "ايه التخصصات اللي في مستشفى النور؟", "عايز التخصصات اللي موجودة فيها", "طيب والدكاترة؟":
the patient asks ABOUT places, not for a booking. Live (Gradio, p49) these were answered with "doctor, hospital, clinic or lab?",
with a doctor booking at that hospital ("which specialty, which day?") or with "not available", because the planner could only say
"search" or "clarify" and the route had no answer that is not a search or a booking step.

What this module does:
  * reads the question: the planner's ``info_topic`` / ``info_target`` / ``provider_reference`` first (the model understands the
    language); the same fixed word lists the server already uses elsewhere only as a safety net when the planner returned nothing
    usable for a message that is plainly such a question, and never over a booking, a day, a time or a specialty search;
  * finds WHICH places: a place named in the message (the list shown, the subject, then the public catalog by its official name),
    "they" = the places of the last list, "it" = the one place being talked about (the subject, then the chosen place, then a list
    of one); when that is not clear it asks which, with the numbers the patient already read;
  * answers from the public, read-only catalog through the existing Global tools only: branches and governorates
    (list_global_provider_branches), specialties and doctors (search_global_doctors with provider_id), services and tests
    (search_global_services with provider_id). Opening hours, phone numbers, prices and insurance are not published through the
    public tools: the answer says so and offers what is published. Nothing is invented, counted or guessed;
  * never chooses a place, never changes the search criteria, never starts or changes a booking: the caller stores only the subject.

No patient data is read or written. Logs carry topic names and counts only.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from medmind.engine.discovery.choice.identity import FILLERS, normalize, resolve_provider_reference

logger = logging.getLogger("uvicorn.error")

TOPICS = ("locations", "specialties", "doctors", "services", "lab_tests", "working_hours", "contact", "prices", "insurance")
UNPUBLISHED = frozenset({"working_hours", "contact", "prices", "insurance"})
MAX_PLACES = 8                 # the most places one answer describes (a list is at most this long here)
MAX_PLACES_DETAILED = 4        # specialties of several places: one line each, at most this many
MAX_BRANCHES = 3               # branches named per place
MAX_ITEMS = 12                 # specialties, doctors, services or tests named for one place
DOCTOR_TYPES = ("clinic", "hospital", "medical_center")


# ================================================================================================ the question
def _word(word: str) -> str:
    """A normalized word without a leading "و" (and) or "ال" (the): "والدكاترة" and "الدكاتره" are "دكاتره"."""
    if word.startswith("و") and len(word) > 3 and _bare(word[1:]) in _ALL_TOPIC_WORDS:
        word = word[1:]
    return _bare(word)


def _bare(word: str) -> str:
    return word[2:] if word.startswith("ال") and len(word) > 4 else word


_TOPIC_WORDS = {
    "locations": {"فين", "مكان", "مكانها", "مكانه", "مكانهم", "اماكن", "اماكنهم", "عنوان", "عنوانها", "عنوانه", "عنوانهم", "عناوين",
                  "عناوينهم", "موقع", "موقعها", "موقعه", "موقعهم", "مواقع", "مواقعهم", "لوكيشن", "where", "location", "locations",
                  "address", "addresses", "located", "wein", "fein", "fen"},
    "specialties": {"تخصص", "تخصصات", "تخصصاتها", "تخصصاته", "تخصصاتهم", "اقسام", "اقسامها", "اقسامهم", "specialty", "specialties",
                    "speciality", "specialities", "departments", "department"},
    "doctors": {"دكاتره", "دكاترتها", "دكاترتهم", "اطباء", "اطبائها", "doctors", "physicians"},
    "services": {"خدمات", "خدماتها", "خدماته", "خدماتهم", "services"},
    "lab_tests": {"تحاليل", "تحاليلها", "تحاليلهم", "tests"},
    "contact": {"تليفون", "تليفونها", "تليفونهم", "تلفون", "رقمهم", "رقمها", "phone", "contact", "تواصل"},
    "insurance": {"تامين", "insurance"},
    "prices": {"اسعار", "اسعارها", "اسعارهم", "prices"},
}
_ALL_TOPIC_WORDS = set().union(*_TOPIC_WORDS.values()) | {"مواعيد", "ساعات"}
_HOURS_PAIRS = ({"مواعيد", "عمل"}, {"مواعيد", "شغل"}, {"ساعات", "عمل"}, {"opening", "hours"}, {"working", "hours"})
_HOURS_WORDS = {"بتفتحوا", "بتقفلوا", "فاتحين", "قافلين", "بيفتحوا", "بيفتح", "بتفتح", "بيقفلوا", "بيقفل", "بتقفل", "يفتحوا", "يقفلوا"}
_ADDRESS_WORDS = {"عنوان", "عنوانها", "عنوانه", "عنوانهم", "عناوين", "عناوينهم", "address", "addresses"}

# A day, a time, availability or a booking: never an information question (the booking flow reads those)
_BOOKING_WORDS = {
    "احجز", "احجزلي", "نحجز", "هحجز", "حجز", "الحجز", "book", "booking", "appointment", "appointments", "ميعاد", "متاح", "متاحه",
    "متاحين", "available", "availability", "بكره", "بكرا", "النهارده", "انهارده", "النهاردا", "tomorrow", "today", "tonight",
    "السبت", "الاحد", "الاتنين", "التلات", "الثلاثاء", "الاربع", "الاربعاء", "الخميس", "الجمعه", "saturday", "sunday", "monday",
    "tuesday", "wednesday", "thursday", "friday",
}
_BOOKING = frozenset(_bare(normalize(w)) for w in _BOOKING_WORDS)    # compared like the message's words (no "ال")
_PLURAL = {"موجودين", "هم", "فيهم", "عندهم", "بتوعهم", "دول", "they", "them", "their", "these", "those", "all", "كلهم"}
_SINGULAR = {"فيها", "عندها", "بتاعتها", "بتاعها", "هي", "هناك", "there", "it", "its", "this", "that", "here"}


@dataclass(frozen=True)
class InfoAsk:
    topic: str
    reference: str = "none"          # "listed" | "current" | "none"
    named: str | None = None         # the patient's own words naming a place (the planner's quote, checked against the message)
    specialty: str | None = None
    address: bool = False            # the patient asked for the address itself
    source: str = "planner"          # "planner" | "words" | "choice" (the answer to "which place?")


def _forms(message: str) -> list[str]:
    return [_word(w) for w in normalize(message).split()]


def question_words(message: str) -> InfoAsk | None:
    """
    The safety net: a message that is plainly an information question about places, read from fixed words, or None. A day, a time,
    availability or a booking word makes it None (the booking flow reads those); so does a message of more than 16 words.
    """
    forms = _forms(message)
    if not forms or len(forms) > 16 or any(f in _BOOKING for f in forms):
        return None
    said = set(forms)
    topic = None
    if any(pair <= said for pair in _HOURS_PAIRS) or said & _HOURS_WORDS:
        topic = "working_hours"
    else:
        for name, words in _TOPIC_WORDS.items():
            if said & words:
                topic = name
                break
    if topic is None:
        return None
    return InfoAsk(topic=topic, reference=_reference_words(forms), address=bool(said & _ADDRESS_WORDS), source="words")


def _reference_words(forms: Sequence[str]) -> str:
    said = set(forms)
    if said & _PLURAL or any(f.endswith("هم") and len(f) > 4 for f in forms):
        return "listed"
    if said & _SINGULAR or any(f.endswith("ها") and len(f) > 4 and f in _ALL_TOPIC_WORDS for f in forms):
        return "current"
    return "none"


def _has_booking_content(plan: Any) -> bool:
    return any(getattr(plan, name, None) for name in (
        "doctor_name", "date_text", "time_text", "consultation_mode", "service_query", "lab_tests", "location", "sector_type",
    )) or bool(getattr(plan, "clear_filters", None))


def information_question(plan: Any, message: str, context: Any = None) -> InfoAsk | None:
    """
    The information question of this turn, or None (the turn goes on as before).

    The planner's info_topic is used unless the message asks for a day, a time, availability or a booking (then the booking flow
    reads it). Without it, the safety net applies only when the plan carries nothing else a search or a booking would use: a
    clarification, a doctor or lab booking that names nothing but a place while no place is chosen, or a provider search that
    changes nothing. A plan that names a specialty is a doctor search ("طب دكاترة العظام؟" inside a chosen hospital): never this.
    """
    forms = _forms(message)
    booking_said = any(f in _BOOKING for f in forms)
    reference = getattr(plan, "provider_reference", None)
    specialty = getattr(plan, "specialty", None)
    topic = getattr(plan, "info_topic", None)

    if topic in TOPICS:
        if booking_said or getattr(plan, "date_text", None) or getattr(plan, "time_text", None):
            return None
        target = getattr(plan, "info_target", None)
        words = question_words(message)
        return InfoAsk(
            topic=topic, reference=target if target in ("listed", "current") else (words.reference if words else "none"),
            named=reference, specialty=specialty if topic == "doctors" else None, address=bool(words and words.address),
            source="planner",
        )

    words = question_words(message)
    if words is None or _has_booking_content(plan):
        return None
    action, booking = getattr(plan, "action", None), getattr(plan, "booking_type", None)
    if specialty:
        return None                                    # "عايز دكتور قلب", "طب دكاترة العظام؟": the planner made it a doctor search
    chosen = context is not None and getattr(context, "selected_provider", None) is not None
    if action == "clarify" or (booking in ("doctor", "lab") and not chosen) or (
            action == "search" and booking is None and not getattr(plan, "org_types", None)):
        pass
    elif action == "search" and booking is None and getattr(plan, "search_scope", None) == "refine":
        pass                                           # "موجودين فين" read as a refinement that changes nothing
    else:
        return None
    return InfoAsk(topic=words.topic, reference=words.reference, named=reference, specialty=specialty, address=words.address,
                   source="words")


# ================================================================================================ which places
@dataclass(frozen=True)
class Place:
    provider_id: str
    name: str
    name_ar: str | None = None
    org_type: str | None = None
    sector_type: str | None = None
    number: int | None = None        # the number the patient read in front of it, when it came from that list

    def label(self, language: str) -> str:
        return (self.name_ar or self.name) if language == "ar" else self.name

    def stored(self) -> dict[str, Any]:
        return {"provider_id": self.provider_id, "provider_name": self.name, "provider_name_ar": self.name_ar,
                "org_type": self.org_type, "sector_type": self.sector_type}


@dataclass
class Targets:
    kind: str                         # "places" | "which" | "unknown_name" | "none"
    places: list[Place] = field(default_factory=list)


def _place(entry: Any, number: int | None = None) -> Place:
    get = entry.get if isinstance(entry, dict) else (lambda k, d=None: getattr(entry, k, d))
    return Place(provider_id=str(get("provider_id") or get("id")), name=str(get("provider_name") or get("name")),
                 name_ar=get("provider_name_ar") or get("name_ar") or None, org_type=get("org_type"), sector_type=get("sector_type"),
                 number=number)


def listed_places(context: Any) -> list[Place]:
    snapshot = getattr(context, "displayed_providers", None) if context is not None else None
    entries = list(snapshot.entries) if snapshot is not None else []
    return [_place(e, e.shown_number if e.shown_number is not None else e.position) for e in entries][:MAX_PLACES]


def subject_places(context: Any) -> list[Place]:
    subject = getattr(context, "subject", None) if context is not None else None
    return [_place(e) for e in subject.entries] if subject is not None else []


def _chosen_place(context: Any) -> Place | None:
    chosen = getattr(context, "selected_provider", None) if context is not None else None
    return _place(chosen) if chosen is not None else None


def _unique(places: Iterable[Place]) -> list[Place]:
    seen, out = set(), []
    for p in places:
        if p.provider_id not in seen:
            seen.add(p.provider_id)
            out.append(p)
    return out


def _named_in(text: str, places: Sequence[Place]) -> tuple[str, list[Place]]:
    if not text or not places:
        return "not_found", []
    shown = [{"provider_id": p.provider_id, "provider_name": p.name, "provider_name_ar": p.name_ar,
              **({"shown_number": p.number} if p.number is not None else {})} for p in places]
    choice = resolve_provider_reference(text, shown)
    if choice.status == "resolved" and choice.matched_by != "number" and choice.whole_name:
        return "resolved", [p for p in places if p.provider_id == choice.provider_id]
    if choice.status == "resolved" and choice.matched_by != "number":
        # part of an official name ("مستشفى القاهرة" for "مستشفى القاهرة التخصصي"): it may be another place; asked, never assumed
        return "ambiguous", [p for p in places if p.provider_id == choice.provider_id]
    if choice.status == "ambiguous":
        return "ambiguous", [p for p in places if p.provider_id in choice.candidates]
    return "not_found", []


def _says_a_name(text: str) -> bool:
    """The words are more than a pointer ("هناك", "فيها"): a place word or a name to look up."""
    core = [w for w in normalize(text).split() if w not in FILLERS and _word(w) not in _ALL_TOPIC_WORDS]
    return bool(core) and not set(core) <= (_SINGULAR | _PLURAL | {"ايه", "اي", "اللي", "موجوده", "موجود", "what", "which", "are",
                                                                   "is", "the", "of", "at", "in", "do", "does", "have", "has"})


def resolve_targets(ask: InfoAsk, message: str, context: Any) -> Targets:
    """
    The places of the conversation the question is about (see the module docstring). "unknown_name" asks the caller to look the
    name up in the public catalog; "which" carries the candidates to ask about; "none" means nothing to refer to.
    """
    listed, subject, chosen = listed_places(context), subject_places(context), _chosen_place(context)
    known = _unique(listed + subject + ([chosen] if chosen else []))

    # 1. a place named in the message (the planner's quote must be the patient's own words; otherwise the message itself)
    named = ask.named if ask.named and _in_message(ask.named, message) else None
    for text in ([named] if named else []) + [message]:
        status, found = _named_in(text, known)
        if status == "resolved":
            return Targets("places", found)
        if status == "ambiguous":
            return Targets("which", found)
    if named and _says_a_name(named):
        return Targets("unknown_name")
    if not named and _type_and_name(message):
        return Targets("unknown_name")             # "ايه التخصصات في مستشفى النور؟" when the planner quoted nothing

    # 2. "they": the places of the last list
    if ask.reference == "listed":
        places = listed or subject
        return Targets("places", places) if places else Targets("none")

    # 3. "it" / nothing said: the one place being talked about
    if len(subject) == 1:
        return Targets("places", subject)
    if chosen is not None:
        return Targets("places", [chosen])
    if len(listed) == 1:
        return Targets("places", listed)
    if ask.reference == "none" and ask.topic == "locations" and listed:
        return Targets("places", listed)            # "فين؟" right after a list: where the listed places are
    if subject and ask.reference == "none":
        return Targets("places", subject)
    if listed or subject:
        return Targets("which", listed or subject)
    return Targets("none")


_ONE_PLACE = {"مستشفي", "عياده", "مركز", "معمل", "مختبر", "hospital", "clinic", "center", "centre", "lab", "laboratory"}


_NOT_NAME = {"ده", "دي", "دا", "ايه", "اللي", "موجوده", "طبي", "بتاعه", "بتاعت", "what", "which", "does", "do", "the", "a", "an", "of",
             "at", "in", "is", "are", "have", "has", "where", "and", "medical"}


def _type_and_name(message: str) -> bool:
    """A singular place word with a word of a name: after it in Arabic ("مستشفى النور"), before it in English ("Al-Nour Hospital")."""
    words = [_bare(w) for w in normalize(message).split()]

    def name_words(part):
        return [w for w in part if w not in FILLERS and w not in _ALL_TOPIC_WORDS and w not in _SINGULAR | _PLURAL and w not in _NOT_NAME
                and not w.isdigit()]

    for i, word in enumerate(words):
        if word in {_bare(w) for w in _ONE_PLACE}:
            if name_words(words[i + 1:]) or (word.isascii() and name_words(words[:i])):
                return True
    return False


def _in_message(reference: str, message: str) -> bool:
    said = set(normalize(message).split())
    words = normalize(reference).split()
    return bool(words) and all(word in said for word in words)


_TYPE_WORDS = {
    "hospital": {"مستشفي", "مستشفيات", "hospital", "hospitals"},
    "clinic": {"عياده", "عيادات", "clinic", "clinics"},
    "medical_center": {"مركز", "مراكز", "center", "centre"},
    "diagnostic_lab": {"معمل", "معامل", "مختبر", "lab", "laboratory"},
}


async def find_by_name(backend: Any, text: str) -> Targets:
    """
    A place named in the message that the conversation did not show: the verified public providers of the type the words name (all
    four types when none is named), matched by every distinctive word of an official name. Never a partial or a guessed match.
    """
    said = {_bare(w) for w in normalize(text).split()}
    types = [t for t, words in _TYPE_WORDS.items() if said & {_bare(w) for w in words}] or list(_TYPE_WORDS)
    rows: list[dict[str, Any]] = []
    for org_type in types:
        rows += [dict(r, org_type=r.get("org_type") or org_type) for r in await backend.public_providers(org_type=org_type)]
    places = _unique(_place(r) for r in rows)
    status, found = _named_in(text, places)
    if status == "resolved":
        return Targets("places", found)
    if status == "ambiguous":
        return Targets("which", found)
    return Targets("none")


# ================================================================================================ the answer
@dataclass
class InfoAnswer:
    text: str
    topic: str
    places: list[Place]
    complete: bool = True
    specialty: str | None = None
    specialty_id: str | None = None           # increment 1: the verified specialty id the list was filtered by
    doctor_ids: list[str] = field(default_factory=list)   # increment 1: the verified doctor ids named (the same as the count's)


def _ar_count(n: int, one: str, two: str, few: str, many: str) -> str:
    if n == 1:
        return f"{one} واحد" if one in ("دكتور", "فرع") else one
    if n == 2:
        return two
    return f"{n} {few if 3 <= n <= 10 else many}"


def _doctors_ar(n: int) -> str:
    return _ar_count(n, "دكتور", "دكتورين", "دكاترة", "دكتور")


def _doctors_en(n: int) -> str:
    return f"{n} doctor" + ("" if n == 1 else "s")


_PLURAL_NOUN = {"hospital": ("المستشفيات", "hospitals"), "clinic": ("العيادات", "clinics"),
                "medical_center": ("المراكز الطبية", "medical centers"), "diagnostic_lab": ("المعامل", "laboratories")}


def _group_noun(places: Sequence[Place], language: str) -> str:
    kinds = {p.org_type for p in places}
    if len(kinds) == 1 and next(iter(kinds)) in _PLURAL_NOUN:
        ar, en = _PLURAL_NOUN[next(iter(kinds))]
        return ar if language == "ar" else en
    return "الأماكن دي" if language == "ar" else "these places"


def _clean(value: Any) -> str | None:
    return " ".join(value.split()) if isinstance(value, str) and value.strip() else None


def _branch_text(branch: dict[str, Any], language: str, several: bool) -> str | None:
    name = _clean(branch.get("name_ar") if language == "ar" else branch.get("name_en")) or _clean(branch.get("name_en")) or _clean(
        branch.get("name_ar"))
    area = _clean(branch.get("governorate"))
    if area and name and several:
        return f"{area} ({name})"
    if area and name:
        return f"{area} — {name}"
    return area or name


def _grouped(branches: Sequence[dict[str, Any]], language: str) -> list[str]:
    """Several branches, by governorate in the catalog's order: "الجيزة (فرع الدقي، فرع الهرم)، القاهرة (فرع مدينة نصر)"."""
    groups: dict[str, list[str]] = {}
    loose: list[str] = []
    for branch in branches:
        name = _clean(branch.get("name_ar") if language == "ar" else branch.get("name_en")) or _clean(branch.get("name_en")) or _clean(
            branch.get("name_ar"))
        area = _clean(branch.get("governorate"))
        if area:
            names = groups.setdefault(area, [])
            if name and name not in names:
                names.append(name)
        elif name:
            loose.append(name)
    sep = "، " if language == "ar" else ", "
    return [f"{area} ({sep.join(names)})" if names else area for area, names in groups.items()] + loose


def _prefix(place: Place, many: bool) -> str:
    return f"{place.number}. " if many and place.number is not None else ("• " if many else "")


async def _locations(backend: Any, places: Sequence[Place], language: str, address: bool) -> InfoAnswer:
    ar = language == "ar"
    lines: list[str] = []
    many = len(places) > 1
    for place in places:
        branches = await backend.provider_branches(provider_id=place.provider_id)
        shown_branches = branches[:MAX_BRANCHES]
        if len(shown_branches) == 1:
            texts = [t for t in (_branch_text(shown_branches[0], language, False),) if t]
        else:
            texts = _grouped(shown_branches, language)
        more = len(branches) - MAX_BRANCHES
        if not texts:
            where = "مفيش فروع ظاهرة ليها دلوقتي" if ar else "no published branch right now"
        else:
            where = "، ".join(texts) if ar else ", ".join(texts)
            if more > 0:
                where += (f" و{_ar_count(more, 'فرع', 'فرعين', 'فروع', 'فرع')} كمان" if ar else f" and {more} more branch"
                          + ("" if more == 1 else "es"))
        lines.append(f"{_prefix(place, many)}{place.label(language)}: {where}")
    if many:
        head = f"دي أماكن {_group_noun(places, language)}:" if ar else f"Here is where the {_group_noun(places, language)} are:"
    else:
        head = ""
    body = "\n".join(([head] if head else []) + lines)
    notes = []
    if address:
        notes.append("العنوان بالتفصيل مش ظاهر عندي، بس دي المنطقة والفرع." if ar else
                     "The full street address isn't published here; the area and branch are.")
    notes.append(("نشوف الدكاترة في أنهي مكان؟" if many else "نشوف الدكاترة هناك؟") if ar else
                 ("Would you like the specialties or doctors at one of them?" if many else
                  "Would you like the specialties or doctors there?"))
    return InfoAnswer("\n".join([body] + notes), "locations", list(places))


def _specialty_counts(rows: Sequence[dict[str, Any]], language: str) -> list[tuple[str, int]]:
    doctors: dict[str, set[str]] = {}
    names: dict[str, str] = {}
    for row in rows:
        en = _clean(row.get("specialty_name_en"))
        local = _clean(row.get("specialty_name_ar") if language == "ar" else row.get("specialty_name_en")) or en or _clean(
            row.get("specialty_name_ar"))
        key = str(row.get("specialty_id") or normalize(en or local or ""))
        names.setdefault(key, local)
        doctors.setdefault(key, set()).add(str(row.get("doctor_id")))
    return sorted(((names[k], len(v)) for k, v in doctors.items()), key=lambda item: (-item[1], item[0]))


def _lab_place(place: Place) -> bool:
    return place.org_type == "diagnostic_lab"


async def _specialties(backend: Any, places: Sequence[Place], language: str) -> InfoAnswer:
    ar = language == "ar"
    if len(places) == 1:
        place = places[0]
        if _lab_place(place):
            answer = await _service_list(backend, place, language, "lab_tests")
            lead = (f"{place.label(language)} معمل تحاليل، فمفيهوش تخصصات دكاترة." if ar else
                    f"{place.label(language)} is a laboratory, so it has no doctor specialties.")
            return InfoAnswer(lead + "\n" + answer.text, "specialties", [place], answer.complete)
        rows, incomplete = await backend.provider_doctors(provider_id=place.provider_id)
        counts = _specialty_counts(rows, language)
        if not counts:
            text = (f"مش ظاهر عندي تخصصات في {place.label(language)} دلوقتي." if ar else
                    f"I couldn't find any specialty with published doctors at {place.label(language)} right now.")
            return InfoAnswer(text, "specialties", [place])
        shown = counts[:MAX_ITEMS]
        lines = [f"• {name} ({_doctors_ar(n) if ar else _doctors_en(n)})" for name, n in shown]
        head = (f"التخصصات اللي فيها دكاترة في {place.label(language)}:" if ar else
                f"Specialties with doctors at {place.label(language)}:")
        tail = []
        if incomplete or len(counts) > len(shown):
            tail.append("وممكن يكون فيه تخصصات تانية." if ar else
                        "These are the first published results; there may be more.")
        tail.append("نشوف دكاترة أنهي تخصص؟" if ar else "Would you like the doctors of one of these specialties?")
        return InfoAnswer("\n".join([head] + lines + tail), "specialties", [place], not incomplete)

    lines, complete = [], True
    described = list(places)[:MAX_PLACES_DETAILED]
    for place in described:
        if _lab_place(place):
            lines.append(f"{_prefix(place, True)}{place.label(language)}: " + ("معمل تحاليل (مفيهوش تخصصات دكاترة)" if ar else
                                                                               "a laboratory (no doctor specialties)"))
            continue
        rows, incomplete = await backend.provider_doctors(provider_id=place.provider_id)
        complete = complete and not incomplete
        names = [name for name, _ in _specialty_counts(rows, language)][:MAX_ITEMS]
        none = "مفيش تخصصات ظاهرة دلوقتي" if ar else "no published specialty right now"
        lines.append(f"{_prefix(place, True)}{place.label(language)}: " + (("، " if ar else ", ").join(names) if names else none))
    head = "التخصصات اللي فيها دكاترة في كل مكان:" if ar else "Specialties with doctors at each place:"
    tail = []
    if len(places) > len(described):
        tail.append(f"ودي أول {len(described)} أماكن من القايمة." if ar else f"These are the first {len(described)} places of the list.")
    if not complete:
        tail.append("وممكن يكون فيه تخصصات تانية." if ar else
                    "These are the first published results; there may be more.")
    tail.append("نشوف الدكاترة في أنهي مكان؟" if ar else "Would you like the doctors at one of them?")
    return InfoAnswer("\n".join([head] + lines + tail), "specialties", described, complete)


def _specialty_label(entity, language: str) -> str:
    names = list(entity.names)
    arabic = [n for n in names if re.search(r"[\u0600-\u06FF]", n)]
    english = [n for n in names if n not in arabic]
    return (arabic or english or names)[0] if language == "ar" else (english or arabic or names)[0]


async def _doctors(backend: Any, place: Place, language: str, specialty: str | None, message: str = "") -> InfoAnswer:
    """
    Increment 1: the doctors of ONE place, from the SAME published rows its specialty count reads. A specialty the patient names is
    resolved against the specialties of those rows (entity resolution: spelling variants, aliases, typos); the list is then the
    rows of that specialty id: "2 cardiology doctors" and the cardiology list are always the same two doctors.
    """
    from medmind.entity_resolution import resolve
    from medmind.engine.discovery.search.service import specialty_entities

    ar = language == "ar"
    if _lab_place(place):
        text = (f"{place.label(language)} معمل تحاليل، مفيهوش كشف دكاترة. نشوف التحاليل اللي فيه؟" if ar else
                f"{place.label(language)} is a laboratory with no doctors to see. Would you like its tests?")
        return InfoAnswer(text, "doctors", [place])
    rows, incomplete = await backend.provider_doctors(provider_id=place.provider_id)
    entities = specialty_entities(rows)
    chosen = None
    approximate = False
    if specialty or message:
        resolution = resolve(specialty or message, entities, kind="specialty")
        if specialty and resolution.status == "none":
            published = "، ".join(sorted({_specialty_label(e, language) for e in entities})) if ar else ", ".join(
                sorted({_specialty_label(e, language) for e in entities}))
            where = place.label(language)
            if ar:
                text = f"مفيش دكاترة {specialty} في {where}."
                text += f" التخصصات اللي هناك: {published}." if published else ""
            else:
                text = f"There are no published {specialty} doctors at {where}."
                text += f" Specialties with published doctors there: {published}." if published else ""
            return InfoAnswer(text, "doctors", [place], specialty=specialty)
        if resolution.status == "ambiguous":
            close = [m for m in resolution.top(0.25)]
            if specialty and len(close) > 1:
                options = [_specialty_label(m.entity, language) for m in close][:MAX_ITEMS]
                head = "تقصد أنهي تخصص؟" if ar else "Which specialty do you mean?"
                return InfoAnswer("\n".join([head] + [f"• {o}" for o in options]), "doctors", [place], specialty=specialty)
            if specialty and close:
                chosen, approximate = close[0].entity, True       # one approximate candidate: shown, and said to be approximate
        elif resolution.best is not None and (specialty or (not resolution.best.approximate and resolution.best.score >= 0.9)):
            chosen = resolution.best.entity
            approximate = resolution.best.approximate
    if chosen is not None:
        rows = [r for r in rows if str(r.get("specialty_id") or "").lower() == chosen.id]
        specialty = _specialty_label(chosen, language)
    seen: dict[str, tuple[str, str]] = {}
    for row in rows:
        name = _clean(row.get("doctor_name_ar") if ar else row.get("doctor_name_en")) or _clean(row.get("doctor_name_en")) or _clean(
            row.get("doctor_name_ar"))
        area = _clean(row.get("specialty_name_ar") if ar else row.get("specialty_name_en")) or _clean(row.get("specialty_name_en"))
        if name:
            seen.setdefault(str(row.get("doctor_id")), (name, area or ""))
    where = place.label(language)
    if not seen:
        if specialty:
            text = (f"مفيش دكاترة {specialty} ظاهرين في {where} دلوقتي." if ar else
                    f"I couldn't find published {specialty} doctors at {where} right now.")
        else:
            text = (f"مفيش دكاترة ظاهرين في {where} دلوقتي." if ar else f"I couldn't find published doctors at {where} right now.")
        return InfoAnswer(text, "doctors", [place], specialty=specialty)
    doctors = sorted(seen.values(), key=lambda d: (d[1], d[0]))
    shown = doctors[:MAX_ITEMS]
    lines = [f"• {name}" + (f" — {area}" if area and not specialty else "") for name, area in shown]
    if ar:
        head = f"دكاترة {specialty} في {where}:" if specialty else f"الدكاترة في {where}:"
    else:
        head = f"{specialty} doctors at {where}:" if specialty else f"Doctors at {where}:"
    tail = []
    if incomplete or len(doctors) > len(shown):
        tail.append("وممكن يكون فيه دكاترة تانيين." if ar else
                    "These are the first published results; there may be more.")
    if approximate:
        tail.insert(0, f"(أقرب تخصص للمطلوب: {specialty})" if ar else f"(the closest published specialty to your words: {specialty})")
    tail.append("أنهي دكتور يناسب حضرتك؟" if ar else
                "Which doctor would you like?")
    answer = InfoAnswer("\n".join([head] + lines + tail), "doctors", [place], not incomplete, specialty)
    answer.specialty_id = chosen.id if chosen is not None else None
    answer.doctor_ids = sorted({str(r.get("doctor_id")) for r in rows})
    return answer


async def _service_list(backend: Any, place: Place, language: str, topic: str) -> InfoAnswer:
    ar = language == "ar"
    lookups = await backend.provider_services(provider_id=place.provider_id)
    rows = list(lookups[0].rows) if lookups else []
    incomplete = bool(lookups and lookups[0].incomplete)
    if topic == "lab_tests":
        # increment 1 (p51 audit): tests are stored as "diagnostic" (and "consultation" at some laboratories), never "lab_test";
        # a laboratory's services are its tests, another place's tests are its diagnostic services
        rows = rows if _lab_place(place) else [r for r in rows if (r.get("service_type") or "") in ("diagnostic", "lab_test")]
    names = []
    for row in rows:
        name = _clean(row.get("service_name_ar") if ar else row.get("service_name_en")) or _clean(row.get("service_name_en"))
        if name and name not in names:
            names.append(name)
    where = place.label(language)
    kind_ar, kind_en = ("التحاليل", "tests") if topic == "lab_tests" else ("الخدمات", "services")
    if not names:
        text = (f"مفيش {kind_ar} ظاهرة في {where} دلوقتي." if ar else f"I couldn't find published {kind_en} at {where} right now.")
        return InfoAnswer(text, topic, [place])
    shown = names[:MAX_ITEMS]
    head = f"{kind_ar} في {where}:" if ar else f"Published {kind_en} at {where}:"
    tail = []
    if incomplete or len(names) > len(shown):
        tail.append("وممكن يكون فيه أكتر." if ar else "These are the first published results; there may be more.")
    return InfoAnswer("\n".join([head] + [f"• {n}" for n in shown] + tail), topic, [place], not incomplete)


_UNPUBLISHED_TEXT = {
    "working_hours": ("مواعيد العمل", "opening hours"),
    "contact": ("أرقام التواصل", "phone and contact details"),
    "prices": ("الأسعار", "prices"),
    "insurance": ("معلومات التأمين", "insurance details"),
}


def _unpublished(places: Sequence[Place], language: str, topic: str) -> InfoAnswer:
    ar = language == "ar"
    what_ar, what_en = _UNPUBLISHED_TEXT[topic]
    where = (places[0].label(language) if len(places) == 1 else _group_noun(places, language)) if places else None
    if ar:
        text = f"{what_ar}" + (f" لـ{where}" if where else "") + " مش ظاهرة عندي، والمكان نفسه يقدر يأكدها."
        text += "\nأقدر أقولك مكانها والتخصصات والدكاترة اللي فيها." if len(places) <= 1 else "\nأقدر أقولك أماكنهم والتخصصات اللي فيهم."
    else:
        text = f"The {what_en}" + (f" of {where}" if where else "") + " aren't published here, so I can't confirm them."
        text += "\nI can tell you where it is and which specialties and doctors it has." if len(places) <= 1 else (
            "\nI can tell you where they are and which specialties they have.")
    return InfoAnswer(text, topic, list(places))


async def compose_answer(backend: Any, ask: InfoAsk, places: Sequence[Place], language: str, message: str = "") -> InfoAnswer:
    """The answer to ``ask`` about ``places`` from the public catalog (the caller resolved them and handles a several-places case)."""
    if ask.topic in UNPUBLISHED:
        return _unpublished(places, language, ask.topic)
    if ask.topic == "locations":
        return await _locations(backend, places, language, ask.address)
    if ask.topic == "specialties":
        return await _specialties(backend, places, language)
    if ask.topic == "doctors":
        return await _doctors(backend, places[0], language, ask.specialty, message)
    return await _service_list(backend, places[0], language, ask.topic)


SEVERAL_OK = frozenset({"locations", "specialties"} | UNPUBLISHED)


def which_place_text(places: Sequence[Place], language: str, topic: str) -> str:
    """Asks which place, with the numbers the patient read (fixed text; names of the stored list only); one place is confirmed."""
    ar = language == "ar"
    if len(places) == 1:
        return f"تقصد {places[0].label(language)}؟" if ar else f"Do you mean {places[0].label(language)}?"
    lines = [f"{p.number}. {p.label(language)}" if p.number is not None else f"• {p.label(language)}" for p in places[:MAX_PLACES]]
    head = "تقصد أنهي مكان فيهم؟" if ar else "Which place do you mean?"
    return "\n".join([head] + lines)


WHICH_HEADS = ("تقصد ", "Which place do you mean?", "Do you mean ")
_YES = {"اه", "ايوه", "ايوا", "ايوة", "ايوه", "صح", "بالظبط", "هي", "هو", "yes", "yeah", "yep", "right", "correct", "exactly", "aywa"}


def answer_to_which(message: str, context: Any, last_reply: str | None) -> tuple[InfoAsk, list[Place]] | None:
    """
    The patient's answer to "which place?" (the last reply): a message that is ONLY a choice of one of the places it listed (its
    number, an ordinal, or a whole official name). Then the pending question is answered for that place; anything else is None.
    """
    subject = getattr(context, "subject", None) if context is not None else None
    if subject is None or not subject.awaiting_choice or not subject.topic or subject.topic not in TOPICS:
        return None
    if not last_reply or not last_reply.startswith(WHICH_HEADS):
        return None
    numbers = {p.provider_id: p.number for p in listed_places(context)}
    places = [Place(**{**_place(e).__dict__, "number": numbers.get(str(e.provider_id))}) for e in subject.entries]
    shown = [{"provider_id": p.provider_id, "provider_name": p.name, "provider_name_ar": p.name_ar,
              **({"shown_number": p.number} if p.number is not None else {})} for p in places]
    forms = [w for w in normalize(message).split() if w not in FILLERS]
    if len(places) == 1 and forms and set(forms) <= _YES:
        return (InfoAsk(topic=subject.topic, reference="current", specialty=subject.specialty, source="choice"), places)
    choice = resolve_provider_reference(message, shown)
    if choice.status != "resolved" or not choice.pure or not (choice.matched_by == "number" or choice.whole_name):
        return None
    return (InfoAsk(topic=subject.topic, reference="current", specialty=subject.specialty, source="choice"),
            [p for p in places if p.provider_id == choice.provider_id])


def no_place_text(language: str, topic: str, unknown: bool) -> str:
    ar = language == "ar"
    if unknown:
        return ("مش لاقي مكان بالاسم ده. ممكن الاسم تاني، أو المنطقة؟" if ar else
                "I couldn't find a published place with that name. Could you write the name as shown, or shall I look for hospitals "
                "or clinics in an area?")
    return ("عن أنهي مستشفى أو مكان؟" if ar else
            "Which hospital or place do you mean? Tell me its name, or I can look for places in an area.")
