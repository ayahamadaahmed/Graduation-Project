"""
Global AI Search, Stage 3D: the services of the ONE provider the patient chose.

Install as  agent\\medmind\\global_service_reply.py  (new file).

  * which messages are a question about the chosen provider's services ("عندهم صورة دم؟", "فيه تحليل سكر؟", "وريني التحاليل اللي
    عندهم", "Do they offer CBC?", "What services do they have?"): deterministic, before the planner; a message that also speaks of
    doctors, days, times, bookings, prices or branches is left to the planner;
  * the forms of a term the catalog search is tried with (as typed, without a leading "تحليل" / "test", with plain alef ...);
  * the server's fixed replies: verified service names only (Arabic and English as the catalog has them), no price, no duration, no
    appointment time (none is confirmed by this search), and a grounded "not found here" that says how many OTHER places offer it;
  * the snapshot of the services shown (DisplayedServices, for Stage 3E): built from backend rows only, all of the chosen provider.

Every service_id and provider_id comes from the backend (search_global_services with provider_id: SQL-scoped). Nothing is booked,
nothing is written to any database; the session state only remembers what was shown.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from medmind.entity_ids import entity_id

from medmind.engine.discovery.choice.identity import _DIACRITICS, normalize

SERVICE_FIELDS = ("provider_id", "provider_name", "org_type", "service_id", "service_name_ar", "service_name_en", "service_type")
SERVICE_SEARCH_LIMIT = 50          # the backend's maximum: at this many rows the list may be cut
MAX_SHOWN = 20                     # DisplayedServices holds at most 20 entries
MAX_TERMS = 3

_TOKEN = re.compile(r"\w+")
_LETTER = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class ServiceQuestion:
    """kind "specific": is <term> offered there; kind "list": which services are offered there."""
    kind: Literal["specific", "list"]
    term: str | None = None
    price: bool = False                # Stage 3D final: the patient asked what it costs ("تحليل السكر بكام؟")


# ------------------------------------------------------------------------------------------------ words (normalized forms)
_LEAD = frozenset({
    "طب", "طيب", "و", "وهل", "هل", "بس", "يا", "تري", "اوك", "تمام", "ماشي", "طيب", "يعني", "كمان", "برضه", "برضو",
    "ok", "okay", "and", "so", "also", "then", "well", "hmm", "but", "please",
})
_AR_HAVE = frozenset({"عندهم", "عندكم", "عنده", "عندها", "عندك", "عندكو", "وعندهم"})
_AR_THERE = frozenset({"فيه", "في", "وفيه", "هل يوجد", "يوجد"})
_AR_DO = frozenset({"بيعملوا", "بيعملو", "بيعمل", "بتعمل", "بيقدموا", "بيقدمو", "بيقدم", "بتقدم", "بيوفروا", "بيوفر", "بتوفر"})
_AR_CAN = frozenset({"ينفع", "ممكن", "اقدر", "نقدر"})
_AR_DO_ME = frozenset({"اعمل", "نعمل", "اعمله", "اعملها", "اعمل", "اخد", "اعمللي"})
_AR_TAIL = frozenset({"عندهم", "عندكم", "هناك", "موجود", "موجوده", "ولا", "لا", "كمان", "برضه", "برضو", "عنده", "عندها", "فيه", "هنا"})
_POLITE_TAIL = (("لو", "سمحت"), ("من", "فضلك"), ("please",), ("pls",), ("plz",))

_EN_SUBJECT = frozenset({"they", "you", "u", "it", "this", "that", "the", "lab", "laboratory", "hospital", "clinic", "center", "centre",
                         "place"})
_EN_VERB = frozenset({"have", "offer", "do", "provide", "perform", "carry", "run", "make", "got"})
_EN_ARTICLE = frozenset({"a", "an", "any", "the", "some"})
_EN_TAIL = frozenset({"there", "here", "available", "too", "also", "at", "in", "this", "that", "the", "lab", "laboratory", "hospital",
                      "clinic", "center", "centre", "place", "please", "them", "they"})

# a message that names any of these is not only a service question: the planner reads it (a doctor search, a day, a booking ...)
_NOT_A_SERVICE_QUESTION = frozenset({
    # doctors and specialties
    "دكتور", "دكتوره", "دكاتره", "الدكتور", "الدكتوره", "الدكاتره", "طبيب", "اطباء", "الاطباء", "دكاتر", "تخصص", "التخصص", "تخصصات", "التخصصات",
    "اقسام", "الاقسام", "departments", "department",
    "doctor", "doctors", "dr", "physician", "physicians", "specialist", "specialty", "specialties",
    # days, times, appointments, booking
    "ميعاد", "مواعيد", "المواعيد", "معاد", "موعد", "حجز", "الحجز", "احجز", "نحجز", "احجزلي", "بكره", "بكرا", "النهارده", "انهارده",
    "الساعه", "ساعه", "امتي", "يوم", "اليوم", "الصبح", "بالليل", "الاسبوع", "السبت", "الحد", "الاحد", "الاتنين", "التلات", "الاربع",
    "الخميس", "الجمعه",
    "appointment", "appointments", "book", "booking", "slot", "slots", "tomorrow", "today", "tonight", "when", "time", "times",
    "schedule", "hours", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "week",
    # branches
    "فرع", "فروع", "الفرع", "branch", "branches",
})

# "which services": the words that name every service of a kind rather than one service
_ALL_KIND = frozenset({"تحاليل", "التحاليل", "خدمات", "الخدمات", "فحوصات", "الفحوصات", "services", "tests", "exams", "lab tests"})
_ALL_REST = frozenset({
    "ايه", "اي", "تانيه", "تانيين", "اخري", "التانيه", "كلها", "اللي", "الي", "عندهم", "عندكم", "هناك", "موجوده", "المتاحه",
    "المسجله", "بتاعتهم", "بيعملوها", "بيقدموها", "كل", "هي", "هما", "تاني", "غير", "دي",
    "other", "else", "all", "do", "does", "they", "it", "have", "offer", "provide", "there", "this", "that", "lab", "laboratory",
    "hospital", "clinic", "center", "place", "available", "are", "is", "their", "its", "the", "me", "of", "any", "can", "you",
})
_AR_SHOW = frozenset({"وريني", "ورينا", "اعرض", "اعرضلي", "اعرضي", "قولي", "قوللي", "عرفني", "شوفلي"})
_AR_WANT = frozenset({"عايز", "عاوز", "عايزه", "عاوزه", "ممكن", "حابب"})
_AR_SEE = frozenset({"اشوف", "اعرف", "نشوف", "نعرف"})
_EN_SHOW = frozenset({"show", "list", "tell"})

# words that only say what kind of service it is (left out of a term's search forms, not required in a name)
_GENERIC_TERM = frozenset({
    "تحليل", "تحاليل", "التحليل", "التحاليل", "فحص", "الفحص", "خدمه", "الخدمه", "خدمات", "اشعه", "الاشعه", "عمل", "بتاع", "بتاعه",
    "test", "tests", "scan", "scans", "exam", "service", "the", "a", "an", "of", "for", "lab", "laboratory",
})
# the words that start the name of a kind of service ("في تحليل سكر؟", "في أشعة؟")
_SERVICE_KIND = frozenset({
    "تحليل", "تحاليل", "فحص", "فحوصات", "خدمه", "خدمات", "اشعه", "سونار", "رنين", "مقطعيه", "ايكو", "رسم", "منظار", "تطعيم",
    "جلسه", "جلسات", "عمليه",
})
_LEADING_GENERIC = frozenset({"تحليل", "تحاليل", "التحليل", "فحص", "الفحص", "خدمه", "test", "a", "an", "the", "for"})


def _tokens(text: str) -> tuple[list[str], list[str]]:
    """(the patient's words without diacritics, their normalized forms): the same positions in both lists."""
    words = _TOKEN.findall(_DIACRITICS.sub("", str(text or "")).replace("_", " "))
    pairs = [(word, normalize(word)) for word in words]
    pairs = [(word, form) for word, form in pairs if form]
    return [w for w, _ in pairs], [f for _, f in pairs]


def _strip_tail(original: list[str], forms: list[str], tail: frozenset[str]) -> tuple[list[str], list[str]]:
    changed = True
    while changed and forms:
        changed = False
        for phrase in _POLITE_TAIL:
            if tuple(forms[-len(phrase):]) == phrase and len(forms) > len(phrase):
                original, forms, changed = original[:-len(phrase)], forms[:-len(phrase)], True
        if forms and forms[-1] in tail and len(forms) > 1:
            original, forms, changed = original[:-1], forms[:-1], True
    return original, forms


def _term(original: list[str]) -> str | None:
    """The service the patient named, as typed; None when it is not a service (a list number or ordinal, a kind of place, "another")."""
    from medmind.engine.discovery.choice.identity import ORDINALS, _OTHER_AFTER, _OTHER_BEFORE, _PLACE_NOUNS

    term = " ".join(original).strip()
    if not 2 <= len(term) <= 100 or not _LETTER.search(term):
        return None
    forms = [normalize(word) for word in original]
    if any(f in ORDINALS or f in _PLACE_NOUNS or f in _OTHER_AFTER or (f in _OTHER_BEFORE and f != "a") or f.isdigit() for f in forms):
        return None
    return term


def _is_all_kind(forms: list[str]) -> bool:
    joined = " ".join(forms)
    kinds = [f for f in forms if f in _ALL_KIND] or (["lab tests"] if "lab tests" in joined else [])
    return bool(kinds) and all(f in _ALL_KIND or f in _ALL_REST or f in ("lab",) for f in forms)


# Stage 3D final: a price question about a service of the chosen place ("تحليل السكر بكام؟", "How much is CBC?") is a service question
# whose answer says the price is not confirmed (no price is ever given: none is verified)
_PRICE = frozenset({"سعر", "السعر", "سعره", "سعرها", "بكام", "تمن", "التمن", "تمنه", "تكلفه", "price", "prices", "cost", "costs", "fee",
                    "fees", "much"})
_PRICE_FILLER = frozenset({"كام", "هو", "هي", "ايه", "اد", "قد", "how", "is", "does", "the", "what", "s", "of", "for", "a", "an", "it"})


def service_question(message: str) -> ServiceQuestion | None:
    """The question, with ``price`` set when the patient also asked what it costs."""
    original, forms = _tokens(message)
    if any(f in _PRICE for f in forms):
        kept = [(o, f) for o, f in zip(original, forms) if f not in _PRICE]
        rest = " ".join(o for o, _ in kept)
        found = _service_question(rest) if rest else None
        if found is None and kept:
            # "تحليل السكر بكام؟", "How much is CBC?": what is left after the price words is the service
            core = [(o, f) for o, f in kept if f not in _PRICE_FILLER and f not in _LEAD]
            o, f = _strip_tail([w for w, _ in core], [w for _, w in core], _AR_TAIL | _EN_TAIL)
            term = _term(o) if f and not any(w in _NOT_A_SERVICE_QUESTION for w in f) else None
            found = ServiceQuestion("specific", term) if term else None
        return ServiceQuestion(found.kind, found.term, price=True) if found is not None else None
    return _service_question(message)


def _service_question(message: str) -> ServiceQuestion | None:
    """
    A message that is ONLY a question about the chosen provider's services, or None (the turn goes on to the planner).

    Never a choice from the list or a request to leave the place (those are read before this), never a doctor, day, time, booking,
    price or branch question.
    """
    original, forms = _tokens(message)
    if not forms or len(forms) > 14 or any(f in _NOT_A_SERVICE_QUESTION for f in forms):
        return None

    while forms and forms[0] in _LEAD and len(forms) > 1:
        original, forms = original[1:], forms[1:]

    # ---- every service ("وريني التحاليل اللي عندهم", "عندهم تحاليل إيه؟", "إيه الخدمات اللي عندهم؟", "What services do they have?")
    head = forms[0]
    if head in _AR_SHOW or head in _EN_SHOW or (head in _AR_WANT and len(forms) > 1 and forms[1] in _AR_SEE):
        rest = forms[2:] if head in _AR_WANT else forms[1:]
        if _is_all_kind(rest):
            return ServiceQuestion("list")
    if head in ("ايه", "اي", "what", "which") and _is_all_kind(forms[1:]):
        return ServiceQuestion("list")
    if forms in (["عندهم", "ايه"], ["فيه", "ايه"], ["ايه", "اللي", "عندهم"], ["what", "else", "do", "they", "have"],
                 ["what", "else", "do", "they", "offer"], ["what", "do", "they", "offer"], ["what", "do", "they", "have"]):
        return ServiceQuestion("list")
    if forms[:2] in (["any", "other"], ["are", "there"]) and _is_all_kind(forms[2:]):
        return ServiceQuestion("list")

    # ---- one service, Arabic: "عندهم X؟", "فيه X؟", "بيعملوا X؟", "ينفع أعمل X هناك؟", "X عندهم؟"
    start = None
    if head == "في" and not (len(forms) > 1 and (forms[1] in _SERVICE_KIND or forms[-1] in ("عندهم", "عندكم", "هناك"))):
        # "في القاهرة" / "طيب في الجيزة" is a place; "في" asks "is there" only before a kind of service or with "عندهم"
        return None
    if head in _AR_HAVE or head in _AR_THERE or head in _AR_DO:
        start = 1
        if len(forms) > 2 and forms[1] in (_AR_HAVE | _AR_THERE | _AR_DO | {"هناك"}):
            start = 2
    elif head in _AR_CAN and len(forms) > 2 and forms[1] in _AR_DO_ME:
        start = 2
    if start is not None:
        o, f = _strip_tail(original[start:], forms[start:], _AR_TAIL)
        if not f:
            return None
        if _is_all_kind(f):
            return ServiceQuestion("list")
        term = _term(o)
        return ServiceQuestion("specific", term) if term else None

    if len(forms) >= 2 and forms[-1] in ("عندهم", "عندكم", "هناك") and _LETTER.search(" ".join(original[:-1])):
        o, f = _strip_tail(original[:-1], forms[:-1], _AR_TAIL)
        if any(word in _AR_HAVE | _AR_THERE for word in f):
            return None
        if _is_all_kind(f):
            return ServiceQuestion("list")
        term = _term(o)
        return ServiceQuestion("specific", term) if term else None

    # ---- one service, English: "Do they offer CBC?", "Does this lab have X", "Is there an MRI?", "Can I do X there?"
    i = None
    if head in ("do", "does") and len(forms) > 2:
        j = 1
        while j < len(forms) and forms[j] in _EN_SUBJECT and j < 4:
            j += 1
        if j > 1 and j < len(forms) and forms[j] in _EN_VERB:
            i = j + 1
    elif forms[:2] in (["is", "there"], ["are", "there"]):
        i = 2
    elif head in ("can", "could") and len(forms) > 3 and forms[1] in ("i", "we") and forms[2] in ("do", "get", "have", "take"):
        i = 3
    elif forms[:2] in (["they", "have"], ["they", "offer"]) or forms[:3] == ["have", "they", "got"]:
        i = 3 if forms[0] == "have" else 2
    if i is not None:
        o, f = original[i:], forms[i:]
        while f and f[0] in _EN_ARTICLE:
            o, f = o[1:], f[1:]
        o, f = _strip_tail(o, f, _EN_TAIL)
        if not f:
            return None
        if _is_all_kind(f):
            return ServiceQuestion("list")
        term = _term(o)
        return ServiceQuestion("specific", term) if term else None

    return None


# ------------------------------------------------------------------------------------------------ the forms a term is searched with
def _plain_alef(text: str) -> str:
    return text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا"}))


def term_variants(term: str) -> list[str]:
    """
    The texts the catalog search is tried with, in order, until one finds something: as typed; without a leading generic word
    ("تحليل سكر" -> "سكر", "test" ...); with plain alef; without the article of the first word. At most 4, each 2..100 characters.
    """
    cleaned = " ".join(_DIACRITICS.sub("", str(term or "")).split()).strip(" ؟?!.،,؛;:-")
    words = cleaned.split()
    while len(words) > 1 and normalize(words[0]) in _LEADING_GENERIC:
        words = words[1:]
    core = " ".join(words)
    forms = [cleaned, core, _plain_alef(core)]
    if words and words[0].startswith("ال") and len(words[0]) > 4:
        forms.append(" ".join([words[0][2:]] + words[1:]))
    if any(word.endswith("ه") and len(word) > 2 for word in words):
        forms.append(" ".join(word[:-1] + "ة" if word.endswith("ه") and len(word) > 2 else word for word in words))
    out: list[str] = []
    for form in forms:
        form = form.strip()
        if 2 <= len(form) <= 100 and _LETTER.search(form) and form not in out:
            out.append(form)
    return out[:4]


def _stem(word: str) -> str:
    """'الكاملة' ~ 'كاملة' ~ 'كامله'; 'tests' ~ 'test' (normalized words)."""
    for prefix in ("وال", "بال", "لل", "ال"):
        if word.startswith(prefix) and len(word) - len(prefix) >= 2:
            word = word[len(prefix):]
            break
    if word.endswith("ه") and len(word) > 2:
        word = word[:-1]
    if word.isascii() and word.endswith("s") and len(word) > 3:
        word = word[:-1]
    return word


def term_words(term: str) -> list[str]:
    """The words of a term a service name must contain (kind words such as "تحليل" / "test" left out)."""
    return [_stem(w) for w in normalize(term).split() if w not in _GENERIC_TERM and len(_stem(w)) >= 2]


def probe_text(term: str) -> str | None:
    """
    The one word the catalog is searched with when no form of the whole term is found ("صورة دم كاملة" -> "كامل", which also finds
    "صورة الدم الكاملة"): the longest meaningful word, without its article and final ta marbuta. The rows found must then contain
    EVERY word of the term (name_matches).
    """
    best = None
    for word in _DIACRITICS.sub("", str(term or "")).split():
        word = word.strip(" ؟?!.،,؛;:-()")
        if normalize(word) in _GENERIC_TERM:
            continue
        for prefix in ("وال", "بال", "لل", "ال"):
            if word.startswith(prefix) and len(word) - len(prefix) >= 3:
                word = word[len(prefix):]
                break
        if word.endswith(("ة", "ه")) and len(word) > 3:
            word = word[:-1]
        if word and word[0] in "أإآ" and len(word) > 3:
            word = word[1:]
        if len(word) >= 3 and _LETTER.search(word) and (best is None or len(word) > len(best)):
            best = word
    return best


def name_matches(row: Mapping[str, Any], words: Sequence[str]) -> bool:
    """Every word of the term is a word of the service's Arabic or English name (or its code)."""
    if not words:
        return False
    own = {_stem(w) for key in ("service_name_ar", "service_name_en", "name", "code") for w in normalize(str(row.get(key) or "")).split()}
    return all(word in own for word in words)


# ------------------------------------------------------------------------------------------------ the backend rows
def clean_service_rows(rows: Sequence[Any], provider_id: str) -> list[dict[str, Any]]:
    """
    The rows of a provider-scoped service search, checked: every row is of THAT provider (anything else fails closed), has a valid
    service_id and a name; only the public fields are kept (never a price, a duration or anything else the backend might add); each
    service once, in the backend's order.
    """
    expected = entity_id(provider_id)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise RuntimeError("Invalid service record.")
        if str(row.get("provider_id") or "").lower() != expected:
            raise RuntimeError("Provider-scoped service search returned another provider's records.")
        try:
            service_id = entity_id(row.get("service_id"))
        except (TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError("Incomplete service record.") from exc
        name_ar = " ".join(str(row.get("service_name_ar") or "").split())
        name_en = " ".join(str(row.get("service_name_en") or "").split())
        if not (name_ar or name_en):
            raise RuntimeError("Incomplete service record.")
        if service_id in seen:
            continue
        seen.add(service_id)
        cleaned = {key: row.get(key) for key in SERVICE_FIELDS if key in row}
        cleaned.update(provider_id=expected, service_id=service_id, service_name_ar=name_ar or name_en, service_name_en=name_en or name_ar)
        out.append(cleaned)
    return out


@dataclass(frozen=True)
class ServiceLookup:
    """What one provider-scoped lookup found: rows of that provider only; ``query`` the text that found them (None: the listing)."""
    term: str | None
    rows: tuple[dict[str, Any], ...]
    query: str | None
    incomplete: bool
    matched_by: Literal["text", "words", "listing", "none", "resolved"]   # resolved: increment 1 entity resolution (the provider's own rows)


# ------------------------------------------------------------------------------------------------ the snapshot of what was shown
def build_displayed_services(*, provider_id: str, rows: Sequence[Mapping[str, Any]], query: str | None, incomplete: bool,
                             language: str | None):
    from medmind.engine.discovery.session.context import DisplayedService, DisplayedServices

    entries = []
    for row in rows[:MAX_SHOWN]:
        entries.append(DisplayedService(
            position=len(entries) + 1,
            shown_number=len(entries) + 1,
            service_id=entity_id(row["service_id"]),
            provider_id=entity_id(row["provider_id"]),
            service_name_ar=str(row["service_name_ar"])[:300],
            service_name_en=str(row["service_name_en"])[:300],
            service_type=str(row["service_type"])[:30] if row.get("service_type") else None,
        ))
    return DisplayedServices(
        provider_id=entity_id(provider_id),
        entries=tuple(entries),
        query=(query or None) and str(query)[:100],
        incomplete=bool(incomplete or len(rows) > MAX_SHOWN),
        language=language if language in ("ar", "en") else None,
    )


# ------------------------------------------------------------------------------------------------ the server's replies
def service_label(row: Mapping[str, Any], language: str) -> str:
    """The catalog's own names: in Arabic the Arabic name with the English one after it when they differ; in English the English one."""
    ar = " ".join(str(row.get("service_name_ar") or "").split())
    en = " ".join(str(row.get("service_name_en") or "").split())
    if language == "ar":
        if ar and en and normalize(ar) != normalize(en):
            return f"{ar} ({en})"
        return ar or en
    return en or ar


def other_place_words(org_type: str | None, language: str) -> str:
    """What the patient can say to look elsewhere (both are read as leaving the chosen place)."""
    if language == "ar":
        return "«معمل تاني»" if org_type == "diagnostic_lab" else "«مكان تاني»"
    return '"another laboratory"' if org_type == "diagnostic_lab" else '"another place"'


def not_confirmed(language: str, price: bool = False) -> str:
    """What is not confirmed yet: the appointment times always; the price only when the patient asked about it."""
    if price:
        return ("السعر مش ظاهر عندي، والمكان نفسه يقدر يأكده." if language == "ar"
                else "I don't have the price here; the place itself can confirm it.")
    return ""


def elsewhere_question(count: int, language: str) -> str:
    """The offer that follows "not here": answered "آه" / "ماشي" / "Yes" it shows the places that offer it (a read-only search)."""
    if language == "ar":
        return "ممكن أعرضهولك؟" if count == 1 else "ممكن أعرضهملك؟"
    return "Would you like me to show it?" if count == 1 else "Would you like me to show them?"


def search_elsewhere_question(org_type: str | None, language: str) -> str:
    if language == "ar":
        return f"ممكن أدوّرلك عليه في {'معمل' if org_type == 'diagnostic_lab' else 'مكان'} تاني؟"
    return f"Would you like me to look for it at another {'laboratory' if org_type == 'diagnostic_lab' else 'place'}?"


def _others_sentence(count: int | None, incomplete: bool, places: Sequence[Mapping[str, Any]], org_type: str | None,
                     language: str) -> tuple[str, str | None]:
    """(the sentence after "not here", the offer question it ends with or None). Places are named from verified rows only."""
    from medmind.engine.discovery.replies.receptionist import joined, place_names

    if count is None:
        question = search_elsewhere_question(org_type, language)
        return " " + question, question
    if count == 0:
        return ((" ومش ظاهر كمان في أماكن تانية بنفس الشروط. ممكن نجرّب اسم تاني للخدمة." if language == "ar"
                 else " No other place offers it under the same conditions either. We could try another name for the service."), None)
    names = place_names(places, language)
    more = incomplete or count > len(names)
    question = elsewhere_question(count, language)
    if language == "ar":
        where = (joined(names, language) + (" وأماكن تانية" if more else "")) if names else "أماكن تانية بنفس الشروط"
        return f" بس موجود في {where}. {question}", question
    where = (joined(names, language) + (" and other places" if more else "")) if names else "other places with the same preferences"
    return f" It is offered at {where}. {question}", question


def _numbered(rows: Sequence[Mapping[str, Any]], language: str, start: int = 1) -> list[str]:
    return [f"{start + i}. {service_label(row, language)}" for i, row in enumerate(rows)]


def scoped_reply(
    *,
    place: str,
    org_type: str | None,
    lookups: Sequence[ServiceLookup],
    language: str,
    list_all: bool = False,
    others: Mapping[str, tuple[int | None, bool, Sequence[Mapping[str, Any]]]] | None = None,
    price: bool = False,
) -> tuple[str, list[dict[str, Any]], str | None]:
    """
    (reply, the rows shown in number order, the offer question the reply ends with or None) for one service turn inside the chosen
    place. Only rows of the lookups are named; the reply says the appointment times (and, when asked, the price) are not confirmed,
    and never claims any.
    """
    ar = language == "ar"
    other = other_place_words(org_type, language)
    others = others or {}
    shown: list[dict[str, Any]] = []
    lines: list[str] = []

    if list_all:
        rows = list(lookups[0].rows) if lookups else []
        if not rows:
            text = (f"مفيش خدمات ظاهرة لـ {place} دلوقتي. نشوف مكان تاني؟" if ar
                    else f"No services are registered for {place} right now. Say {other} to look elsewhere.")
            return text, [], None
        shown = rows[:MAX_SHOWN]
        head = f"الخدمات في {place}:" if ar else f"The services at {place}:"
        lines = [head, *_numbered(shown, language)]
        if lookups[0].incomplete or len(rows) > len(shown):
            lines.append("وفيه خدمات تانية، واسم الخدمة المطلوبة يكفي." if ar
                         else "There are more services than shown here; ask for the one you need by name.")
        lines += filter(None, [not_confirmed(language, price)])
        lines.append("أنهي واحدة فيهم محتاجينها؟" if ar else "Which one do you need?")
        return "\n".join(lines), shown, None

    found = [lookup for lookup in lookups if lookup.rows]
    missing = [lookup for lookup in lookups if not lookup.rows]

    if len(lookups) == 1 and missing:
        term = missing[0].term or ""
        text = (f"«{term}» مش ظاهر ضمن خدمات {place} حاليًا." if ar else f"\"{term}\" isn't listed among the services of {place} right now.")
        if missing[0].incomplete:
            text += (" ممكن يكون موجود ومش ظاهر هنا." if ar else " It may be there but not shown here.")
        count, capped, places = others.get(term, (None, False, ()))
        sentence, question = _others_sentence(count, capped, places, org_type, language)
        if ar and sentence.startswith(" بس") and text.endswith("."):
            text = text[:-1] + "،"                           # "... حاليًا، بس موجود في ..."
        return text + sentence, [], question

    lines.append(f"في {place} لقيت:" if ar else f"At {place} I found:")
    for lookup in lookups:
        if not lookup.rows:
            lines.append(f"- «{lookup.term}»: مش لاقيه في الخدمات المسجلة." if ar
                         else f"- \"{lookup.term}\": not among the registered services.")
            continue
        room = MAX_SHOWN - len(shown)
        rows = [row for row in lookup.rows if all(row["service_id"] != s["service_id"] for s in shown)][:room]
        if len(lookups) > 1 and not rows:
            # p105 (live 16:0x: «تحليل وظائف الكلى»: with nothing under it): its matches are already numbered above
            same = next(s for s in shown if s["service_id"] == lookup.rows[0]["service_id"]) if any(
                s["service_id"] == lookup.rows[0]["service_id"] for s in shown) else None
            if same is not None:
                name = same.get("service_name_ar") if ar else same.get("service_name_en")
                lines.append(f"«{lookup.term}»: هو نفسه «{name}» اللي فوق." if ar else f"\"{lookup.term}\": the same \"{name}\" as above.")
                continue
        if len(lookups) > 1:
            lines.append(f"«{lookup.term}»:" if ar else f"\"{lookup.term}\":")
        lines += _numbered(rows, language, start=len(shown) + 1)
        shown += rows
        if lookup.incomplete:
            lines.append("وفيه نتايج تانية مش ظاهرة هنا." if ar else "There are more matches than shown here.")
    lines += filter(None, [not_confirmed(language, price)])
    if len(shown) > 1 and len(found) == 1 and len(lookups) == 1:
        lines.append("أنهي واحد فيهم تقصده؟" if ar else "Which one do you mean?")
    elif missing:
        lines.append("واللي مش موجود هنا ممكن نشوفه في مكان تاني." if ar
                     else f"To look for what is missing elsewhere, say {other}.")
    else:
        lines.append("وممكن نشوف خدمة تانية هناك أو نفس الخدمة في مكان تاني." if ar
                     else f"We can look at another service there; for the same service elsewhere, say {other}.")
    return "\n".join(lines), shown, None


def left_for_others(place: str, term: str, language: str) -> str:
    """Leaving the chosen place with a known test or service: the same search elsewhere, the chosen place left out."""
    return (f"تمام، هندوّر على «{term}» في أماكن تانية غير {place}." if language == "ar"
            else f"Okay, I'll look for \"{term}\" at places other than {place}.")


def chosen_is_current(context: Any) -> bool:
    """A provider is chosen in this session and the search is scoped to it (both say the same provider)."""
    entry = getattr(context, "selected_provider", None)
    provider_id = getattr(getattr(context, "criteria", None), "provider_id", None)
    return entry is not None and provider_id is not None and entry.provider_id == provider_id


def leaving_terms(context: Any) -> tuple[str, ...]:
    """What to search for elsewhere when the patient leaves the chosen place: the service asked about last, else the search's own."""
    asked = tuple(getattr(context, "service_terms", ()) or ())
    if asked:
        return asked[-1:]
    criteria = context.criteria
    tests = tuple(t for t in (criteria.lab_tests or ()) if str(t).strip())[:MAX_TERMS]
    if tests:
        return tests
    return (criteria.service_query,) if criteria.service_query else ()


def planned_service_terms(plan: Any, context: Any) -> tuple[str, ...] | None:
    """
    After the planner: a plan that only names a service or lab tests, while a provider is chosen, is a question about THAT provider's
    services (the fast path did not recognize the words). None for anything else (a new search, another place, a doctor, a day ...).
    """
    if context is None or not chosen_is_current(context) or getattr(plan, "action", None) != "search":
        return None
    if getattr(plan, "search_scope", None) == "new" or getattr(plan, "provider_reference", None):
        return None
    for name in ("specialty", "doctor_name", "location", "sector_type", "date_text", "time_text", "consultation_mode"):
        if getattr(plan, name, None):
            return None
    if getattr(plan, "clear_filters", None):
        return None
    booking = getattr(plan, "booking_type", None)
    entry = context.selected_provider
    if booking not in (None, "lab") or (booking == "lab" and entry.org_type != "diagnostic_lab"):
        return None
    if getattr(plan, "service_query", None):
        terms = (plan.service_query.strip(),)
    else:
        terms = tuple(str(t).strip() for t in (getattr(plan, "lab_tests", None) or ()) if str(t).strip())[:MAX_TERMS]
    terms = tuple(t[:100] for t in terms if len(t) >= 2)
    return terms or None


# ------------------------------------------------------------------------------------------------ the answer to "which one do you mean?"
@dataclass(frozen=True)
class ServicePick:
    entry: Any
    position: int
    size: int


def choose_displayed_service(text: str, context: Any) -> ServicePick | None:
    """
    After a numbered list of SEVERAL services of the chosen place ("أنهي واحد فيهم تقصده؟"), a message that is only a number or
    ordinal of that list ("التاني", "2", "رقم ٢", "the second one", "التحليل التاني") or a whole service name of it is that service,
    not a provider of the provider list. Anything else (another number, a single service shown, no list) returns None.
    """
    from medmind.engine.discovery.choice.identity import FILLERS, number_reference

    snapshot = getattr(context, "displayed_services", None)
    if not chosen_is_current(context) or snapshot is None or len(snapshot.entries) < 2:
        return None
    if snapshot.provider_id != context.criteria.provider_id:
        return None
    entries = list(snapshot.entries)
    wanted = normalize(text)
    core = [w for w in wanted.split() if w not in FILLERS and w not in _GENERIC_TERM]
    position, _ = number_reference(" ".join(core), len(entries))
    if position is not None:
        from medmind.engine.discovery.choice.identity import NUMBER_PREFIX, NUMBER_WORDS, ORDINALS, LAST_WORDS

        known = ORDINALS.keys() | NUMBER_WORDS.keys() | NUMBER_PREFIX | {"ال", "واحد", "one"} | {w for p in LAST_WORDS for w in p.split()}
        if not all(w.isdigit() or w in known for w in core):
            return None
        entry = next((e for e in entries if e.shown_number == position), None)
        return ServicePick(entry, position, len(entries)) if entry is not None else None
    said = " ".join(core)
    named = [e for e in entries if said and said in (normalize(e.service_name_ar), normalize(e.service_name_en))]
    if len(named) == 1:
        return ServicePick(named[0], named[0].shown_number, len(entries))
    return None


def service_pick_reply(entry: Any, place: str, language: str) -> str:
    """The service the patient meant, confirmed by its catalog name; nothing is booked, priced or timed."""
    label = service_label(entry.model_dump(mode="json") if hasattr(entry, "model_dump") else dict(entry), language)
    if language == "ar":
        return f"تمام، «{label}» في {place}. أنهي يوم يناسب حضرتك؟"
    return f"Okay: \"{label}\" at {place}. Which day suits you?"
