"""Resolve a patient's words to entities the caller holds from the public catalog.

Scores (0..1), the best one per entity:
  1.00  exact        the words are a name of the entity (normalized)
  0.95  whole name   every identifying word of a name is in the words ("مستشفى القاهرة التخصصي فين")
  0.92  part name    every identifying word said is in one name and nothing else was said ("القلب" for "أمراض القلب", "Dr Ahmed")
  0.90  concept      the words and a name share a curated concept with no foreign modifier ("دكتور عيال" / "طب الأطفال")
  0.70  concept+mod  the name adds a discipline the patient did not say ("قلب" / "جراحة القلب"): a candidate, never chosen alone
  0.70  type         the identifying words fit but the KIND of place differs ("معمل السلام" / "مستشفى السلام"): a candidate, never chosen
  0.70-0.88 fuzzy    a typo or a spelling variant ("كارديولوجي", "الباطنا", "Mohamad"): difflib similarity, also on letters said alike
  +0.03 context      the entity belongs to the place or provider being talked about (a tie-breaker only)
Doctors: the spellings of a given name are one word (Mohamed / Mohammed / محمد, "Abd El Rahman" / عبدالرحمن) and word order is free.

"resolved": the best is at least 0.85 and no DIFFERENT entity is within 0.05 of it. "ambiguous": several are, or the best is below 0.85
(one candidate to confirm: "تقصد جراحة القلب؟"). "none": nothing reaches 0.70 (a lower candidate is never offered). Entities with the
same concept and the same score are different entities: the caller decides whether one concept at several places is one answer (a
search across places) or a question (a choice).
A fuzzy, type or concept+modifier match is "approximate": it may inform an answer; a booking choice always needs the patient's explicit
pick (Resolution.selectable is None for it).

GROUNDING AND ISOLATION. Only the ``entities`` passed in can ever come out: nothing is read, invented or derived from a name. An entity
is visible only to its own tenant (see ``visible``); with ``kind`` an entity of another kind is dropped; with ``place`` an entity that carries places and none inside the
requested place is dropped. ``ground()`` checks an id that came from anywhere else (a model's plan, a button) against the same entities.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Iterable, Sequence

from medmind.entity_resolution.lexicon import FILLER, MODIFIERS, TYPE_WORDS, canon_words, concept_terms
from medmind.entity_resolution.normalize import key, phonetic
from medmind.entity_resolution.places import place_matches
from medmind.entity_resolution.references import number_reference, refers_back

RESOLVE_AT = 0.85
CANDIDATE_AT = 0.70
MARGIN = 0.05
MAX_TEXT = 1000                    # characters read from a message: a reference to a catalog entity is short, and matching must stay fast
MAX_FUZZY_WORDS = 12
MAX_WORD = 40
FUZZY_AT = 0.80
CONTEXT_BOOST = 0.03
APPROXIMATE = ("fuzzy", "concept+modifier", "type")
PLACE_KINDS = frozenset({"provider", "branch", "laboratory", "hospital", "clinic"})      # entities named after a place, with a kind of place


@dataclass(frozen=True)
class Entity:
    kind: str                         # "specialty" | "service" | "provider" | "doctor" | "branch" | "laboratory"
    id: str                           # the catalog id the tools returned (never made up)
    names: tuple[str, ...]            # official names as stored (Arabic, English, code)
    provider_id: str | None = None
    data: Any = None                  # the caller's row(s), passed back untouched
    places: tuple[str, ...] = ()      # where it is, as the catalog says (city, district, address words)
    tenant_id: str | None = None      # the tenant that owns it
    public: bool = False              # a catalog entity shared by every tenant (no tenant_id); without it an unstamped entity belongs to no tenant


@dataclass(frozen=True)
class Match:
    entity: Entity
    score: float
    method: str
    concepts: tuple[str, ...] = ()

    @property
    def approximate(self) -> bool:
        return self.method in APPROXIMATE


@dataclass
class Resolution:
    status: str                       # "resolved" | "ambiguous" | "none"
    matches: list[Match] = field(default_factory=list)

    @property
    def best(self) -> Match | None:
        return self.matches[0] if self.status == "resolved" and self.matches else None

    @property
    def selectable(self) -> Entity | None:
        """The ONE entity that may be chosen without asking: resolved and not approximate. Anything else is a question for the patient."""
        best = self.best
        return best.entity if best is not None and not best.approximate else None

    def top(self, margin: float = MARGIN) -> list[Match]:
        """The matches tied with the best (what an "ambiguous" answer asks about, or one concept found at several places)."""
        if not self.matches:
            return []
        head = self.matches[0].score
        return [m for m in self.matches if m.score >= max(CANDIDATE_AT, head - margin)]


def _words(text, kind: str = "") -> list[str]:
    words = [w[:MAX_WORD] for w in key(str(text or "")[:MAX_TEXT]).split() if w not in FILLER]
    return canon_words(words) if kind == "doctor" else words


def _concepts(words: Sequence[str], kind: str) -> dict[str, set[int]]:
    """concept -> positions of the words its terms cover (whole-word, contiguous)."""
    found: dict[str, set[int]] = {}
    for concept, terms in concept_terms(kind).items():
        for term in terms:
            n = len(term)
            for i in range(len(words) - n + 1):
                if tuple(words[i:i + n]) == term:
                    found.setdefault(concept, set()).update(range(i, i + n))
    return found


def _modifiers(words) -> set[str]:
    """The discipline modifiers among ``words`` (also when joined with "و": "وجراحة")."""
    return {w for w in words if w in MODIFIERS or (w.startswith("و") and len(w) > 3 and (w[1:] in MODIFIERS or w[1:].removeprefix("ال") in MODIFIERS))}


def _similarity(said: list[str], own: list[str]) -> float:
    if len(said) > MAX_FUZZY_WORDS or len(own) > MAX_FUZZY_WORDS:
        return 0.0                                   # a long sentence is not a misspelled name
    pairs = [(" ".join(said), " ".join(own)), (" ".join(phonetic(w) for w in said), " ".join(phonetic(w) for w in own))]
    ratio = max(SequenceMatcher(None, a, b).ratio() for a, b in pairs)
    if len(own) == 1 and len(said) == 1 and len(said[0]) >= 4 and len(own[0]) >= 4:
        ratio = max(ratio, SequenceMatcher(None, phonetic(said[0]), phonetic(own[0])).ratio())
    return ratio


def _score_words(said: list[str], own: list[str], said_concepts: dict[str, set[int]], own_all: list[str], kind: str):
    if said == own:
        return 1.0, "exact", ()
    said_set, own_set = set(said), set(own)
    if own_set <= said_set and (len(own_set) > 1 or len(said_set) <= 3):
        return 0.95, "whole name", ()
    if said_set <= own_set:
        if kind == "specialty" and _modifiers(own_set - said_set):
            return 0.70, "concept+modifier", ()          # "قلب" in "جراحة القلب": another discipline the patient did not say
        return 0.92, "part name", ()
    name_concepts = _concepts(own_all, kind)
    shared = tuple(sorted(set(said_concepts) & set(name_concepts)))
    if shared:
        covered = set().union(*(name_concepts[c] for c in shared))
        foreign = _modifiers(own_all[i] for i in range(len(own_all)) if i not in covered)
        if kind == "specialty" and foreign - said_set:
            return 0.70, "concept+modifier", shared
        return 0.90, "concept", shared
    similarity = _similarity(said, own)
    if similarity >= FUZZY_AT:
        return round(0.70 + 0.18 * (similarity - FUZZY_AT) / (1 - FUZZY_AT), 3), "fuzzy", ()
    return 0.0, "", ()


def _score_name(said: list[str], said_concepts: dict[str, set[int]], name: str, kind: str) -> tuple[float, str, tuple[str, ...]]:
    own = _words(name, kind)
    own_all = key(name).split()                     # with filler words: concept terms such as "طب عام" are whole phrases
    if not own or not said:
        return 0.0, "", ()
    if kind not in PLACE_KINDS:
        return _score_words(said, own, said_concepts, own_all, kind)
    # a place: its identity is the words that are not "hospital", "مستشفى", "lab", "معمل"...; the kind of place only decides between equals
    said_id, own_id = [w for w in said if w not in TYPE_WORDS], [w for w in own if w not in TYPE_WORDS]
    if not said_id or not own_id:
        return 0.0, "", ()                           # "مستشفى" alone names no place
    score = _score_words(said_id, own_id, said_concepts, own_all, kind)
    said_types, own_types = {TYPE_WORDS[w] for w in said if w in TYPE_WORDS}, {TYPE_WORDS[w] for w in own if w in TYPE_WORDS}
    if score[0] > CANDIDATE_AT and said_types and own_types and not said_types & own_types:
        return CANDIDATE_AT, "type", ()
    if score[1] == "exact" and own_types and not said_types:
        return 0.92, "part name", ()                 # "السلام" is one word of "مستشفى السلام" and of "معمل السلام": not an exact name of either
    return score


def visible(entity: Entity, tenant_id: str | None) -> bool:
    """May this entity be shown to ``tenant_id``? Fails closed: missing tenant metadata never widens access.
    * a tenant is asked for: the entity must carry that tenant, or be an explicitly ``public`` entity with no tenant of its own;
    * no tenant is asked for (a caller that does not scope, such as a provider-scoped public catalog): only entities with no tenant."""
    owner = str(entity.tenant_id).lower() if entity.tenant_id is not None else None
    if tenant_id is None:
        return owner is None
    return owner == str(tenant_id).lower() if owner is not None else bool(entity.public)


def resolve(words: str, entities: Iterable[Entity], *, kind: str | None = None, context_ids: Iterable[str] = (),
            place: str | None = None, tenant_id: str | None = None) -> Resolution:
    """The entities ``words`` most plausibly mean (see the module docstring). Only ``entities`` can ever be returned."""
    entities = [e for e in entities if visible(e, tenant_id)]
    kind = kind or (entities[0].kind if entities else "specialty")
    entities = [e for e in entities if e.kind == kind]                    # a service named "Cardiology" is not a specialty
    if place:
        entities = [e for e in entities if not e.places or any(place_matches(place, p) for p in e.places)]
    said = _words(words, kind)
    said_concepts = _concepts([w[:MAX_WORD] for w in key(str(words or "")[:MAX_TEXT]).split()], kind)
    context = {str(c).lower() for c in context_ids if c}
    scored: list[Match] = []
    for entity in entities:
        best = (0.0, "", ())
        for name in entity.names:
            if name:
                best = max(best, _score_name(said, said_concepts, name, kind), key=lambda b: b[0])
        if best[0] >= CANDIDATE_AT - CONTEXT_BOOST:
            score = best[0] + (CONTEXT_BOOST if context and (str(entity.id).lower() in context or str(entity.provider_id).lower() in context)
                               else 0.0)
            if score >= CANDIDATE_AT:
                scored.append(Match(entity, round(min(score, 1.0), 3), best[1], best[2]))
    scored.sort(key=lambda m: (-m.score, str(m.entity.names[0] if m.entity.names else "")))
    if not scored:
        return Resolution("none")
    head = scored[0]
    rivals = [m for m in scored[1:] if m.score >= head.score - MARGIN and m.entity.id != head.entity.id]
    if head.score >= RESOLVE_AT and not rivals:
        return Resolution("resolved", scored)
    return Resolution("ambiguous", scored)


def ground(entity_id: Any, entities: Iterable[Entity], *, kind: str | None = None, tenant_id: str | None = None) -> Entity | None:
    """The held entity with this id, or None. For an id that did not come from resolve(): a model's plan, a button, a stored reference.
    An id the caller does not hold, of another kind or of another tenant is never an entity."""
    wanted = str(entity_id or "").strip().lower()
    if not wanted:
        return None
    for entity in entities:
        if str(entity.id).lower() != wanted or (kind and entity.kind != kind):
            continue
        if visible(entity, tenant_id):
            return entity
    return None


def choose(words: str, shown: Sequence[Entity], *, kind: str | None = None, focus_id: str | None = None, tenant_id: str | None = None,
           place: str | None = None) -> Resolution:
    """What the patient points at in the list ``shown`` (in the order the patient read it): its number or ordinal ("التاني", "رقم 2",
    "the last one"), a back reference to ``focus_id`` ("ده", "نفس الدكتور"), or its name. Always one of ``shown``; a position beyond the
    list, or two entities for one pick, is "none" / "ambiguous", never a guess."""
    held = [e for e in shown if visible(e, tenant_id) and (kind is None or e.kind == kind)]
    if not held:
        return Resolution("none")
    from medmind.entity_resolution.normalize import normalize

    position, _ = number_reference(normalize(words), len(shown))
    if position is not None:
        index = position - 1
        entity = shown[index] if 0 <= index < len(shown) else None
        return Resolution("resolved", [Match(entity, 1.0, "position")]) if entity in held else Resolution("none")      # the number counts the list as shown; an entity of another kind or tenant is not a pick
    if focus_id and refers_back(words):
        entity = ground(focus_id, held, kind=kind, tenant_id=tenant_id)
        return Resolution("resolved", [Match(entity, 1.0, "reference")]) if entity is not None else Resolution("none")
    return resolve(words, held, kind=kind, context_ids=[focus_id] if focus_id else (), place=place, tenant_id=tenant_id)
