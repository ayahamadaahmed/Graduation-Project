"""Finds the referrals a doctor STATED in an approved note and turns each into a referral draft, in code. No model is used.

A referral is a decision about a patient, so everything in a draft is decided here from the approved note's own words, where it can be
tested, and not by a model that could guess:

* **Which items:** only the plan items ``treatment_plan``, ``follow_up`` and ``investigations`` (statements the doctor made; a referral the
  extraction filed under investigations is still the doctor's referral, and the validator warns that it is filed there) are read, and only an item that says
  a referral is happening: a referral word (``refer``, ``referral``, ``تحويل``, ``احالة``, ``هحولك`` ...). A referral that is denied ("no need
  for a referral", "لا داعي للتحويل"), refused by the patient, already in the past ("was referred last year") or conditional ("if no improvement", "consider referral") produces
  no draft. Missing a
  referral is safe (the doctor can write one); inventing one is not.
* **Where to:** the specialty is the one named in the SAME item (cardiology, عظام, قلب, ...), from a fixed list. If the words name two
  different specialties, or none, the draft names none and says which were named; the doctor chooses. A specialty that is negated ("not to
  endocrinology") does not count. Nothing is inferred from a diagnosis: "diabetes" does not become "endocrinology".
* **Why:** the reason is the item's own text, word for word. Nothing is added, rephrased or summarised.
* **How urgent:** from urgency words in the item ("urgent", "عاجل"), never from the model.
* **Context:** the approved note's diagnoses, clinical impressions, current medications and allergies, copied word for word with their item
  ids. A referral never carries a statement the doctor did not approve.

A draft is a DRAFT: nothing here (or anywhere after it) sends it, books anything or contacts anyone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from medscribe.core.evidence import normalize_text
from medscribe.core.follow_up_proposer import _SOON, _URGENT, _has_cue, stated_days
from medscribe.domain.referral import (
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_ITEMS,
    MAX_EVIDENCE_QUOTES,
    MAX_REASON_CHARS,
    MAX_SPECIALTY_HINTS,
    ReferralContextItem,
    ReferralSpecialty,
    ReferralUrgency,
)
from medscribe.domain.soap import SOAPNote

_WORD = re.compile(r"\w+", re.UNICODE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

FIELD_TREATMENT_PLAN = "treatment_plan"
FIELD_FOLLOW_UP = "follow_up"
FIELD_INVESTIGATIONS = "investigations"
MAX_DRAFTS = 20
SOON_REFERRAL_DAYS = 14   # "within two weeks" or sooner is 'soon'; a longer time frame is routine


def _tokens(text: str) -> list[str]:
    return _WORD.findall(normalize_text(text))


def _phrase(text: str) -> tuple[str, ...]:
    return tuple(_tokens(text))


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", text).split())


def _clamp(text: str, limit: int) -> str:
    text = _clean(text)

    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# --- the referral words ----------------------------------------------------------------------------------------------------

_REFERRAL_WORDS = frozenset(
    _phrase(w)[0]
    for w in (
        "refer", "refers", "referral", "referrals", "referring", "referred",
        # Arabic and Egyptian Arabic: referral / transfer to a specialist
        "تحويل", "التحويل", "للتحويل", "بالتحويل", "وتحويل", "تحويلك", "تحويله", "تحويلها", "تحويلة", "تحويلا",
        "احالة", "الاحالة", "للاحالة", "احالتك", "احالته", "احالتها", "واحالة",
        "احيل", "احيلك", "احيله", "نحيل", "نحيلك", "نحيله",
        "احولك", "احوله", "احولها", "هحولك", "هحوله", "هحولها", "حاحولك", "حاحوله", "حاحولها", "ساحولك", "ساحوله", "نحولك", "نحوله",
        "حولتك", "حولته", "حولتها", "حوّلتك",
    )
)

# A referral word with one of these just before it is about the past, not a decision of this visit.
_HISTORY = frozenset({"previous", "previously", "prior", "earlier", "last", "past", "existing", "recent", "recently", "already", "was", "were", "been", "سابق", "سابقة", "السابقة", "السابق", "سابقا"})
# ... and one of these anywhere after it ("referred to neurology last year", "referred two months ago", "تم تحويله سابقا").
_HISTORY_AFTER = frozenset({"ago", "previously", "earlier", "last", "سابقا", "الماضي", "الماضية"})
# A referral that depends on something ("if no improvement", "consider referral", "ممكن نحول") is not a decision taken at this visit.
_CONDITIONAL = frozenset(
    {"if", "unless", "whether", "consider", "considering", "might", "may", "maybe", "could", "perhaps", "إذا", "اذا", "لو", "ممكن", "يمكن", "قد", "احتمال"}
)
_CLAUSE_BREAK = re.compile(r"[;.,\u060c\u061b:!?\u061f\n]+|\s[-\u2013\u2014]\s")
_NEGATORS = frozenset({"no", "not", "never", "without", "dont", "doesnt", "isnt", "arent", "cannot", "cant", "لا", "مش", "مفيش", "ما", "بدون", "غير", "ليس", "ليست"})
# The patient refused: nothing in the item is a referral, wherever the word stands ("patient declined, referral to cardiology" is not one).
_REFUSALS = tuple(_phrase(p) for p in ("declined", "declines", "refused", "refuses", "rejected", "رفض", "رفضت", "رفضوا", "رفض المريض", "رفضت المريضة"))
# The doctor says it is not needed: only the clause that says so is cancelled ("no need for ENT, refer to cardiology").
_DENIALS = tuple(
    _phrase(p)
    for p in (
        "no need", "not needed", "not required", "not necessary", "unnecessary",
        "لا داعي", "مفيش داعي", "مفيش لزوم", "ما فيش داعي", "مش محتاج", "مش محتاجة", "مش محتاجه", "مش لازم", "غير مطلوب", "غير لازم",
        "لا يحتاج", "لا تحتاج",
    )
)
_NEGATION_WINDOW = 3


def _contains(tokens: list[str], phrase: tuple[str, ...]) -> bool:
    n = len(phrase)

    return n > 0 and any(tuple(tokens[i:i + n]) == phrase for i in range(len(tokens) - n + 1))


# "I / we will refer you" in Egyptian Arabic: a future or first-person prefix is required, so "حولك" ("around you") never counts.
_REFER_YOU = re.compile(r"^(?:[هح][ينتا]?|ها|سا|س[يتنا]|[نا])حول(?:ك|ه|ها)$")


def _is_referral_word(token: str) -> bool:
    return token in _REFERRAL_WORDS or bool(_REFER_YOU.match(token))


def _clause_states_referral(clause: str) -> bool:
    tokens = _tokens(clause)

    if any(_contains(tokens, phrase) for phrase in _DENIALS) or set(tokens) & _CONDITIONAL or _contains(tokens, _phrase("في حالة")):
        return False

    for i, token in enumerate(tokens):
        if not _is_referral_word(token):
            continue

        before = set(tokens[max(0, i - _NEGATION_WINDOW):i])

        if before & _NEGATORS or before & _HISTORY or set(tokens[i + 1:]) & _HISTORY_AFTER:
            continue

        return True

    return False


def states_referral(text: str) -> bool:
    """Does the item say a referral is being made? Denied, refused, past and conditional referrals do not count. Each clause is read on its
    own, so "not to endocrinology, refer to cardiology" is a referral to cardiology."""

    tokens = _tokens(text)

    if any(_contains(tokens, phrase) for phrase in _REFUSALS):
        return False

    return any(_clause_states_referral(clause) for clause in _CLAUSE_BREAK.split(text))


# --- the specialties -------------------------------------------------------------------------------------------------------


def _arabic_forms(word: str) -> set[str]:
    """A bare Arabic word and the forms it takes with the article and a one-letter preposition or conjunction."""

    word = _phrase(word)[0]
    bare = word[2:] if word.startswith("ال") and len(word) > 3 else word
    forms = {word, bare, "ال" + bare}

    for prefix in ("ل", "ب", "و", "ف"):
        forms |= {prefix + bare, prefix + "ال" + bare}

    forms |= {"لل" + bare, "ول" + bare, "ولل" + bare, "بال" + bare, "وال" + bare, "فال" + bare}

    return forms


_S = ReferralSpecialty

# English: whole words or short phrases. Arabic: one word each (the forms with the article and prefixes are added), or a phrase.
_ENGLISH = {
    _S.INTERNAL_MEDICINE: ("internal medicine", "internist", "internal medicine physician"),
    _S.CARDIOLOGY: ("cardiology", "cardiologist", "heart specialist", "heart doctor", "cardiac clinic"),
    _S.PULMONOLOGY: ("pulmonology", "pulmonologist", "chest physician", "chest specialist", "chest clinic"),
    _S.GASTROENTEROLOGY: ("gastroenterology", "gastroenterologist", "gastro", "gi", "gi specialist", "gi clinic"),
    _S.ENDOCRINOLOGY: ("endocrinology", "endocrinologist", "diabetologist"),
    _S.NEPHROLOGY: ("nephrology", "nephrologist", "kidney specialist", "kidney doctor"),
    _S.NEUROLOGY: ("neurology", "neurologist"),
    _S.PSYCHIATRY: ("psychiatry", "psychiatrist"),
    _S.DERMATOLOGY: ("dermatology", "dermatologist", "skin specialist", "skin doctor", "skin clinic"),
    _S.OPHTHALMOLOGY: ("ophthalmology", "ophthalmologist", "eye doctor", "eye specialist", "eye clinic"),
    _S.ENT: ("ent", "ear nose and throat", "otolaryngology", "otolaryngologist"),
    _S.ORTHOPEDICS: ("orthopedics", "orthopaedics", "orthopedic", "orthopaedic", "orthopedist", "orthopaedist", "bone specialist", "bone doctor"),
    _S.UROLOGY: ("urology", "urologist"),
    _S.OBSTETRICS_GYNECOLOGY: ("gynecology", "gynaecology", "gynecologist", "gynaecologist", "obstetrics", "obstetrician", "obgyn", "ob gyn"),
    _S.PEDIATRICS: ("pediatrics", "paediatrics", "pediatrician", "paediatrician", "pediatric", "paediatric"),
    _S.GENERAL_SURGERY: ("general surgery", "general surgeon", "surgeon", "surgical clinic"),
    _S.ONCOLOGY: ("oncology", "oncologist"),
    _S.RHEUMATOLOGY: ("rheumatology", "rheumatologist"),
    _S.HEMATOLOGY: ("hematology", "haematology", "hematologist", "haematologist"),
    _S.INFECTIOUS_DISEASE: ("infectious disease", "infectious diseases"),
    _S.DENTISTRY: ("dentist", "dentistry", "dental clinic"),
    _S.PHYSIOTHERAPY: ("physiotherapy", "physiotherapist", "physical therapy", "physical therapist"),
    _S.NUTRITION: ("dietitian", "dietician", "nutritionist"),
}

_ARABIC_WORDS = {
    _S.INTERNAL_MEDICINE: ("باطنة", "باطنه", "باطنية", "باطني"),
    _S.CARDIOLOGY: ("قلب", "قلبية", "قلبيه"),
    _S.PULMONOLOGY: ("صدر", "صدرية", "صدريه"),
    _S.GASTROENTEROLOGY: ("هضمي",),
    _S.ENDOCRINOLOGY: ("غدد",),
    _S.NEPHROLOGY: ("كلى", "كلي", "كلية"),
    _S.NEUROLOGY: ("اعصاب", "أعصاب"),
    _S.PSYCHIATRY: (),
    _S.DERMATOLOGY: ("جلدية", "جلديه", "جلدي", "جلدىة"),
    _S.OPHTHALMOLOGY: ("عيون", "رمد", "رمدية", "رمديه"),
    _S.UROLOGY: ("مسالك",),
    _S.OBSTETRICS_GYNECOLOGY: ("نسا", "نساء", "نسائية", "نسائيه", "توليد"),
    _S.PEDIATRICS: ("اطفال", "أطفال"),
    _S.GENERAL_SURGERY: ("جراحة", "جراحه", "جراح"),
    _S.ORTHOPEDICS: ("عظام",),
    _S.ONCOLOGY: ("اورام", "أورام"),
    _S.RHEUMATOLOGY: ("روماتيزم", "روماتيزمية", "روماتيزميه"),
    _S.HEMATOLOGY: ("هيماتولوجي",),
    _S.DENTISTRY: ("اسنان", "أسنان"),
    _S.NUTRITION: ("تغذية", "تغذيه"),
}

_ARABIC_PHRASES = {
    _S.PSYCHIATRY: ("طب نفسي", "الطب النفسي", "طبيب نفسي", "دكتور نفسي", "امراض نفسية", "أمراض نفسية"),
    _S.ENT: ("انف واذن", "أنف وأذن", "انف واذن وحنجرة", "أنف وأذن وحنجرة", "اذن وحنجرة", "أذن وحنجرة", "الأنف والأذن", "الأنف والأذن والحنجرة"),
    _S.UROLOGY: ("مسالك بولية", "مسالك بوليه", "المسالك البولية"),
    _S.ENDOCRINOLOGY: ("غدد صماء", "الغدد الصماء", "دكتور سكر", "طبيب سكر"),
    _S.GASTROENTEROLOGY: ("جهاز هضمي", "الجهاز الهضمي"),
    _S.NEUROLOGY: ("مخ واعصاب", "مخ وأعصاب", "المخ والاعصاب", "المخ والأعصاب"),
    _S.INFECTIOUS_DISEASE: ("امراض معدية", "أمراض معدية"),
    _S.PHYSIOTHERAPY: ("علاج طبيعي", "العلاج الطبيعي"),
    _S.OBSTETRICS_GYNECOLOGY: ("نساء وتوليد", "نسا وتوليد", "النساء والتوليد"),
    _S.NEPHROLOGY: ("امراض الكلى", "أمراض الكلى"),
    _S.PULMONOLOGY: ("امراض الصدر", "أمراض الصدر"),
    _S.CARDIOLOGY: ("امراض القلب", "أمراض القلب"),
    _S.GENERAL_SURGERY: ("جراحة عامة", "جراحه عامه"),
}


def _build_lexicon() -> list[tuple[tuple[str, ...], ReferralSpecialty]]:
    entries: list[tuple[tuple[str, ...], ReferralSpecialty]] = []

    for specialty, phrases in _ENGLISH.items():
        entries += [(_phrase(p), specialty) for p in phrases]

    for specialty, words in _ARABIC_WORDS.items():
        for word in words:
            entries += [((form,), specialty) for form in sorted(_arabic_forms(word))]

    for specialty, phrases in _ARABIC_PHRASES.items():
        for p in phrases:
            words = _phrase(p)
            entries.append((words, specialty))

            if words[0] in ("دكتور", "دكتورة", "طبيب", "طبيبة") and len(words) > 1:  # "لدكتور سكر", "للطبيب النفسي"
                second = {words[1], "ال" + words[1]} if not words[1].startswith("ال") else {words[1], words[1][2:]}
                entries += [((form, w, *words[2:]), specialty) for form in _arabic_forms(words[0]) for w in second]

    # longest phrases first, so "general surgery" is read before "surgery"-like shorter forms
    return sorted({e for e in entries if e[0]}, key=lambda e: (-len(e[0]), e[0], e[1].value))


LEXICON = _build_lexicon()


def specialties_named(text: str) -> list[ReferralSpecialty]:
    """The distinct specialties the item names, in the order they first appear. A negated one ("not to endocrinology") does not count."""

    tokens = _tokens(text)
    found: dict[ReferralSpecialty, int] = {}
    taken = [False] * len(tokens)

    for phrase, specialty in LEXICON:
        n = len(phrase)

        for i in range(len(tokens) - n + 1):
            if tuple(tokens[i:i + n]) != phrase or any(taken[i:i + n]):
                continue

            taken[i:i + n] = [True] * n

            if set(tokens[max(0, i - 2):i]) & _NEGATORS:
                continue

            found[specialty] = min(i, found.get(specialty, i))

    return sorted(found, key=lambda s: found[s])


_URGENT_MORE = ("عاجلة", "عاجله", "طارئ", "طارئة", "طارىء", "emergency")


def urgency_of(text: str) -> ReferralUrgency:
    tokens = _tokens(text)

    if _has_cue(tokens, _URGENT + _URGENT_MORE):
        return ReferralUrgency.URGENT

    days = stated_days(text)                     # "within 3 days after discharge" is soon, wherever it is counted from

    if _has_cue(tokens, _SOON) or (days is not None and days <= SOON_REFERRAL_DAYS):
        return ReferralUrgency.SOON

    return ReferralUrgency.ROUTINE


# --- drafting --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReferralDraftSpec:
    """What one stated referral turns into. ``reason``, ``quotes`` and the context are PHI."""

    source_item_id: str
    source_field: str
    specialty: ReferralSpecialty | None
    specialty_hints: tuple[ReferralSpecialty, ...]
    urgency: ReferralUrgency
    reason: str = field(repr=False)
    quotes: tuple[str, ...] = field(default=(), repr=False)
    uncertain: bool = False


def context_of(soap: SOAPNote) -> list[ReferralContextItem]:
    """The note's diagnoses, impressions, current medications and allergies, word for word, at most MAX_CONTEXT_ITEMS."""

    groups = (
        ("diagnoses", soap.assessment.diagnoses),
        ("clinical_impressions", soap.assessment.clinical_impressions),
        ("current_medications", soap.subjective.current_medications),
        ("allergies", soap.subjective.allergies),
    )
    out: list[ReferralContextItem] = []

    for name, items in groups:
        for item in items:
            if len(out) >= MAX_CONTEXT_ITEMS:
                return out

            text = _clamp(item.text, MAX_CONTEXT_CHARS)

            if text:
                out.append(ReferralContextItem(item_id=item.item_id, field=name, text=text, uncertain=item.uncertain))

    return out


def draft_referrals(soap: SOAPNote) -> list[ReferralDraftSpec]:
    """One spec for each plan item of the note that states a referral, in the order of the note. One referral, one draft:

    * a referral filed under ``investigations`` is read only when it names a specialty ("refer for a chest X-ray", "referral lab" are tests),
      and when the plan or the follow-up already has a draft for that specialty, its evidence joins that draft instead of a second one;
    * an item about the referral LETTER ("هعملك referral note فيها ...", "I'll write the referral letter") that names no specialty and no
      destination, in a note whose drafts all name the SAME one specialty, is that referral's paperwork: its evidence joins the first such
      draft (its urgency and reason are unchanged). Anything else is never merged ("Refer to a specialist" beside "Refer to cardiology" may be
      a second referral: the doctor sees both)."""

    kept: list[ReferralDraftSpec] = []

    for spec in _each_referral(soap):                            # an investigations referral restating a plan referral
        same = next((k for k in kept if spec.source_field == FIELD_INVESTIGATIONS and spec.specialty is not None
                     and k.source_field != FIELD_INVESTIGATIONS and k.specialty == spec.specialty), None)

        if same is None:
            kept.append(spec)
        else:
            kept[kept.index(same)] = _with_quotes(same, spec.quotes)

    named = [spec for spec in kept if spec.specialty is not None]

    if not named or len({spec.specialty for spec in named}) != 1:
        return kept

    letters = [spec for spec in kept if spec.specialty is None and not spec.specialty_hints and _about_the_letter(spec.reason)]

    if not letters:
        return kept

    target = named[0]
    merged = _with_quotes(target, tuple(q for spec in letters for q in spec.quotes), uncertain=any(s.uncertain for s in letters))

    return [merged if spec is target else spec for spec in kept if spec not in letters]


def _with_quotes(spec: ReferralDraftSpec, quotes: tuple[str, ...], *, uncertain: bool = False) -> ReferralDraftSpec:
    extra = tuple(q for q in quotes if q not in spec.quotes)

    return ReferralDraftSpec(source_item_id=spec.source_item_id, source_field=spec.source_field, specialty=spec.specialty,
                             specialty_hints=spec.specialty_hints, urgency=spec.urgency, reason=spec.reason,
                             quotes=(spec.quotes + extra)[:MAX_EVIDENCE_QUOTES], uncertain=spec.uncertain or uncertain)


_LETTER = (("referral", "note"), ("referral", "letter"), ("referral", "form"), ("ورقة", "تحويل"), ("ورقه", "تحويل"), ("جواب", "تحويل"),
           ("خطاب", "تحويل"), ("ورقة", "التحويل"), ("جواب", "التحويل"), ("خطاب", "التحويل"), ("خطاب", "احالة"), ("ورقة", "احالة"))


_DESTINATION = frozenset(normalize_text(w) for w in (
    "to", "dr", "doctor", "hospital", "clinic", "center", "centre", "لدكتور", "للدكتور", "لطبيب", "للطبيب", "دكتور", "مستشفى", "مستشفي",
    "عيادة", "عياده", "مركز", "لمستشفى", "للمستشفى",
))


def _about_the_letter(text: str) -> bool:
    """An item about the referral letter itself, naming no destination ("Referral letter to vascular surgery" or "... to Dr. Hassan" may be a
    second referral: never merged)."""

    tokens = _tokens(text)
    pairs = {(a, b) for a, b in zip(tokens, tokens[1:])}

    return any(tuple(normalize_text(w) for w in pair) in pairs for pair in _LETTER) and not (set(tokens) & _DESTINATION)


def _each_referral(soap: SOAPNote) -> list[ReferralDraftSpec]:
    specs: list[ReferralDraftSpec] = []

    for source_field, items in ((FIELD_TREATMENT_PLAN, soap.plan.treatment_plan), (FIELD_FOLLOW_UP, soap.plan.follow_up),
                                (FIELD_INVESTIGATIONS, soap.plan.investigations)):
        for item in items:
            if len(specs) >= MAX_DRAFTS:
                return specs

            if not states_referral(item.text):
                continue

            named = specialties_named(item.text)

            if source_field == FIELD_INVESTIGATIONS and not named:
                continue                                         # "refer for a chest X-ray", "referral lab": a test, not a referral
            specs.append(
                ReferralDraftSpec(
                    source_item_id=item.item_id,
                    source_field=source_field,
                    specialty=named[0] if len(named) == 1 else None,
                    specialty_hints=tuple(named[:MAX_SPECIALTY_HINTS]) if len(named) > 1 else (),
                    urgency=urgency_of(item.text),
                    reason=_clamp(item.text, MAX_REASON_CHARS),
                    quotes=tuple(e.quote for e in item.evidence)[:MAX_EVIDENCE_QUOTES],
                    uncertain=item.uncertain,
                )
            )

    return specs
