"""Medical services that are not a visit (an ECG, an ultrasound, an X-ray, a session): what the catalog has, and who can be booked for it.

Everything is read from the public catalog tools: ``search_global_services`` says which places offer it and what kind of service it is,
``search_global_doctors`` says which doctors do it (only those have times). Nothing is guessed from the name.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from medmind.engine.discovery.replies.services import _stem, name_matches, probe_text, term_variants, term_words
from medmind.entity_resolution.lexicon import concept_terms
from medmind.entity_resolution.normalize import key, normalize

logger = logging.getLogger("uvicorn.error")

ROWS = 50
VISIT = "consultation"
LAB = "diagnostic_lab"


@dataclass
class Procedure:
    """One service, however the places write its name."""
    name_ar: str
    name_en: str
    ids: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)                 # the kinds of place that offer it
    places: dict[str, str] = field(default_factory=dict)         # provider id -> its name in the catalog's rows
    bookable: bool = False                                       # some doctor does it, so it has times

    def name(self, language: str) -> str:
        return (self.name_ar if language == "ar" else self.name_en) or self.name_en or self.name_ar


def forms_of(term: str) -> list[str]:
    """The ways the catalog may write it: as said, then the other names of the same known procedure ("رسم قلب" / "ECG")."""
    said = tuple(key(term).split())
    known = [forms for forms in concept_terms("service").values() if said in forms]
    probe = probe_text(term)                                     # its most telling word; the rows must then hold every word of the term
    return list(dict.fromkeys([*term_variants(term), *([probe] if probe else []), *(" ".join(f) for forms in known for f in forms)]))[:8]


def _identity(row: Mapping[str, Any]) -> frozenset[str]:
    """The words of the name that say which service it is ("سونار المسالك البولية" and "سونار مسالك بولية" are one)."""
    name = str(row.get("service_name_ar") or row.get("service_name_en") or "")
    return frozenset(_stem(word) for word in normalize(name).split() if len(word) > 1 and word not in ("علي", "في", "the", "of"))


class Procedures:
    """Uses ``_service_rows`` and the executor of the search service."""

    async def procedures(self, term: str, *, provider_id: Any = None, sector_type: str | None = None, location: str | None = None,
                         doctors: bool = True) -> list[Procedure]:
        """The services of the catalog that ``term`` names, inside that place, sector and area."""
        scope = {name: value for name, value in (("sector_type", sector_type), ("location", location),
                                                 ("provider_id", str(provider_id) if provider_id is not None else None)) if value}
        forms = forms_of(term)
        found = await asyncio.gather(*(self._service_rows(query=form, limit=ROWS, **scope) for form in forms))
        probe = probe_text(term)
        wanted = [term_words(form) for form in forms if form != probe or term_words(term) == term_words(form)]
        services: dict[frozenset[str], Procedure] = {}
        for row in (row for rows in found for row in rows if isinstance(row, dict) and row.get("provider_id") and row.get("service_id")):
            if provider_id is not None and str(row["provider_id"]) != str(provider_id):
                raise RuntimeError("A service of another provider.")
            if not any(words and name_matches(row, words) for words in wanted):
                continue
            ar, en = (" ".join(str(row.get(name) or "").split()) for name in ("service_name_ar", "service_name_en"))
            one = services.setdefault(_identity(row), Procedure(ar, en))
            one.ids.add(str(row["service_id"]))
            one.names.update(n for n in (ar, en) if n)
            one.types.add(str(row.get("service_type") or "").strip().lower())
            one.kinds.add(str(row.get("org_type") or ""))
            one.places[str(row["provider_id"])] = str(row.get("provider_name") or "")
        for one in services.values():
            if doctors and one.kinds != {LAB}:
                one.bookable = bool(await self.doctors_doing(one, scope))
        logger.info("global_procedures found=%d bookable=%d", len(services), sum(p.bookable for p in services.values()))
        return sorted(services.values(), key=lambda p: (not p.bookable, -len(p.places), p.name_ar))

    async def rows_of_service(self, term: str, scope: Mapping[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        """The doctor rows of the service ``term`` names, however each place writes it."""
        rows, capped = await self._doctor_rows({"service_query": term, **scope})
        named = await self.procedures(term, provider_id=scope.get("provider_id"), sector_type=scope.get("sector_type"), location=scope.get("location"), doctors=False)
        exact = [p for p in named if key(term) in {key(n) for n in p.names}] or named
        found = {(row.get("doctor_id"), row.get("branch_id"), row.get("service_id")): row for row in rows if isinstance(row, dict)}
        for one in exact:
            found.update({(row["doctor_id"], row["branch_id"], row["service_id"]): row for row in await self.doctors_doing(one, scope)})
        ids = {service_id for one in exact for service_id in one.ids}
        return [row for row in found.values() if not ids or str(row.get("service_id")) in ids], capped

    async def doctors_doing(self, service: Procedure, scope: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The doctor rows of that service (the text search of the tool also returns services that only contain the words)."""
        names = sorted(service.names)[:6]
        found = await asyncio.gather(*(self._doctor_rows({"service_query": name, **scope}) for name in names))
        rows = {(row["doctor_id"], row["branch_id"], row["service_id"]): row for part, _ in found for row in part
                if isinstance(row, dict) and str(row.get("service_id")) in service.ids}
        return list(rows.values())
