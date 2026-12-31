"""Where specialty templates come from. A source returns every template it holds, already validated; it never changes one and never sees a note."""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.specialty_template import SpecialtyTemplate


class SpecialtyTemplateSource(Protocol):

    def all(self) -> list[SpecialtyTemplate]:
        """Every template, one per specialty. Raises if any of them is invalid: a source never offers part of its content."""
        ...
