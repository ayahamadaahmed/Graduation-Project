"""Shared entity resolution: patient words -> verified catalog entities.

Patients do not type catalog names: "قلب", "امراض القلب", "دكتور عيال", "الباطنه", "صورة دم", "رنين", "Dr Mohamad", "معمل السلام", "في المعادي".
This package maps such words to entities that the caller ALREADY HOLDS from the public catalog (rows the public MCP tools returned): it
never invents an entity or an id, and it never reads anything itself, so visibility, tenant and privacy rules stay those of the tools that
produced the entities.

  normalize.py   the one text normalization (Arabic / English / digits); shared by the date, time and national-ID resolvers
  lexicon.py     curated concepts (how people say a specialty, test or scan), spelling families of given names, kinds of place
  places.py      governorates and districts, with spelling variants; a place the patient stated
  references.py  how a patient points into a shown list: number, ordinal, "the last one", "that one"
  resolver.py    resolve / choose / ground: one engine for specialties, services, providers, laboratories, branches, doctors and places

The result is "resolved", "ambiguous" (several different entities are plausible: the caller asks) or "none". A match found only
approximately is marked so: it may inform an answer, never authorize a booking choice.
"""
from medmind.entity_resolution.normalize import key, normalize, to_ascii_digits, tokens
from medmind.entity_resolution.places import canonical_place, place_matches, stated_place
from medmind.entity_resolution.resolver import Entity, Match, Resolution, choose, ground, resolve, visible

__all__ = ["Entity", "Match", "Resolution", "canonical_place", "choose", "ground", "key", "normalize", "place_matches", "resolve",
           "stated_place", "to_ascii_digits", "tokens", "visible"]
