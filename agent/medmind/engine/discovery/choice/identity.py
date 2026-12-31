"""
Global AI Search (p30, prepared for Stage 3): which provider of the CURRENT verified results a patient means.

Pure functions, no I/O. The contract Stage 3 will use to turn "مستشفى السلام", "Al-Salam Public Hospital", "التاني" or "2" into a
provider_id:

  * only the providers of the current verified search can be chosen (the summaries or provider list the patient was shown);
  * every accepted name resolves to the provider's canonical provider_id: its official name, its official Arabic name (when it has
    one), a VERIFIED alias given by the caller (none exist in the database today), or its number in the list that was shown;
  * a reference that fits more than one provider is AMBIGUOUS and returns every candidate: nothing is picked arbitrarily;
  * nothing the model wrote is used: the text is the patient's message, the names come from the catalog, identifiers are never derived
    from names.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")      # tashkeel and tatweel

from medmind.entity_resolution.normalize import normalize                       # the one text normalization
from medmind.entity_resolution.references import (                               # the one list of choosing words (entity_resolution.references)
    FILLERS, FRANCO_ORDINALS, GENERIC_PLACE_WORDS as _GENERIC, INDEFINITE_FRANCO, LAST_WORDS, NUMBER_PREFIX, NUMBER_WORDS, ORDINALS,
    number_reference,
)       # noqa: F401 - re-exported: other modules import these names from here


@dataclass(frozen=True)
class ProviderChoice:
    status: Literal["resolved", "ambiguous", "not_found"]
    provider_id: str | None = None
    candidates: tuple[str, ...] = field(default_factory=tuple)
    matched_by: str = ""            # "number" | "name" | "alias" | ""
    # Stage 3C: the list number said (also outside the list), whether the message is ONLY the reference, whether every distinctive
    # word of the matched name was said, and whether the number was outside the list shown
    position: int | None = None
    pure: bool = False
    whole_name: bool = False
    out_of_range: bool = False


def _names(entry: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(normalized name, how it was matched) for every official name of a provider."""
    found = []
    for key in ("provider_name", "name", "provider_name_ar", "name_ar"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            found.append((normalize(value), "name"))
    return found


def _bare(word: str) -> str:
    """'السلام' and 'سلام' are the same name word (the Arabic article is not part of a name)."""
    return word[2:] if word.startswith("ال") and len(word) > 4 else word


def _distinctive(name: str) -> set[str]:
    return {_bare(word) for word in name.split() if word not in _GENERIC and len(word) > 1}


def resolve_provider_reference(
    text: str,
    shown: Sequence[Mapping[str, Any]],
    *,
    aliases: Mapping[str, Iterable[str]] | None = None,
) -> ProviderChoice:
    """
    The provider of ``shown`` (in the order the patient saw them, numbered from 1) that ``text`` refers to.

    ``aliases``: provider_id -> VERIFIED alternative names (for example from a curated alias table); only providers in ``shown`` count.

    Stage 3C: a number is the number the server PRINTED in front of the provider (``shown_number``) when the list has them; ordinals in
    Arabic (masculine and feminine), English and common Franco-Arabic; "الأخير" / "last"; conversational words around the reference
    ("اختار", "خلينا في", "عايز", "I'll take") are ignored. ``pure`` says whether the message is ONLY the reference; ``whole_name``
    whether every distinctive word of the matched name was said (a single word such as a city is never enough on its own).
    """

    ids = [str(entry.get("provider_id") or entry.get("id") or "") for entry in shown]
    if not text or not any(ids):
        return ProviderChoice("not_found")

    wanted = normalize(text)

    # 1. the number of the list that was shown
    position, pure = number_reference(wanted, len(ids))
    if position is not None:
        printed = {int(e["shown_number"]): i for i, e in enumerate(shown) if isinstance(e.get("shown_number"), int)}
        index = printed.get(position) if printed else (position - 1 if 1 <= position <= len(ids) else None)
        if index is not None and ids[index]:
            return ProviderChoice("resolved", ids[index], (ids[index],), "number", position=position, pure=pure, whole_name=True)
        return ProviderChoice("not_found", position=position, pure=pure, out_of_range=True)

    # the words around a name are not part of it
    core = " ".join(w for w in wanted.split() if w not in FILLERS)
    if not core:
        return ProviderChoice("not_found")

    # 2. a whole official name or verified alias, said exactly
    exact: dict[str, str] = {}
    for provider_id, entry in zip(ids, shown):
        names = _names(entry) + [(normalize(a), "alias") for a in (aliases or {}).get(provider_id, ()) if str(a).strip()]
        for name, how in names:
            if name == core:
                exact.setdefault(provider_id, how)
    if len(exact) == 1:
        provider_id, how = next(iter(exact.items()))
        return ProviderChoice("resolved", provider_id, (provider_id,), how, pure=True, whole_name=True)
    if len(exact) > 1:
        return ProviderChoice("ambiguous", None, tuple(exact), pure=True, whole_name=True)

    # 3. the distinctive words of a name (not "hospital", "مستشفى", "خاص", "العام"...) said by the patient
    said = {_bare(word) for word in core.split()}
    allowed = {_bare(g) for g in _GENERIC}
    partial: dict[str, tuple[str, bool, bool]] = {}
    for provider_id, entry in zip(ids, shown):
        names = _names(entry) + [(normalize(a), "alias") for a in (aliases or {}).get(provider_id, ()) if str(a).strip()]
        for name, how in names:
            words = _distinctive(name)
            own = {_bare(word) for word in name.split()}
            # every word said is part of this name, or the whole name was said and no other word describes another kind of place
            # ("مستشفى الجيزة الخاص" is not "مستشفى الجيزة العام"; "h-giza-priv" is not "h-giza-pub")
            if words and ((said & words and said <= own) or (words <= said and not (said - own) & allowed)):
                whole = words <= said
                only = said <= own
                best = partial.get(provider_id)
                if best is None or (whole, only) > (best[1], best[2]):
                    partial[provider_id] = (how, whole, only)
    if len(partial) == 1:
        provider_id, (how, whole, only) = next(iter(partial.items()))
        return ProviderChoice("resolved", provider_id, (provider_id,), how, pure=only, whole_name=whole)
    if len(partial) > 1:
        return ProviderChoice("ambiguous", None, tuple(partial), pure=all(v[2] for v in partial.values()),
                              whole_name=all(v[1] for v in partial.values()))

    return ProviderChoice("not_found")


@dataclass(frozen=True)
class ProviderPick:
    """
    Stage 3C: what the patient's words do with the list of THIS session.

    kind: "selected" (entry), "ambiguous" (candidates), "out_of_range" (position), "not_found", "no_list", "stale", "wrong_type",
          "left" (the patient leaves the chosen place), or "none" (the words are not a choice from the list: the turn goes on).
    """
    kind: str
    entry: Any = None
    candidates: tuple = ()
    position: int | None = None
    size: int = 0


DOCTOR_PROVIDER_TYPES = ("clinic", "hospital", "medical_center")


def list_is_stale(snapshot: Any, context: Any) -> bool:
    """A list of a doctor or lab search belongs to the conditions it was shown for; a provider list (no availability) does not."""
    if snapshot is None or snapshot.booking_type == "discovery":
        return False
    return snapshot.booking_type != context.criteria.booking_type or snapshot.for_revision != context.revision


def choose_displayed_provider(text: str, context: Any, *, from_planner: bool = False) -> ProviderPick:
    """
    Resolve the patient's words against the provider list stored in THIS session (context.displayed_providers) - never anything else.

    Before the planner (``from_planner`` False) only a message that is ONLY a choice counts: a list number or ordinal, or a whole
    official name; a bare number outside the list is left alone (it may be a time). With the words the planner extracted as a place
    reference (``from_planner`` True) any unique match counts and anything else gets a clarification.
    """
    # "أي مكان" / "مكان تاني" / "any place" after a choice: leave the chosen place (never a choice of the list)
    if not from_planner and leaves_chosen_provider(text) and (
        getattr(context, "selected_provider", None) is not None or getattr(context.criteria, "provider_id", None) is not None
    ):
        return ProviderPick("left")

    snapshot = getattr(context, "displayed_providers", None)
    entries = list(snapshot.entries) if snapshot is not None else []
    wanted = normalize(text)
    core = [w for w in wanted.split() if w not in FILLERS]
    position, pure = number_reference(wanted, len(entries))
    bare_digit = len(core) == 1 and core[0].isdigit()

    if not entries:
        if position is not None and not bare_digit and (pure or from_planner):
            return ProviderPick("no_list", position=position)
        return ProviderPick("none")

    shown = [entry.model_dump(mode="json") for entry in entries]
    choice = resolve_provider_reference(text, shown)

    # p38b (scenario Q): the whole official name of a place the search found but did NOT show is answered "not in the list" by the
    # server (never chosen, and never left to the model, which could imply it was shown)
    if choice.status == "not_found" and not choice.out_of_range and getattr(snapshot, "not_shown", ()):
        hidden = resolve_provider_reference(text, [h.model_dump(mode="json") for h in snapshot.not_shown])
        # p38c: only a WHOLE official name (the patient's own message, or the planner's quote of it) is this answer
        if hidden.status == "resolved" and hidden.matched_by != "number" and hidden.whole_name and (from_planner or hidden.pure):
            return ProviderPick("not_found", size=len(entries))

    if not from_planner and not choice.pure:
        return ProviderPick("none")

    if choice.status == "resolved":
        if not from_planner and choice.matched_by != "number" and not choice.whole_name:
            return ProviderPick("none")
        entry = next(e for e in entries if str(e.provider_id) == choice.provider_id)
        if list_is_stale(snapshot, context):
            return ProviderPick("stale", entry=entry, size=len(entries))
        booking = context.criteria.booking_type
        if (booking == "doctor" and entry.org_type not in DOCTOR_PROVIDER_TYPES) or (booking == "lab" and entry.org_type != "diagnostic_lab"):
            return ProviderPick("wrong_type", entry=entry, size=len(entries))
        return ProviderPick("selected", entry=entry, position=choice.position, size=len(entries))

    if choice.status == "ambiguous":
        candidates = tuple(e for e in entries if str(e.provider_id) in choice.candidates)
        return ProviderPick("ambiguous", candidates=candidates, size=len(entries))

    if choice.out_of_range:
        if bare_digit and not from_planner:
            return ProviderPick("none")
        return ProviderPick("out_of_range", position=choice.position, size=len(entries))

    if from_planner and refers_to_chosen_place(text, context):
        return ProviderPick("none")                 # p38c: "هناك" / "نفس المستشفى" / a quote naming no place: the chosen place stays
    return ProviderPick("not_found", size=len(entries)) if from_planner else ProviderPick("none")


# p38c: words that point back at the place already chosen ("هناك", "نفس المستشفى", "المستشفى دي", "there", "the same hospital")
_BACK_WORDS = frozenset({"هناك", "هنا", "هناكا", "نفس", "ده", "دي", "دا", "دى", "ذات", "there", "here", "same", "this", "that", "it"})


def refers_to_chosen_place(reference: str, context: Any) -> bool:
    """
    With a provider chosen, a planner place reference that matched no place of the list means that chosen place when it names no
    place at all (no place word: "هناك", "جلدية", "دكتور جلدية هناك"; a list number never reaches this) or only points back at it ("نفس المستشفى",
    "المستشفى دي", "the same hospital"). A reference with a place word and a name ("مستشفى السلام") is not this.
    """
    if getattr(context, "selected_provider", None) is None and getattr(getattr(context, "criteria", None), "provider_id", None) is None:
        return False
    words = normalize(reference).split()
    if not words:
        return False
    place = {_bare(w) for w in _PLACE_NOUNS} | {_bare(w) for w in _GENERIC}
    named = [w for w in words if _bare(w) in place]
    if not named:
        return True
    return any(w in _BACK_WORDS for w in words) and all(_bare(w) in place or w in _BACK_WORDS or w in FILLERS for w in words)


LEAVE_PHRASES = frozenset({
    "اي مكان", "اي مكان تاني", "مكان تاني", "مكان غيره", "مكان غير ده", "اماكن تانيه", "حته تانيه", "كل الاماكن",
    "any place", "anywhere", "another place", "other places", "somewhere else", "every place", "all places",
    "ay makan", "makan tany", "makan tani",
    # p103: «مكان غير ده» was listed but never matched: «ده» is a filler, so the message reads «مكان غير»
    "مكان غير", "اماكن غير", "حته غير",
})
_LEAVE_FILLERS = frozenset({"ندور", "دور", "دوري", "نشوف", "شوف", "نبحث", "ابحث", "search", "look", "at", "in", "try", "show", "me"})


# Stage 3D: "شوف معمل تاني", "لا، عايز نفس التحليل في معمل تاني", "Search another laboratory": a place noun with "another" around it,
# and nothing else than conversational words or "the same test" (the definite "المعمل التاني" stays the second of the list)
_PLACE_NOUNS = frozenset({
    "مكان", "معمل", "معامل", "مستشفي", "مستشفيات", "عياده", "عيادات", "مركز", "مراكز", "حته", "lab", "labs", "laboratory",
    "laboratories", "place", "places", "hospital", "hospitals", "clinic", "clinics", "center", "centers", "centre", "makan",
})
_OTHER_AFTER = frozenset({"تاني", "تانيه", "تانيين", "غيره", "غيرها", "غيرهم", "اخر", "اخري", "تانين", "tany", "tani", "else"})
_OTHER_BEFORE = frozenset({"another", "other", "different", "a"})
_LEAVE_WORDS = frozenset({
    "لا", "طب", "شوف", "شوفلي", "شوفيلي", "دور", "دورلي", "ندور", "نشوف", "عاوز", "نفس", "التحليل", "تحليل", "الخدمه", "خدمه",
    "الحاجه", "الكشف", "ممكن", "بقي", "او", "search", "find", "look", "for", "same", "test", "service", "at", "in", "show",
    "me", "try", "can", "you", "a", "an", "instead", "check", "lets", "do", "it", "شوفي",
})


def asks_for_another_provider(message: str, plan: Any, chosen: Any, criteria: Any) -> str | None:
    """
    p38b: does this message CLEARLY ask for another provider or a search everywhere, while ``chosen`` is the provider the patient
    chose? The planner's search_scope "new" alone is not enough (live, scenario L: "عايز دكتور جلدية" right after choosing a hospital
    was marked "new" and the hospital was dropped). Clear means one of: the leaving words ("أي مكان", "مكان تاني", "anywhere"); a
    place the patient names in THIS message that is not the search's place; a provider type the chosen provider is not; the other
    sector. Returns the reason, or None (the chosen provider stays).
    """
    said = f" {normalize(message)} "
    if leaves_chosen_provider(message) or any(f" {phrase} " in said for phrase in LEAVE_PHRASES if " " in phrase):
        return "leave_words"
    if any(f" {phrase} " in said for phrase in _START_OVER):
        return "start_over"
    if (
        getattr(plan, "booking_type", None) is None
        and getattr(plan, "org_types", None)
        and not any(getattr(plan, f, None) for f in ("specialty", "doctor_name", "service_query", "lab_tests"))
    ):
        return "provider_search"                       # a list of places is asked for, not a doctor or a service there
    place = getattr(plan, "location", None) or ""
    if place.strip() and reference_is_in_message(place, message) and normalize(place) != normalize(getattr(criteria, "location", None) or ""):
        return "other_place"
    types = set(getattr(plan, "org_types", None) or ())
    if types and getattr(chosen, "org_type", None) and chosen.org_type not in types:
        return "other_type"
    sector = getattr(plan, "sector_type", None)
    if sector and getattr(chosen, "sector_type", None) and sector != chosen.sector_type:
        return "other_sector"
    return None


_START_OVER = tuple(normalize(p) for p in (
    "من الأول", "من الاول", "من جديد", "من البداية", "بحث جديد", "ندور من جديد", "أدور من جديد",
    "start over", "from scratch", "new search", "start again", "search again", "from the beginning",
))


_ANY_PLACE_WORDS = frozenset({"اي", "كل", "any", "anywhere", "every", "all", "ay"})


def leave_means_another(text: str) -> bool:
    """p103 (live 15:0x): «مكان تاني» / «مكان غير ده» / "another place" = a DIFFERENT place (the one left is kept out of the next
    lists); «أي مكان» / «كل الأماكن» / "any place" = every place again. Only for a message that leaves the chosen place."""
    if not leaves_chosen_provider(text):                 # e.g. «آه» to an offer: not the patient's own words for leaving
        return False
    words = [w for w in normalize(text).split() if w not in FILLERS]
    return not (set(words) & _ANY_PLACE_WORDS)


def leaves_chosen_provider(text: str) -> bool:
    """The whole message says "not (only) this place": a fixed list of phrases, after the usual conversational words."""
    core = [w for w in normalize(text).split() if w not in FILLERS and w not in _LEAVE_FILLERS]
    if " ".join(core) in LEAVE_PHRASES:
        return True
    words = [w for w in normalize(text).split() if w not in FILLERS]
    for i, word in enumerate(words):
        if word in _PLACE_NOUNS and i + 1 < len(words) and words[i + 1] in _OTHER_AFTER:
            rest = words[:i] + words[i + 2:]
        elif word in _OTHER_BEFORE and i + 1 < len(words) and words[i + 1] in _PLACE_NOUNS and word != "a":
            rest = words[:i] + words[i + 2:]
        else:
            continue
        if all(w in _LEAVE_WORDS for w in rest):
            return True
    return False


def reference_is_in_message(reference: str, message: str) -> bool:
    """The planner's place reference must be the patient's own words: every word of it appears in the message."""
    said = set(normalize(message).split())
    words = normalize(reference).split()
    return bool(words) and all(word in said for word in words)


FRANCO_CHOICE_WORDS = frozenset(
    set(FRANCO_ORDINALS) | {"el", "al", "rakam", "ra2am", "akher", "a5er", "wa7ed", "etnein", "etneen", "talata"}
)


def language_text(message: str, entries: Sequence[Any]) -> str:
    """
    The words of a choice that say which language the patient writes in: the message without the words of a place name of the list
    (its official names are in both languages) and without Franco-Arabic choice words ("el tany" is Egyptian Arabic). Choosing
    "Cairo Specialized Hospital" in an Arabic conversation does not switch it to English; "the second one" does.
    """
    names: set[str] = set()
    for entry in entries:
        for name, _ in _names(entry if isinstance(entry, Mapping) else entry.model_dump(mode="json")):
            names |= {_bare(word) for word in name.split()}
    return " ".join(w for w in normalize(message).split() if _bare(w) not in names and w not in FRANCO_CHOICE_WORDS)


def shown_order(summaries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """
    The order in which the provider-first answer numbers the places: the places open on the requested day first (as listed), then
    the others in the summary order. The numbers a patient says refer to this order.

    Stage 3B: superseded by build_displayed_providers (the order read from the reply the patient actually got); kept for Stage 3C.
    """

    on_day = [s for s in summaries if (s.get("nearest") or {}).get("scope") == "requested_date"]
    return on_day + [s for s in summaries if s not in on_day]


# ================================================================================================ Stage 3B: the providers the patient was shown
# A list marker at the start of a line: "1." "2)" "3 -" "١." (Latin or Arabic-Indic digits).
LIST_MARKER = re.compile(r"^\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,2})\s*[.)\-\u2013\u2014]\s*")
_SPACE = re.compile(r"\s+")
_AVAILABILITY = ("requested_date", "later_date", "none_found", "not_verified", "not_checked")


def list_number(line: str) -> int | None:
    """The number of a list line ("2. ..." -> 2), None when the line is not numbered."""
    match = LIST_MARKER.match(line)
    return int(normalize(match.group(1))) if match else None


def response_candidates(response: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """
    Every provider of this turn's VERIFIED results that the reply could have shown, by provider_id: the provider summaries of a doctor
    search (with their nearest opening) and the providers of a provider or lab search. Nothing from the model.
    """
    found: dict[str, dict[str, Any]] = {}
    for row in response.get("provider_summaries") or []:
        if isinstance(row, Mapping) and row.get("provider_id") and row.get("provider_name"):
            found.setdefault(str(row["provider_id"]), {
                "provider_id": str(row["provider_id"]), "provider_name": str(row["provider_name"]),
                "provider_name_ar": row.get("provider_name_ar") or None,
                "org_type": row.get("org_type"), "sector_type": row.get("sector_type"),
                "nearest": row.get("nearest") if isinstance(row.get("nearest"), Mapping) else {},
            })
    for row in response.get("providers") or []:
        if isinstance(row, Mapping) and row.get("id") and row.get("name"):
            found.setdefault(str(row["id"]), {
                "provider_id": str(row["id"]), "provider_name": str(row["name"]), "provider_name_ar": row.get("name_ar") or None,
                "org_type": row.get("org_type"), "sector_type": row.get("sector_type"),
                # a laboratory search with a day: its first free time (search.labs)
                "nearest": {"scope": "later_date" if row["first_opening"].get("later") else "requested_date", "date": row["first_opening"].get("date"),
                            "time": row["first_opening"].get("time")} if isinstance(row.get("first_opening"), Mapping) else {},
            })
    return found


def _forms(candidate: Mapping[str, Any]) -> list[str]:
    """The exact strings a reply shows for a provider: its official name and its official Arabic name (spaces collapsed)."""
    forms = []
    for key in ("provider_name", "provider_name_ar"):
        value = candidate.get(key)
        if isinstance(value, str) and value.strip():
            forms.append(_SPACE.sub(" ", value).strip())
    return list(dict.fromkeys(forms))


def places_in_text(text: str, candidates: Mapping[str, Mapping[str, Any]]) -> tuple[list[tuple[str, int | None]], bool]:
    """
    The providers whose official name appears in ``text``, in the order they first appear, each with the list number of its line
    (when its line is numbered and it is the first provider on that line). Longer names win over names they contain. The second value
    is True when one shown string belongs to more than one provider (the reply cannot say which one the patient read).
    """
    body = _SPACE.sub(lambda m: "\n" if "\n" in m.group(0) else " ", text or "")
    owners: dict[str, set[str]] = {}
    for provider_id, candidate in candidates.items():
        for form in _forms(candidate):
            owners.setdefault(form, set()).add(provider_id)

    taken: list[tuple[int, int]] = []
    hits: list[tuple[int, str]] = []
    duplicate = False
    for form in sorted(owners, key=len, reverse=True):
        start = body.find(form)
        while start >= 0:
            end = start + len(form)
            if not any(start < b and a < end for a, b in taken):
                taken.append((start, end))
                if len(owners[form]) > 1:
                    duplicate = True
                for provider_id in sorted(owners[form]):
                    hits.append((start, provider_id))
            start = body.find(form, end)

    hits.sort()
    order: list[tuple[str, int | None]] = []
    first_on_line: set[int] = set()
    for at, provider_id in hits:
        line_start = body.rfind("\n", 0, at) + 1
        first = line_start not in first_on_line        # the first provider named on its line (a repeat counts too)
        first_on_line.add(line_start)
        if any(provider_id == seen for seen, _ in order):
            continue
        number = None
        if first:
            line_end = body.find("\n", at)
            number = list_number(body[line_start:line_end if line_end >= 0 else len(body)])
        order.append((provider_id, number))
    return order, duplicate


def numbered_list_is_shown(text: str, numbered: Sequence[tuple[str, int]], response: Mapping[str, Any]) -> bool:
    """
    p33: True when ``text`` shows every (provider_id, number) of the server's list: that provider named first on a line that starts
    with that number. Then the numbers the patient reads are exactly the stored ones.
    """
    # p33b: line by line (the server wrote these lines): the line numbered n names provider n first; when two providers share the
    # shown name, either of them may be the first on its line. No other numbered line may exist.
    candidates = response_candidates(response)
    lines = {}
    for line in str(text or "").split("\n"):
        number = list_number(line)
        if number is not None:
            if number in lines:
                return False
            lines[number] = line
    if not numbered or set(lines) != {number for _, number in numbered}:
        return False
    for provider_id, number in numbered:
        order, duplicate = places_in_text(lines[number], candidates)
        first = {pid for pid, _ in order} if duplicate else ({order[0][0]} if order else set())
        if str(provider_id) not in first:
            return False
    return True


def build_displayed_providers(
    *,
    response: Mapping[str, Any],
    places: Sequence[tuple[str, int | None]] | None,
    untracked_name: bool = False,
    source: str,
    revision: int,
    booking_type: str,
    target_date: Any = None,
    language: str | None = None,
):
    """
    The snapshot of the providers the patient was shown (a DisplayedProviders), from the FINAL reply of a search turn.

    ``places``: for a reply written by the model, the provider_ids of the place/provider name tokens it used, in order, with the list
    number of their line (from the reply generator: the identities come from the server's own token table, never from the model's text).
    None for a deterministic reply: the order is read from the reply text itself (the official names the code wrote).
    Only providers of this turn's verified results can appear; anything else is ignored.
    """
    from medmind.engine.discovery.session.context import DisplayedProvider, DisplayedProviders

    candidates = response_candidates(response)
    duplicate = False
    if places is None:
        places, duplicate = places_in_text(str(response.get("reply") or ""), candidates)

    entries = []
    for provider_id, number in places:
        candidate = candidates.get(str(provider_id))
        if candidate is None or any(e.provider_id == candidate["provider_id"] for e in entries) or len(entries) >= 20:
            continue
        nearest = candidate.get("nearest") or {}
        scope = nearest.get("scope") if nearest.get("scope") in _AVAILABILITY else "not_checked"
        dated = scope in ("requested_date", "later_date") and bool(nearest.get("date"))
        entries.append(DisplayedProvider(
            position=len(entries) + 1,
            shown_number=number,
            provider_id=candidate["provider_id"],
            provider_name=_SPACE.sub(" ", candidate["provider_name"]).strip()[:400],
            provider_name_ar=(_SPACE.sub(" ", candidate["provider_name_ar"]).strip()[:400] or None)
            if isinstance(candidate.get("provider_name_ar"), str) else None,
            org_type=candidate.get("org_type") if candidate.get("org_type") in ("clinic", "hospital", "medical_center", "diagnostic_lab") else None,
            sector_type=candidate.get("sector_type") if candidate.get("sector_type") in ("public", "private") else None,
            availability=scope,
            available_date=str(nearest.get("date"))[:10] if dated else None,
            available_time=str(nearest.get("time"))[:8] if dated and nearest.get("time") else None,
            availability_certain=bool(nearest.get("certain")) if dated else False,
        ))

    numbers = [entry.shown_number for entry in entries]
    if entries and all(n == entry.position for n, entry in zip(numbers, entries)):
        numbering = "numbered"
    elif any(n is not None for n in numbers):
        numbering = "partial"
    else:
        numbering = "none"

    note = (
        "no_providers" if not entries
        else "untracked_name" if untracked_name
        else "duplicate_name" if duplicate
        else "partial_numbering" if numbering == "partial"
        else ""
    )

    from medmind.engine.discovery.session.context import HiddenProvider

    shown_ids = {str(e.provider_id) for e in entries}
    hidden = [
        HiddenProvider(
            provider_id=c["provider_id"], provider_name=_SPACE.sub(" ", c["provider_name"]).strip()[:400],
            provider_name_ar=(_SPACE.sub(" ", c["provider_name_ar"]).strip()[:400] or None) if isinstance(c.get("provider_name_ar"), str) else None,
        )
        for pid, c in candidates.items() if pid not in shown_ids
    ][:50]

    return DisplayedProviders(
        entries=tuple(entries),
        not_shown=tuple(hidden),
        source="llm" if source == "llm" else "template",
        numbering=numbering,
        ordinal_safe=not note,
        ordinal_note=note,
        for_revision=max(int(revision), 0),
        booking_type=booking_type,
        target_date=target_date or None,
        language=language if language in ("ar", "en") else None,
    )
