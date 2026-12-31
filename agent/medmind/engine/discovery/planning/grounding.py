"""What a model read is held to what the patient WROTE, by code and in the same way for Qwen and GPT (Batch 2, revision 2).

The prompt asks for these rules too; a model keeps them most of the time, this keeps them always:

  * a value that only repeats the search in progress is not a value of this message ("بعد بكرة" says a day, not again the specialty);
  * a specialty is what the patient asked for, never what the assistant concludes from a complaint ("عندي ألم في ركبتي أروح لمين؟");
  * a procedure is a service, not a specialty; a position in a list is not a doctor's name;
  * a day, a time, a place or a visit type said during a search changes that search, whatever the model called the message;
  * a question about free times is a question: it never starts a booking (``asks_for_times``).

It only removes, moves or completes what the message itself says. It never adds a specialty, a doctor, a day or a time.
"""
from __future__ import annotations

import re
from typing import Any

from medmind.engine.discovery.handoff.manage import manage_intent, refused
from medmind.entity_resolution.lexicon import concept_terms
from medmind.entity_resolution.normalize import key, normalize, to_ascii_digits
from medmind.entity_resolution.places import canonical_place, stated_place

_KINDS = {"hospital": {"مستشفي", "المستشفي", "مستشفيات", "hospital", "hospitals", "mostashfa", "mustashfa", "mostashfayat"},
          "medical_center": {"مركز", "المركز", "مراكز", "center", "centre", "centers", "markaz"}}
_REPEATABLE = ("booking_type", "specialty", "service_query", "doctor_name", "location", "sector_type", "consultation_mode")
_CHANGES = ("date_text", "time_text", "consultation_mode", "location", "sector_type", "clear_filters")
# what a plan can hold besides its action: with none of these it says nothing
_CONTENT = ("booking_type", "specialty", "service_query", "doctor_name", "lab_tests", "location", "sector_type", "consultation_mode", "date_text",
            "time_text", "provider_reference", "clear_filters", "info_topic", "manage", "confirmation", "correction", "patient_name", "phone",
            "national_id", "appointment_reference", "wants_person", "off_topic")
_WEAK = re.compile(r"[اويىةهآأإ]")
_COMPLAINT = re.compile(r"\b(?:الم|الام|وجع\w*|بيوجع\w*|بتوجع\w*|واجع\w*|تعبان\w*|تعباني|بيحرق\w*|حرقان|مغص|صداع|دوخه|كحه|سخونيه|ورم|نزيف|تنميل|طفح|"
                        r"pain\w*|ache\w*|hurt\w*|sore|itch\w*|fever|cough\w*|dizz\w*|wag3\w*|waga3\w*|bywga3\w*|btwga3\w*|alam|ta3ban\w*)\b")
_ASKS_FOR_CARE = re.compile(r"\b(?:دكتور\w*|طبيب\w*|استشاري|اخصائي|كشف|عياده|عيادات|تخصص|قسم|doctors?|dr|physicians?|specialists?|consultants?|clinic|"
                            r"department|\w+ologists?|\w+iatrists?|dentists?|doktor\w*|daktor\w*|kashf|3eyada\w*)\b")
_TIMES = re.compile(r"\b(?:ال)?(?:مواعيد|ميعاد|معاد|موعد)\b|\b(?:slots?|openings?|appointments?|times|mawa3\w+|mi3ad|ma3ad|me3ad)\b")
_IS_THERE = re.compile(r"\b(?:عندكم|عندكو|عندك|فيه|في|مفيش|مافيش|فاضي\w*|متاح\w*|متوفر\w*|ايه|انهي|available|availability|free|any|have|is there|are there|"
                       r"what|which|when|3andokom|3andoko|fi|fe|fih|feh|mafish|fady|fadya|mota7\w*)\b")
_WANTS_TO_BOOK = re.compile(r"\b(?:ا?حجز\w*|نحجز\w*|تحجز\w*|عايز\w*|عاوز\w*|محتاج\w*|اريد|نفسي اكشف|سجل\w*|ثبت\w*|book\w*|reserve|schedule|i want|i need|i d like|"
                            r"a?7gez\w*|a?7giz\w*|a?hgez\w*|ahgiz\w*|3ayez\w*|3ayza\w*|3awez\w*|3awza\w*)\b")
_POSITION = re.compile(r"(?:(?:number|no|option|رقم|نمره|اختيار|raqam|rakam)\s*)?\d{1,2}|(?:ال)?(?:اول|اولي|تاني|تانيه|تالت|تالته|رابع|رابعه|خامس|خامسه|اخير|اخيره)|"
                       r"(?:the )?(?:first|second|third|fourth|fifth|last)(?: one)?|el (?:awel|tany|talet|a5eer|akheer)")
_LEAD = re.compile(r"^(?:(?:what|how) about|and|then|try|طب|طيب|و|لو|ايه رايك|ممكن|خليها|tab|tayeb|khaleha|khaliha)\s+(?:(?:in|at|near|في|ف|جنب|fe|fi)\s+)?")


def _same(one: Any, other: Any) -> bool:
    return bool(one) and bool(other) and key(str(one)) == key(str(other))


def _said(value: Any, message: str) -> bool:
    """The message holds it, as written or as the same place or specialty in the other language ("Giza" / "الجيزة")."""
    text = str(value)
    if key(text) in key(message) or _concepts(text) & _concepts(message):
        return True
    place = canonical_place(text)
    return place is not None and any(canonical_place(" ".join(part)) == place for part in _runs(key(message).split()))


def _runs(words: list[str]):
    return (words[i:j] for i in range(len(words)) for j in range(i + 1, min(i + 3, len(words)) + 1))


def _concepts(text: str) -> set[str]:
    words = f" {key(text)} "
    return {concept for concept, terms in concept_terms("specialty").items() if any(f" {' '.join(term)} " in words for term in terms)}


def _is_a_procedure(text: str) -> bool:
    """The whole text is a known test or procedure ("رسم قلب", "echo"), although a word of it is also a specialty."""
    words = tuple(key(text).split())
    return any(words in terms for terms in concept_terms("service").values())


def _kind_named(message: str) -> str | None:
    """The one kind of place the message asks for ("في مستشفى", "in a hospital"). "في العيادة" says how the visit happens, not where."""
    words = set(normalize(message).split())
    kinds = {kind for kind, names in _KINDS.items() if words & names}
    return next(iter(kinds)) if len(kinds) == 1 else None


def _root(word: str) -> str:
    return _WEAK.sub("", word)


def specialty_is_stated(specialty: str, message: str) -> bool:
    """The patient named it, in any of the ways people say it. After a complaint only a specialty that was really named counts; without
    one, "دكتور ..." with a word this list does not know ("كشف نظر") keeps what the model made of it."""
    said = normalize(message)
    named, asks = bool(_concepts(specialty) & _concepts(message)), bool(_ASKS_FOR_CARE.search(said))
    if _COMPLAINT.search(said):
        return named and asks
    if named or asks:
        return True
    roots = [r for r in map(_root, key(message).split()) if len(r) >= 2]
    wanted = [r for r in map(_root, key(specialty).split()) if len(r) >= 2]
    return any(w in r or r in w for w in wanted for r in roots) if wanted else _said(specialty, message)


def asks_for_times(message: str) -> bool:
    """"عندكم مواعيد بكرة لدكتور قلب؟", "any slots tomorrow?": free times are asked for and nothing is said about booking one."""
    said = normalize(message)
    return bool(_TIMES.search(said) and _IS_THERE.search(said) and not _WANTS_TO_BOOK.search(said))


def _only_a_place(message: str) -> str | None:
    """The area, as written, of a message that says nothing else ("what about Heliopolis?", "طب المعادي؟")."""
    text = " ".join(re.sub(r"[؟?!.،,]", " ", message).split())
    rest = _LEAD.sub("", text, count=1) if _LEAD.match(text.lower()) else text
    rest = re.sub(r"^(?:in|at|near|في|ف|جنب)\s+", "", rest, flags=re.IGNORECASE)
    return rest if rest and canonical_place(rest) is not None else None


def ground_plan(data: Any, message: str, active: dict[str, Any] | None = None) -> tuple[Any, list[str]]:
    """(the plan's data, what was changed, as fixed words for the trace). ``active``: the conditions of the search in progress, or None."""
    if not isinstance(data, dict):
        return data, []
    data, active, done = dict(data), active if active and active.get("booking_type") else None, []

    if active and data.get("search_scope") != "new":
        for name in _REPEATABLE:
            if _same(data.get(name), active.get(name)) and not _said(data[name], message):
                data[name] = None
                done.append(f"{name}:repeated")
        day = active.get("target_date")
        if data.get("date_text") and day and str(data["date_text"]).strip() == str(day) and not _said(day, message):
            data["date_text"] = None
            done.append("date_text:repeated")
        if data.get("lab_tests") and list(map(key, map(str, data["lab_tests"]))) == list(map(key, map(str, active.get("lab_tests") or []))) \
                and not _said(data["lab_tests"][0], message):
            data["lab_tests"] = []
            done.append("lab_tests:repeated")

    name = data.get("doctor_name")
    if name and _POSITION.fullmatch(to_ascii_digits(normalize(str(name)))):
        data["provider_reference"] = data.get("provider_reference") or name
        data["doctor_name"] = None
        done.append("doctor_name:position")

    if data.get("manage") in ("cancel", "reschedule") and refused(message):
        data["manage"] = None                                         # "mesh 3ayez alghy el 7agz"
        done.append("manage:refused")

    kind = _kind_named(message)
    place = data.get("location")
    if kind and place and not data.get("provider_reference") and canonical_place(str(place)) is None and stated_place(message) is None \
            and re.search(rf"(?:{'|'.join(_KINDS[kind])})\s+(?:\w+\s+)?{re.escape(normalize(str(place)).split()[-1])}", normalize(message)):
        words = message.split()                                       # "mostashfa el banafseg": a hospital's name, not an area
        start = next(i for i, w in enumerate(words) if normalize(w) in _KINDS[kind])
        data["provider_reference"], data["location"] = " ".join(words[start:start + 1] + str(place).split()), None
        if not any(data.get(n) for n in ("specialty", "service_query", "doctor_name", "lab_tests", "date_text", "time_text")):
            data["booking_type"] = None
        done.append("location:is_the_place_name")
    if active and kind and data.get("action") == "search" and not data.get("provider_reference") and data.get("search_scope") != "new" \
            and (not data.get("org_types") or sorted(data["org_types"]) == sorted(active.get("org_types") or [])):
        data["org_types"] = [kind]
        done.append("org_types:stated")

    specialty, service = data.get("specialty"), data.get("service_query")
    if specialty and not service and _is_a_procedure(str(specialty)):
        data["service_query"], data["specialty"] = specialty, None
        done.append("specialty:is_the_service")
    elif specialty and _same(specialty, service):
        data["service_query" if _concepts(str(specialty)) else "specialty"] = None
        done.append("specialty:is_the_service")
    elif specialty and not service and data.get("info_topic") in ("prices", "services") and not _concepts(str(specialty)) \
            and not _ASKS_FOR_CARE.search(normalize(message)):
        data["service_query"], data["specialty"] = specialty, None     # "تساقط الشعر بكام؟": what is priced is a service
        done.append("specialty:is_the_service")
    elif specialty and not specialty_is_stated(str(specialty), message):
        data["specialty"] = None
        done.append("specialty:not_stated")
        if data.get("info_topic") in ("specialties", "doctors", "expertise") and not data.get("provider_reference"):
            data["info_topic"] = data["info_target"] = None

    def holds(*names: str) -> bool:
        return any(data.get(n) for n in names)

    if data.get("action") == "clarify" and active and holds(*_CHANGES) and not holds("info_topic", "manage", "off_topic", "wants_person", "provider_reference",
                                                                                      "confirmation", "correction"):
        data["action"] = "search"
        done.append("action:changes_the_search")
    if data.get("action") == "clarify" and not holds(*_CONTENT):
        wanted = manage_intent(message)                              # "3ayza alghy 7agzy": the same reader the conversation uses first
        if wanted is not None and wanted.explicit:
            data["manage"] = wanted.kind
            done.append("manage:stated")
    if data.get("action") == "clarify" and active and not holds(*_CONTENT):
        place = _only_a_place(message)
        if place is not None:
            data.update(action="search", location=place)
            done.append("location:stated")
    if data.get("action") == "search" and data.get("provider_reference") and not holds(*(n for n in _CONTENT if n != "provider_reference")):
        data["action"], data["org_types"], data["search_scope"] = "clarify", [], None
        done.append("action:only_a_reference")
    elif data.get("action") == "search" and "specialty:not_stated" in done and not holds(*(n for n in _CONTENT if n != "booking_type")):
        data["action"], data["booking_type"], data["org_types"], data["search_scope"] = "clarify", None, [], None
        done.append("action:nothing_stated")
    return data, done
