"""Folder 08 (WP1, GA14): a laboratory test the patient names is recognized from the CATALOG, whatever the model made of the message.

Real-model acceptance: "I need a Complete Blood Count test" was planned without a laboratory target and the application asked "which
specialty or service", although the prompt says a laboratory test is a "lab" booking. The model's reading is no longer the only
evidence:

  reading_terms     the phrases of the message that may name a test: the plan's own ``lab_tests`` / ``service_query``, the shared
                    lexicon's test concepts found in the message (entity_resolution.lexicon: how people SAY a test in Arabic, English
                    and Franco: "صورة دم", "cbc", "complete blood count" ... never a copy of the catalog), and what is left of the
                    message once request words, a day, a place, a sector and kinds of place are taken out ("I need a prothrombin time
                    test" -> "prothrombin time"), split at "and" / "و" / commas. Pure text, no I/O.
  lab_test_rows     (GlobalDiscoveryService) each phrase and its concept's other forms searched in the PUBLIC catalog
                    (search_global_services, the existing read-only MCP tool).
  read_term         only a laboratory's test (org_type diagnostic_lab, service_type "diagnostic": the L-1 rule) that the shared
                    resolver CONFIDENTLY matches counts; several different tests for one phrase: ambiguous; two names of the same
                    test ("Complete Blood Count" / "Complete Blood Count (CBC)") are one test.
  read_lab_request  the turn's plan, made a laboratory search for the recognized tests when the planner left it without a usable
                    target (or named tests under another booking type); everything else the planner read (day, place, sector,
                    scope) is kept. A message that clearly asks for a test the catalog does not confirm becomes a laboratory search
                    that ASKS which test. Any failure of the catalog lookup leaves the plan exactly as the planner made it.
  plan_without_model  both models unavailable: only a message that is nothing but a request for recognized tests (plus a day, a place
                    or a sector that code reads) becomes a laboratory search; anything else still gets the outage answer.

Nothing here books, chooses a laboratory or invents a test name: the search, the laboratory list, the choice, the day, the
verification and the booking stay the existing workflow's, with its eligibility, tenant and authorization rules.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from medmind.entity_resolution.lexicon import FILLER, TYPE_WORDS, concept_terms
from medmind.entity_resolution.normalize import key

logger = logging.getLogger(__name__)

MAX_TERMS = 5                      # a laboratory choice holds 1 to 5 tests
MAX_QUERIES = 8                    # catalog searches for one message
LAB_ORG_TYPE = "diagnostic_lab"
LAB_TEST_TYPES = ("diagnostic",)   # the L-1 rule (handoff.links.LAB_TEST_TYPES)
_NOT_A_TEST = frozenset({"consultation"})          # the lexicon's "كشف / consultation" concept is a visit, not a laboratory test

# words that say the patient asks for a laboratory TEST (key form) ...
_TEST_WORDS = frozenset(key(w) for w in (
    "test", "tests", "analysis", "تحليل", "تحاليل", "التحليل", "التحاليل", "ta7lil", "ta7leel", "tahlil", "ta7alil", "ta7aleel",
))
# ... and words that name the kind of PLACE (a laboratory): evidence for a catalog lookup, never alone a reason to ask for a test
# ("I need a lab near me" stays a search for laboratories)
_LAB_WORDS = _TEST_WORDS | frozenset(key(w) for w in ("lab", "labs", "laboratory", "معمل", "معامل", "مختبر"))
# request words around a test name (key form); a day, a place, a sector or a kind of place is read apart
_REQUEST = _LAB_WORDS | frozenset(key(w) for w in (
    "analyses", "laboratories", "check", "checkup", "do", "get", "make", "book", "booking", "appointment", "like", "would", "to",
    "my", "me", "please", "on", "at", "in", "show", "find", "search", "list", "where", "can", "could", "you", "we", "us", "need",
    "want", "wanna", "id", "im", "looking", "look", "done", "next", "this", "week",
    "اعمل", "عمل", "اعمله", "اعملها", "نعمل", "احجز", "حجز", "احجزلي", "عاوزه", "عايزه", "عاوزة", "عايزة", "محتاجه", "محتاجة", "ممكن",
    "لو", "سمحت", "من", "فضلك", "يوم", "بكره", "بكرا", "النهارده", "انهارده", "بعد", "اعملي", "لي", "ليا",
    "a3mel", "a3mal", "na3mel", "3ayez", "3ayza", "3awez", "3awza", "3aiz", "momken", "mmkn", "a7gez", "e7gez", "bokra", "el",
    "fel", "fi", "ana", "lw", "law", "sama7t", "m7tag", "me7tag", "m7taga", "me7taga", "a3ml",
))
_SECTOR = frozenset(key(w) for w in ("public", "private", "government", "governmental", "حكومي", "حكومى", "خاص", "خاصه", "خاصة"))
_JOIN = frozenset(key(w) for w in ("and", "&", "+", "و", "w", "wa", "plus", "with", "مع"))
_DATE = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", re.I)
_TOKEN = re.compile(r"[^\s,،؛;]+|[,،؛;]")


@dataclass(frozen=True)
class LabTest:
    name_ar: str
    name_en: str

    def name(self, language: str) -> str:
        return (self.name_ar if language == "ar" else self.name_en) or self.name_en or self.name_ar


@dataclass(frozen=True)
class TermRead:
    term: str
    status: str                                  # "test" | "ambiguous" | "none"
    test: LabTest | None = None
    choices: tuple[LabTest, ...] = ()


@dataclass
class LabReading:
    terms: list[str] = field(default_factory=list)
    rest: list[str] = field(default_factory=list)          # the leftover phrases (no lexicon concept), each a candidate test
    concept_forms: dict[str, tuple[str, ...]] = field(default_factory=dict)    # term -> the other forms of its lexicon concept
    asks_lab: bool = False                                 # a laboratory word is in the message ("test", "تحليل", "lab", "معمل")
    asks_test: bool = False                                # a laboratory TEST word is in the message ("test", "تحليل", "ta7lil")


def _same(word: str, form_word: str) -> bool:
    """A word of the message is the form's word, or the form's word with the Arabic "and" written onto it ("ووظائف" = "و" + "وظائف")."""
    return word == form_word or (word.startswith("و") and len(word) > 3 and word[1:] == form_word)


def _at(words: list[str], form: tuple[str, ...]) -> int | None:
    n = len(form)
    return next((s for s in range(len(words) - n + 1) if all(_same(words[s + j], form[j]) for j in range(n))), None)


def _concepts_of(words: list[str]) -> set[str]:
    found = set()
    for concept, forms in concept_terms("service").items():
        if concept in _NOT_A_TEST:
            continue
        for form in forms:
            if _at(words, form) is not None:
                found.add(concept)
                break
    return found


def reading_terms(message: str, plan: Any = None) -> LabReading:
    """What in ``message`` (and the plan) may name a laboratory test; pure text."""
    from medmind.consultation_policy import explicit_day_text
    from medmind.entity_resolution.places import stated_place

    reading = LabReading()
    text = _DATE.sub(" ", str(message or "")[:400])
    tokens = [(raw, key(raw).split()) for raw in _TOKEN.findall(text)]
    tokens = [(raw, parts) for raw, parts in tokens if parts or raw in ",،؛;"]
    flat = [(i, part) for i, (_, parts) in enumerate(tokens) for part in parts]
    words = [part for _, part in flat]
    reading.asks_lab = any(w in _LAB_WORDS for w in words)
    reading.asks_test = any(w in _TEST_WORDS for w in words)

    used: set[int] = set()
    terms: list[str] = []
    for value in list(getattr(plan, "lab_tests", None) or []) + [getattr(plan, "service_query", None)]:
        if isinstance(value, str) and value.strip():
            terms.append(value.strip()[:100])
    all_forms = concept_terms("service")
    for concept, forms in all_forms.items():
        if concept in _NOT_A_TEST:
            continue
        for form in forms:                                     # longest first
            n = len(form)
            hit = _at(words, form)
            if hit is not None:
                indexes = sorted({flat[j][0] for j in range(hit, hit + n)})
                used |= set(indexes)
                said = " ".join(tokens[i][0] for i in indexes)          # the patient's own spelling
                if said.startswith("وو"):
                    said = said[1:]
                terms.append(said)
                reading.concept_forms[said] = tuple(" ".join(f) for f in forms if f != form)
                break

    place = stated_place(message)
    place_words = set(key(place).split()) if place else set()
    day = explicit_day_text(message)
    day_words = set(key(day).split()) if day else set()

    def ignorable(parts: list[str]) -> bool:
        return all(p in FILLER or p in _REQUEST or p in place_words or p in day_words or p in _SECTOR or p in TYPE_WORDS
                   or p.isdigit() for p in parts)

    phrase: list[str] = []
    for i, (raw, parts) in enumerate(tokens):
        if i in used or not parts or (parts and all(p in _JOIN for p in parts)) or ignorable(parts):
            if phrase:
                reading.rest.append(" ".join(phrase))
                phrase = []
            continue
        word = raw.strip(" ؟?!.:-")
        phrase.append(word[1:] if word.startswith("وو") else word)
    if phrase:
        reading.rest.append(" ".join(phrase))
    reading.rest = [r for r in reading.rest if 2 <= len(r) <= 100][:MAX_TERMS]

    seen: set[str] = set()
    for term in terms + reading.rest:
        k = key(term)
        if k and k not in seen:
            seen.add(k)
            reading.terms.append(term)
    reading.terms = reading.terms[:MAX_TERMS]
    return reading


def has_lab_evidence(reading: LabReading, plan: Any = None) -> bool:
    """The catalog is asked only when something says "laboratory test": a lexicon test concept, a laboratory word, or the planner's
    own laboratory reading (a plain "I need a general doctor visit" costs no catalog search)."""
    return bool(reading.concept_forms or reading.asks_lab or getattr(plan, "lab_tests", None)
                or getattr(plan, "booking_type", None) == "lab")


def no_article(text: str) -> str:
    """Every word without "ال", as a catalog may write it."""
    return " ".join(w[2:] if w.startswith("ال") and len(w) >= 4 else w for w in key(text).split())


def queries_for(reading: LabReading) -> list[str]:
    """The catalog searches for a reading: each phrase, then the other forms of its concept (aliases), at most MAX_QUERIES."""
    from medmind.engine.discovery.replies.services import term_variants

    out: list[str] = []
    for term in reading.terms:
        for form in [term, *reading.concept_forms.get(term, ())[:2]]:
            for variant in (*term_variants(form)[:2], no_article(form)):    # "صورة الدم" is written "صورة دم كاملة" in the catalog
                if variant not in out:
                    out.append(variant)
    return out[:MAX_QUERIES]


def lab_test_rows(rows: list[Any]) -> list[dict[str, Any]]:
    """Only a laboratory's bookable tests (diagnostic_lab, service_type diagnostic), from the catalog rows."""
    return [r for r in rows if isinstance(r, dict) and r.get("org_type") == LAB_ORG_TYPE
            and (r.get("service_type") or "") in LAB_TEST_TYPES and (r.get("service_name_en") or r.get("service_name_ar"))]


def read_term(term: str, rows: list[dict[str, Any]]) -> TermRead:
    """The ONE laboratory test ``term`` confidently means among the catalog's laboratory tests (shared resolver), or why not."""
    from medmind.entity_resolution import Entity, resolve

    tests: dict[str, LabTest] = {}
    for row in lab_test_rows(rows):
        test = LabTest(" ".join(str(row.get("service_name_ar") or "").split()), " ".join(str(row.get("service_name_en") or "").split()))
        tests.setdefault(key(test.name_en) + "|" + key(test.name_ar), test)
    entities = [Entity("service", tid, tuple(n for n in (t.name_ar, t.name_en) if n)) for tid, t in tests.items()]
    resolution = resolve(term, entities, kind="service")
    if resolution.status == "none" or not resolution.matches:
        return TermRead(term, "none")
    head = resolution.matches[0]
    if head.approximate:
        return TermRead(term, "ambiguous", choices=(tests[head.entity.id],))
    if resolution.status == "resolved":
        return TermRead(term, "test", tests[head.entity.id])
    tied = [m for m in resolution.top() if not m.approximate]
    same = None
    for m in tied:
        found = set().union(*(_concepts_of(key(n).split()) for n in m.entity.names)) if m.entity.names else set()
        same = found if same is None else same & found
    if tied and same:
        # two names of the same test: the shortest one (contained in the others, so one search finds them all)
        names = sorted((tests[m.entity.id] for m in tied), key=lambda t: (len(t.name_en or t.name_ar), t.name_en))
        return TermRead(term, "test", names[0])
    return TermRead(term, "ambiguous", choices=tuple(dict.fromkeys(tests[m.entity.id] for m in tied)))


def _has_target(plan: Any) -> bool:
    kind = getattr(plan, "booking_type", None)
    if kind == "lab":
        return bool(getattr(plan, "lab_tests", None) or getattr(plan, "service_query", None))
    return bool(getattr(plan, "specialty", None) or getattr(plan, "doctor_name", None) or getattr(plan, "service_query", None))


def needs_lab_reading(plan: Any, stored_criteria: Any = None) -> bool:
    """A plan that may hide a laboratory request (cheap: no I/O). Never an information question, a manage request, a doctor or
    specialty search, a choice of a place, a laboratory search that already names its tests, or a follow-up of a search that has
    its target already."""
    if getattr(plan, "action", None) not in ("search", "clarify") or getattr(plan, "manage", None):
        return False
    if getattr(plan, "info_topic", None) is not None or getattr(plan, "provider_reference", None):
        return False
    if getattr(plan, "specialty", None) or getattr(plan, "doctor_name", None):
        return False
    kind = getattr(plan, "booking_type", None)
    if kind == "lab":
        return not getattr(plan, "lab_tests", None)
    if getattr(plan, "lab_tests", None):
        return True                                    # tests named under another booking type
    if getattr(plan, "service_query", None):
        return False                                   # a doctor's service search the model made: its own target
    if stored_criteria is not None and getattr(plan, "search_scope", None) != "new":
        stored_kind = getattr(stored_criteria, "booking_type", None)
        if stored_kind in ("doctor", "lab") and _has_target(stored_criteria):
            return False                               # a follow-up of a search that knows what it looks for
    return True


def lab_plan(plan: Any, tests: list[LabTest], language: str) -> Any:
    """``plan`` as a laboratory search for ``tests`` (none: the laboratory search asks which test); the rest of it is kept."""
    from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan

    data = plan.model_dump(exclude_none=True)
    data.update(action="search", booking_type="lab", lab_tests=[t.name(language) for t in tests][:MAX_TERMS],
                org_types=[LAB_ORG_TYPE])
    data.pop("service_query", None)                    # the laboratory search reads the tests (search.service._lab_terms)
    return GlobalDiscoveryPlan.model_validate(data)


async def read_terms(service: Any, reading: LabReading) -> dict[str, TermRead] | None:
    """Each phrase read against the catalog (one search per query); None when the catalog cannot be read."""
    lookup = getattr(service, "lab_test_rows", None)
    queries = queries_for(reading)
    if lookup is None or not queries:
        return None
    try:
        rows = await lookup(queries)
    except Exception as exc:                            # the plan stays the planner's; categories only
        logger.warning("global_lab_tests_catalog_unavailable error_type=%s", type(exc).__name__)
        return None
    return {term: read_term(term, rows) for term in reading.terms}


async def read_lab_request(plan: Any, message: str, *, stored_criteria: Any, service: Any, language: str) -> Any:
    """The turn's plan, a laboratory search when the message names catalog laboratory tests the planner did not make one of."""
    if only_a_kind(plan, message):
        logger.info("global_lab_tests_asked reason=only_a_kind")
        return lab_plan(plan, [], language)
    if not needs_lab_reading(plan, stored_criteria):
        return plan
    reading = reading_terms(message, plan)
    if not reading.terms or not has_lab_evidence(reading, plan):
        return plan
    read = await read_terms(service, reading)
    if read is None:
        return plan
    tests = list(dict.fromkeys(r.test for r in read.values() if r.status == "test"))
    unclear = [r for r in read.values() if r.status == "ambiguous"]
    if tests and not unclear:
        logger.info("global_lab_tests_from_catalog tests=%d planner_booking_type=%s", len(tests), getattr(plan, "booking_type", None))
        return lab_plan(plan, tests, language)
    if unclear or (reading.asks_test and not _has_target(plan) and not reading.concept_forms):
        # a test the catalog does not confirm as ONE laboratory test: a laboratory search that asks which test
        logger.info("global_lab_tests_asked reason=%s", "ambiguous" if unclear else "unknown")
        return lab_plan(plan, [], language)
    return plan


async def plan_without_model(message: str, *, service: Any, language: str) -> Any:
    """Both models unavailable: a laboratory search built only from what code read and the catalog confirmed, or None."""
    from medmind.consultation_policy import explicit_day_text
    from medmind.engine.discovery.planning.intent import said_sector
    from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan
    from medmind.entity_resolution.places import stated_place

    reading = reading_terms(message)
    if not reading.terms or not has_lab_evidence(reading):
        return None
    read = await read_terms(service, reading)
    if not read or any(r.status != "test" for r in read.values()):
        return None                                   # something in the message is not a confirmed test: no guess
    tests = list(dict.fromkeys(r.test for r in read.values()))
    data: dict[str, Any] = {"action": "search", "booking_type": "lab", "org_types": [LAB_ORG_TYPE],
                            "lab_tests": [t.name(language) for t in tests][:MAX_TERMS]}
    dated = re.search(r"\b\d{4}-\d{1,2}-\d{1,2}\b", message or "")
    day = dated.group(0) if dated else explicit_day_text(message)
    if day:
        data["date_text"] = day
    place = stated_place(message)
    if place:
        data["location"] = place
    sector = said_sector(message)
    if sector:
        data["sector_type"] = sector
    logger.info("global_lab_tests_without_model tests=%d", len(tests))
    return GlobalDiscoveryPlan.model_validate(data)


# "تحليل دم", "a blood test": a kind of test, never one test (and never a CBC)
_KIND_WORDS = frozenset(key(w) for w in ("دم", "الدم", "dam", "dmm", "blood", "samples", "sample", "عينة", "عينه", "شوية", "بعض", "some"))
_TESTS = _TEST_WORDS | frozenset(key(w) for w in ("ta7lel", "tahleel", "tahlel", "work", "bloodwork"))


def _is_a_kind(text: str) -> bool:
    words = [w for w in key(text).split() if w not in ("a", "of", "for", "the")]
    return bool(words) and all(w in _KIND_WORDS or w in _TESTS for w in words)


def kind_of_test(message: str) -> bool:
    """The whole message is "تحليل دم", "a blood test" or "تحاليل", with the words around a wish."""
    words = [w for w in key(message).split() if w not in _WISH]
    return _is_a_kind(" ".join(words))


_WISH = frozenset(key(w) for w in ("عايز", "عايزة", "عاوز", "عاوزة", "اعمل", "أعمل", "نعمل", "محتاج", "محتاجة", "لا", "يعني", "i", "want", "need", "to", "do", "3ayez", "3ayz", "a3mel"))


def only_a_kind(plan: Any, message: str) -> bool:
    """The tests of the plan are only "a blood test" / "تحاليل": which one is asked."""
    said = [str(t) for t in (getattr(plan, "lab_tests", None) or []) if str(t).strip()] or [str(getattr(plan, "service_query", None) or "")]
    said = [t for t in said if t]
    return bool(said) and all(_is_a_kind(t) for t in said)


def keep_lab_booking(plan: Any, stored_criteria: Any) -> Any:
    """
    A laboratory booking with its tests stays one when the planner turns a follow-up ("on Sunday", "in Maadi") into a doctor plan
    that names no doctor, specialty or service and does not start a new search: the tests are not dropped (they would be, with a
    new doctor search asking "which specialty").
    """
    if (
        getattr(stored_criteria, "booking_type", None) == "lab"
        and getattr(stored_criteria, "lab_tests", None)
        and getattr(plan, "booking_type", None) == "doctor"
        and getattr(plan, "search_scope", None) != "new"
        and not (plan.specialty or plan.doctor_name or plan.service_query)
        and plan.action == "search"
    ):
        logger.info("global_lab_booking_kept reason=doctor_plan_without_target")
        return plan.model_copy(update={"booking_type": "lab", "org_types": [LAB_ORG_TYPE]})
    return plan
