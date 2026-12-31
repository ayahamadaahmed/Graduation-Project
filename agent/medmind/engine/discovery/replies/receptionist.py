"""
Global AI Search, Stage 3D final: the receptionist's follow-up offers.

Install as  agent\\medmind\\global_receptionist.py  (new file).

When nothing fits at the place the patient chose, the server says so and OFFERS the next read-only step in its own words ("ممكن
أشوفلك المواعيد هناك؟"), naming only places the catalog verified. The offer is remembered (PendingOffer) for exactly the next turn:

  * a natural yes ("آه", "أيوه", "ماشي", "تمام", "شوفلي", "جرب", "ياريت", "Yes", "Go ahead", "Show me alternatives") runs it;
  * a no ("لا", "خلاص", "مش عايز", "خليك في نفس المستشفى", "No, keep the same hospital") keeps the place;
  * anything else ("لا، يوم تاني أحسن", "لا شوف في المعادي", a choice, a new search) is read as usual, and the offer is dropped.

"تمام" or "آه" WITHOUT an offer in the last reply are never read as consent; an accepted offer is a search, never a booking.
Pure functions; no I/O. Every name comes from the backend rows given to them.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from medmind.engine.discovery.choice.identity import normalize

# ------------------------------------------------------------------------------------------------ yes / no to an offer (normalized words)
_YES_CORE = frozenset({
    "اه", "ايوه", "ايوا", "ايو", "ايوة", "ماشي", "تمام", "موافق", "موافقه", "ياريت", "يارب", "اكيد", "طبعا", "نعم", "اوك", "اوكي", "يلا",
    "شوف", "شوفلي", "شوفيلي", "شوفيلنا", "شوفلنا", "دور", "دورلي", "دوري", "دورلنا", "جرب", "جربي", "ابحث", "اعرض", "اعرضهم", "اعرضلي",
    "وريني", "ok", "okay", "yes", "yeah", "yep", "sure", "please", "go", "check", "show", "alternatives", "alternative", "yalla", "aywa",
    "ah", "mashy", "tamam",
})
_YES_ALSO = frozenset({
    "طيب", "طب", "يا", "ريت", "لو", "سمحت", "من", "فضلك", "بس", "كده", "اي", "مكان", "اماكن", "تاني", "تانيه", "تانيين", "هناك",
    "المواعيد", "مواعيد", "مستشفي", "المستشفي", "مستشفيات", "معمل", "معامل", "المعمل", "عياده", "مركز", "مكان", "حاجه", "غيره",
    "عليه", "عليها", "عليهم", "لي", "ليا", "و", "بقي", "ماشي", "me", "ahead", "them", "it", "that", "do", "the", "other", "places",
    "place", "another", "hospital", "hospitals", "lab", "labs", "for", "a", "an", "please", "thanks", "thank", "you", "good", "sounds",
    "great", "fine", "appointments", "there", "options", "find", "look", "search", "try",
})
_NO_FIRST = frozenset({"لا", "لاء", "خلاص", "مش", "no", "nope", "nah", "la2", "laa"})
_STAY = frozenset({"خليك", "خلينا", "خليها", "خليه"})              # "خليك في نفس المستشفى": keep the place
_NO_ALSO = frozenset({
    "لا", "خلاص", "مش", "عايز", "عاوز", "عايزه", "عاوزه", "محتاج", "شكرا", "مرسي", "متشكر", "خليك", "خلينا", "خليها", "خليه", "في", "فى",
    "نفس", "المستشفي", "المكان", "المعمل", "العياده", "المركز", "هنا", "كده", "ده", "دي", "تمام", "بقي", "و", "يا", "حاجه", "مش",
    "no", "thanks", "thank", "you", "keep", "the", "same", "hospital", "place", "lab", "clinic", "center", "stay", "here", "it's", "its",
    "fine", "not", "now", "i'm", "im", "good", "ok", "okay", "with", "this", "one", "need", "dont", "don't", "want",
})


def offer_answer(message: str) -> Literal["accept", "reject"] | None:
    """The patient's answer to the offer of the last reply, or None when the message says something else (read as usual)."""
    words = normalize(message).split()
    if not words or len(words) > 10:
        return None
    if words[0] in _NO_FIRST or (words[0] in _STAY and "نفس" in words or words[:2] in (["keep", "the"], ["stay", "with"])):
        return "reject" if all(w in _NO_ALSO or w in _NO_FIRST for w in words) else None
    if any(w in _YES_CORE for w in words) and all(w in _YES_CORE or w in _YES_ALSO for w in words):
        return "accept"
    return None


def offer_is_current(context: Any, last_reply: str | None) -> bool:
    """The stored offer belongs to THIS turn's question: same chosen provider, same search revision, and its question is in the reply
    the patient read last (any turn in between, or another place chosen, makes it void)."""
    offer = getattr(context, "pending_offer", None)
    if offer is None:
        return False
    entry = getattr(context, "selected_provider", None)
    provider_id = context.criteria.provider_id
    if not (entry is not None and provider_id is not None and entry.provider_id == provider_id == offer.provider_id
            and offer.for_revision == context.revision):
        return False
    # P1-A: the recorded question of the last reply says it was this offer (whatever its wording); the reply's wording only for a
    # session without a recorded question
    pending = getattr(context, "pending_question", None)
    if pending is not None and pending.kind == "offer" and pending.for_revision == context.revision:
        return True
    return bool(last_reply) and offer.question in last_reply


# ------------------------------------------------------------------------------------------------ the server's offer texts
def joined(names: Sequence[str], language: str) -> str:
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return ("، ".join(names[:-1]) + " و" + names[-1]) if language == "ar" else (", ".join(names[:-1]) + " and " + names[-1])


def place_names(places: Sequence[Mapping[str, Any]], language: str, limit: int = 3) -> list[str]:
    """The official names of verified places (the Arabic one in Arabic when there is one), each once, at most ``limit``."""
    from medmind.engine.discovery.replies.doctor import display_name

    out: list[str] = []
    for place in places:
        name = display_name(place, language)
        if name and name not in out:
            out.append(name)
        if len(out) >= limit:
            break
    return out


def doctor_offer_question(language: str) -> str:
    return "ممكن أشوفلك المواعيد هناك؟" if language == "ar" else "Would you like me to check the appointments there?"


def doctor_elsewhere_reply(*, language: str, wanted: str, place: str, others: Sequence[Mapping[str, Any]], count: int) -> str:
    """
    No doctor of that kind at the chosen place, while the same search finds some at other places (same specialty, sector, area, visit
    mode). The other places are named from the verified doctor rows; their appointments are NOT claimed - checking them is offered.
    """
    names = place_names(others, language)
    more = len({str(p.get("provider_id")) for p in others}) > len(names)
    if language == "ar":
        where = joined(names, language) + (" وأماكن تانية" if more else "") if names else "أماكن تانية"
        return f"للأسف مش لاقي {wanted} في {place}. بس فيه {wanted} في {where} بنفس الشروط.\n{doctor_offer_question(language)}"
    where = joined(names, language) + (" and other places" if more else "") if names else "other places"
    return (f"I couldn't find a {wanted} at {place}. There is a {wanted} at {where} with the same preferences.\n"
            f"{doctor_offer_question(language)}")


def offer_declined_reply(*, kind: str, place: str, language: str, lab: bool = False) -> str:
    """The patient keeps the chosen place: nothing is searched, nothing changes."""
    if language == "ar":
        if kind == "doctor_elsewhere":
            return f"تمام، نفضل في {place}. ممكن نجرّب يوم تاني أو تخصص تاني هناك."
        return f"تمام، نفضل في {place}. ممكن نشوف {'تحليل' if lab else 'خدمة'} تاني{'' if lab else 'ة'} هناك."
    if kind == "doctor_elsewhere":
        return f"Okay, we'll stay with {place}. We can try another day or another specialty there."
    return f"Okay, we'll stay with {place}. We can look at another {'test' if lab else 'service'} there."
