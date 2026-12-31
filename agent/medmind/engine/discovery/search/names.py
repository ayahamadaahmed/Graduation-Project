"""Folder 21, Gate 1: the doctor, the place or the specialty the patient NAMED, found in the verified public catalog.

Patients write "دكتور سامر", "Dr. Samer", "مستشفى النخيل", "alnakheel", "urology"; the catalog stores "د. سامر الوكيل", "Al-Nakheel Public
Hospital" and "Urology" (next to "Neurology"). The words are matched by the shared engine (medmind.entity_resolution) against rows the
public MCP tools returned. No name of a doctor or a place is written here, nothing is guessed: a match that is only approximate is a
question for the patient, never a choice. Everything here reads public catalog data; nothing is saved, reserved or booked.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from medmind.entity_resolution import Entity, resolve
from medmind.entity_resolution.lexicon import FILLER, TYPE_WORDS, canon_words, concept_terms
from medmind.entity_resolution.normalize import key, normalize
from medmind.entity_resolution.places import canonical_place
from medmind.entity_resolution.references import FILLERS, GENERIC_PLACE_WORDS

DOCTOR_PLACE_TYPES = ("clinic", "hospital", "medical_center")
PLACE_TYPES = ("hospital", "clinic", "medical_center", "diagnostic_lab")
MAX_CANDIDATES = 5

# ================================================================================================ a doctor's title is not part of the name
_TITLES = frozenset(key(word) for word in (
    "د", "دكتور", "دكتورة", "دكتوره", "دوك", "طبيب", "طبيبة", "بروفيسور", "بروف", "استشاري", "أخصائي",
    "dr", "doctor", "doc", "prof", "professor", "doktor", "doktora", "dktor", "dktora", "duktor", "duktora", "consultant",
))
_LEADING = frozenset(key(word) for word in ("أ", "ا", "أستاذ", "استاذ", "أستاذة", "a", "the", "el", "al", "مع", "عند", "with"))
_ATTACHED = ("لل", "بال", "وال", "ال", "ل", "ب", "و")
_SPLIT = re.compile(r"[\s./\\,،:\-_()]+")


def _is_title(word: str) -> bool:
    form = key(word)
    return form in _TITLES or any(form.startswith(p) and len(form) > len(p) + 2 and key(form[len(p):]) in _TITLES for p in _ATTACHED)


def without_title(name: str | None) -> str | None:
    """The doctor's name as the patient wrote it, without the title in front ("الدكتور سامر" -> "سامر", "د/ سامر" -> "سامر",
    "Prof. Dr. Samer" -> "Samer"); None when only a title was written."""
    words = [w for w in _SPLIT.split(str(name or "").strip()) if w]
    i, titled = 0, 0
    while i < len(words) and (_is_title(words[i]) or key(words[i]) in _LEADING):
        titled = i + 1 if _is_title(words[i]) else titled
        i += 1
    return " ".join(words[titled:]) or None


def has_title(text: str) -> bool:
    return any(_is_title(w) for w in _SPLIT.split(str(text or "")) if w)


# ================================================================================================ the place words of a message
# How Franco-Arabic writes the kinds of place (kinds, never names).
_FRANCO_KINDS = {"mostashfa": "hospital", "mostashfaa": "hospital", "mustashfa": "hospital", "moustashfa": "hospital",
                 "mostashfet": "hospital",
                 "3eyada": "clinic", "eyada": "clinic", "3iyada": "clinic", "3eyadet": "clinic", "eyadet": "clinic", "markaz": "center",
                 "markez": "center", "ma3mal": "lab", "m3mal": "lab", "ma3amel": "lab", "m3amel": "lab"}
_KIND_OF_TYPE = {"hospital": "hospital", "clinic": "clinic", "center": "medical_center", "lab": "diagnostic_lab"}
_GENERIC = frozenset(key(w) for w in GENERIC_PLACE_WORDS) | frozenset(key(w) for w in (
    "عامة", "العامة", "حكومية", "خاصة", "كبير", "كويس", "كويسة", "قريب", "قريبة", "تاني", "تانية", "غيره", "غيرها", "general", "government",
    "good", "near", "nearby", "another", "other", "any", "some", "my", "best", "same", "نفس", "ده", "دي", "اي", "كل", "احسن", "افضل",
    "specialized", "medical", "centers", "hospitals", "clinics", "labs",
))
# words after which a place's name is over
_STOP = frozenset(key(w) for w in (
    "في", "فى", "من", "على", "عند", "مع", "يوم", "بكرة", "بكره", "بكرا", "بعد", "قبل", "النهاردة", "النهارده", "الساعة", "او", "أو", "ولا",
    "عشان", "علشان", "لو", "اللي", "فيها", "فيه", "عندهم", "عندها", "دكتور", "دكتورة", "دكاترة", "كشف", "حجز", "احجز", "ميعاد", "مواعيد",
    "تخصص", "tomorrow", "today", "on", "at", "in", "for", "with", "and", "or", "please", "to", "from", "is", "are", "has", "have", "that",
    "bokra", "fel", "fi", "3and", "ma3", "book", "need", "want", "i", "a", "an", "the", "doctor", "dr", "appointment", "see", "visit", "go",
))


_PLURAL_KINDS = frozenset(key(w) for w in ("مستشفيات", "عيادات", "مراكز", "معامل", "مختبرات", "hospitals", "clinics", "centers", "labs",
                                          "laboratories"))


def _kind_word(word: str) -> str | None:
    return TYPE_WORDS.get(word) or _FRANCO_KINDS.get(word)


def _identity(words: Iterable[str]) -> list[str]:
    """The words that can name one place: not a kind of place, a sector or a filler word."""
    fillers = {key(w) for w in FILLERS}
    return [w for w in words if _kind_word(w) is None and w not in _GENERIC and w not in fillers and w not in FILLER and not w.isdigit()]


def _only_medical(words: Sequence[str]) -> bool:
    """Every word is part of a specialty or service ("عيادة جلدية", "معمل تحاليل دم"): a kind of care, not a place's name."""
    known = {w for kind in ("specialty", "service") for terms in concept_terms(kind).values() for term in terms for w in term}
    return bool(words) and all(w in known for w in words)


def names_a_place(text: str) -> bool:
    """The words can be the name of ONE place: a kind-of-place word with a name, or a name on its own that is not a kind of care."""
    named = [w for w in _identity(key(text).split()) if w not in _POINTING]
    return bool(named) and not _only_medical(named)


_POINTING = frozenset(key(w) for w in ("هناك", "هنا", "نفس", "ده", "دي", "دا", "there", "here", "same", "this", "that", "it"))


def names_a_person(text: str | None) -> bool:
    """The words left after a title can be somebody's name: not a specialty, "there" or "the same one"."""
    words = [w for w in _identity(key(text or "").split()) if w not in _POINTING]
    return bool(words) and not _only_medical(words)


def area_words(text: str) -> str:
    """The words of the area in "مستشفى الجيزة", without the kind of place."""
    return " ".join(w for w in str(text).split() if key(w) in _identity(key(text).split()))


def is_an_area(text: str) -> bool:
    """The name is a governorate or a district ("مستشفى الجيزة" = a hospital in Giza), when no place is called that."""
    return canonical_place(" ".join(_identity(key(text).split()))) is not None


def has_kind_word(text: str) -> bool:
    return any(_kind_word(w) for w in key(text).split())


def quoted_place(message: str) -> str | None:
    """The place a message names, in the patient's words, for a plan that quoted none: a kind of place directly followed by a name
    ("مستشفى النخيل بكرة" -> "مستشفى النخيل"), or in English a name directly before it ("Al-Nakheel hospital"). None when no name is there."""
    words = key(message).split()
    for i, word in enumerate(words):
        if _kind_word(word) is None or word in _PLURAL_KINDS:           # "hospitals ..." asks for a list, not for one place
            continue
        after: list[str] = []
        for following in words[i + 1:i + 5]:
            if following in _STOP or _kind_word(following) not in (None, _kind_word(word), "center"):
                break
            after.append(following)
        if not word.isascii() or word in _FRANCO_KINDS:
            found = " ".join([word, *after])
        else:
            before: list[str] = []
            for previous in reversed(words[max(0, i - 4):i]):
                if previous in _STOP or _kind_word(previous) not in (None, "center"):
                    break
                before.insert(0, previous)
            found = " ".join([*before, word])
        if names_a_place(found) and not is_an_area(found):
            return found
    return None


# ================================================================================================ places
@dataclass(frozen=True)
class PlaceMatch:
    """kind: "found" (one place), "which" (several places fit, or one only approximately: the patient is asked), "none"."""
    kind: str
    rows: tuple[dict[str, Any], ...] = ()


def _spellings(text: str) -> list[str]:
    """The words, and the same words with the harmless differences of a Latin or a hurried keyboard removed: the article "el" / "al"
    (also joined: "alnakheel"), Franco kinds of place, the final hamza ("الهناء" / "الهنا") and the spellings of one given name."""
    words = [w.replace("ء", "") or w for w in key(text).split()]
    words = [{"hospital": "hospital", "clinic": "clinic", "center": "center", "lab": "lab"}.get(_FRANCO_KINDS.get(w, ""), w) for w in words]
    plain = [w for w in words if w not in ("el", "al")]
    joined = [w[2:] if w.isascii() and w[:2] in ("al", "el") and len(w) > 5 else w for w in plain]
    forms = [key(text)] + [" ".join(canon_words(form)) for form in (plain, joined)]
    return [f for f in dict.fromkeys(forms) if f]


def _entities(rows: Sequence[Mapping[str, Any]]) -> list[Entity]:
    found = []
    for row in rows:
        names: list[str] = []
        for name in (row.get("name"), row.get("name_ar")):
            if isinstance(name, str) and name.strip():
                names += [name, *_spellings(name)]
        found.append(Entity("provider", str(row["id"]), tuple(dict.fromkeys(names)), data=row))
    return found


def match_place(text: str, rows: Sequence[Mapping[str, Any]]) -> PlaceMatch:
    """The place of ``rows`` (public provider rows) the words name."""
    if not names_a_place(text):
        return PlaceMatch("none")
    entities = _entities(rows)
    unsure: PlaceMatch | None = None
    for form in _spellings(text):
        resolution = resolve(form, entities, kind="provider")
        one = resolution.selectable
        if one is not None:
            return PlaceMatch("found", (one.data,))
        if resolution.matches and unsure is None:
            sure = [m for m in resolution.top() if not m.approximate]
            unsure = PlaceMatch("which", tuple(m.entity.data for m in (sure or resolution.top())[:MAX_CANDIDATES]))
    return unsure or _sounds_like(text, entities)


# The consonants of a name, alike for Arabic, English and Franco letters ("الأفق" / "Al-Ofoq" / "el ofo2"): only to ASK "do you mean ...?"
_DIGRAPHS = {"sh": "ش", "ch": "ش", "kh": "خ", "gh": "غ", "ph": "ف", "th": "ت", "dh": "د", "ck": "ك"}
_CONSONANTS = {**{c: "" for c in "aeiouywاويىءآأإؤئةع32'"}, "b": "ب", "p": "ب", "t": "ت", "ط": "ت", "ث": "س", "s": "س", "ص": "س", "9": "س", "c": "ك",
               "k": "ك", "q": "ك", "ق": "ك", "j": "ج", "g": "ج", "غ": "ج", "8": "ج", "7": "ه", "ح": "ه", "h": "ه", "5": "خ", "d": "د", "ض": "د",
               "z": "ز", "ذ": "ز", "ظ": "ز", "f": "ف", "v": "ف", "l": "ل", "m": "م", "n": "ن", "r": "ر", "x": "كس"}


def _sound(word: str) -> str:
    word = re.sub(r"2$", "ق", word)                                   # Franco writes ق as 2 ("ofo2"); inside a word 2 is a hamza
    for letters, one in _DIGRAPHS.items():
        word = word.replace(letters, one)
    kept = "".join(_CONSONANTS.get(c, c) for c in word)
    kept = kept[:-1] if len(kept) > 2 and re.search("[ha]?h$|ه$", word) else kept                      # a final ه / h is a vowel here
    return re.sub(r"(.)\1+", r"\1", kept)


def _sounds(word: str) -> frozenset[str]:
    """The word's consonants, with and without a leading article; one consonant alone says nothing."""
    return frozenset(s for s in (_sound(word), _sound(re.sub("^(?:ال|al|el)(?=..)", "", word))) if len(s) > 1)


def _sounds_like(text: str, entities: Sequence[Entity]) -> PlaceMatch:
    """Places whose name has the same consonants as the words, in any of the three alphabets: a question, never a choice."""
    kinds = {_KIND_OF_TYPE[k] for w in key(text).split() if (k := _kind_word(w))}
    said = [_sounds(w) for w in _identity(_spellings(text)[-1].split())]
    if not said or not all(said):
        return PlaceMatch("none")

    def fits(name: str) -> bool:
        own = [_sounds(w) for w in _identity(name.split())]
        return all(any(word & other for other in own) for word in said)

    found = [e.data for e in entities if (not kinds or e.data.get("org_type") in kinds) and any(fits(key(name)) for name in e.names)]
    return PlaceMatch("which", tuple(found[:MAX_CANDIDATES])) if found else PlaceMatch("none")


async def find_place(service: Any, text: str) -> PlaceMatch:
    """The same against every verified public provider (list_global_providers, one read per kind of place)."""
    if not names_a_place(text):
        return PlaceMatch("none")
    connect = getattr(service, "connect", None)
    backend = await connect() if callable(connect) else service
    listed = await asyncio.gather(*(backend.public_providers(org_type=org_type) for org_type in PLACE_TYPES))
    rows = [dict(row, org_type=row.get("org_type") or org_type) for org_type, found in zip(PLACE_TYPES, listed) for row in found]
    return match_place(text, rows)


# ================================================================================================ specialties
def rows_of_specialty(term: str | None, rows: Sequence[Any]) -> list[Any]:
    """
    The doctor rows whose specialty the patient's word really names. The backend's text filter also returns a specialty whose name
    only CONTAINS the letters ("urology" is inside "Neurology"); such rows are left out, also when no other specialty came back.
    A specialty that neither fits nor merely contains the letters (matched by the backend in a way this code does not know) stays.
    """
    if not term or not rows:
        return list(rows)
    names: dict[tuple[str, str], Entity] = {}
    for row in rows:
        if isinstance(row, Mapping):
            pair = (str(row.get("specialty_name_ar") or ""), str(row.get("specialty_name_en") or ""))
            names.setdefault(pair, Entity("specialty", "|".join(pair), tuple(n for n in pair if n)))
    kept = {m.entity.id for m in resolve(term, names.values(), kind="specialty").matches if not m.approximate}
    if not kept:                                       # the beginning of a word: "uro" is Urology, not Neurology
        kept = {e.id for e in names.values() if any(_begins_a_word(term, name) for name in e.names)}
    if not kept:
        kept = {e.id for e in names.values() if not any(key(term) and key(term) in key(name) for name in e.names)}
    return [row for row in rows if not isinstance(row, Mapping)          # a record that is no record is the caller's to refuse
            or f"{row.get('specialty_name_ar') or ''}|{row.get('specialty_name_en') or ''}" in kept]


def _begins_a_word(term: str, name: str) -> bool:
    """Every word said begins a word of the name ("والأعصاب" begins with "أعصاب")."""
    said = key(term).split()
    own = [form for word in key(name).split() for form in (word, *(key(word[len(p):]) for p in ("وال", "و") if word.startswith(p)))]
    return bool(said) and all(any(word.startswith(s) for word in own) for s in said)


def specialty_fits(term: str | None, names: Iterable[str | None]) -> bool:
    """The word names THIS specialty ("جلدية" / "الأمراض الجلدية"): it repeats what is already known, it does not start something else."""
    own = tuple(str(n) for n in names if n)
    if not term or not own:
        return False
    best = resolve(term, [Entity("specialty", "own", own)], kind="specialty").best
    return best is not None and not best.approximate


# ================================================================================================ doctors
def doctors_named(name: str | None, doctors: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The doctors (records with doctor_id, doctor_name_ar, doctor_name_en) the name fits, each once; approximate matches never count."""
    name = without_title(name)
    if not name:
        return []
    rows = {str(d["doctor_id"]): d for d in doctors if d.get("doctor_id")}
    entities = [Entity("doctor", did, tuple(str(n) for n in (d.get("doctor_name_ar"), d.get("doctor_name_en")) if n), data=d)
                for did, d in rows.items()]
    matches = [m for m in resolve(name, entities, kind="doctor").matches if not m.approximate]
    whole = [m for m in matches if m.score >= 0.95]                     # the whole name said beats another name that contains it
    return [m.entity.data for m in (whole or matches)]


async def find_doctors(call: Any, name: str | None, **scope: Any) -> list[dict[str, Any]]:
    """
    The rows of the doctors a name fits, from search_global_doctors (``call``: the tool executor), inside ``scope``. The name is searched
    as written; when the text filter finds nothing ("الوكيل سامر") each of its words is searched and the
    shared matcher decides which of those doctors the whole name fits. At most four reads.
    """
    name = without_title(name)
    if not name:
        return []

    async def read(words: str) -> list[dict[str, Any]]:
        raw = await call("search_global_doctors", doctor_name=words, limit=50, **scope)
        raw = [raw] if isinstance(raw, dict) else raw
        return [r for r in raw if isinstance(r, dict) and r.get("doctor_id")] if isinstance(raw, list) else []

    rows = await read(name)
    words = [w for w in name.split() if len(normalize(w)) > 2]
    if not rows and words:
        found = await asyncio.gather(*(read(w) for w in dict.fromkeys(words[:3]))) if len(words) > 1 else []
        rows = [row for part in found for row in part]
        fits = {str(d["doctor_id"]) for d in doctors_named(name, rows)}
        rows = [r for r in rows if str(r["doctor_id"]) in fits]
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for row in rows:
        ident = (str(row.get("doctor_id")), str(row.get("branch_id")), str(row.get("service_id")))
        if ident not in seen:
            seen.add(ident)
            unique.append(row)
    return unique
