"""Specialty templates applied to the doctor's own notes: list the templates, read one, lay a note out by one.

* **Read only.** Nothing here writes to a note, a template or a database, sends anything, or calls a model. A template changes how a note is laid
  out and what the doctor is reminded to document; it never adds, changes or completes a statement. A field with no statements is reported as
  not documented, never as normal.
* **Reviewed templates only, unless told otherwise.** A template that no clinician has reviewed is not offered (it behaves as if it did not exist)
  unless the service was made with ``allow_unreviewed=True`` (a demonstration or a test). Every answer says whether its template is reviewed.
* **Permission ``templates:view``**, then the same ownership rules as every other agent: another tenant's note looks like a note that does not
  exist, and another doctor's note is refused.
* **No consent purpose.** The view is computed on the doctor's own screen from the note the doctor already sees; it creates no new record and
  sends nothing, so there is nothing for a patient to consent to. If a future version stored or sent the result, that would change.

Error messages never contain note text.
"""

from __future__ import annotations

import re

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.review import NoteDraft, ReviewerContext
from medscribe.domain.specialty_template import (
    SOAP_FIELDS,
    SPECIALTY_PATTERN,
    SoapSection,
    SpecialtyTemplate,
    TemplateFieldView,
    TemplateSectionView,
    TemplateSummary,
    TemplateView,
    default_label,
)
from medscribe.domain.types import PERM_TEMPLATES_VIEW
from medscribe.ports.note_repository import NoteRepository
from medscribe.ports.specialty_templates import SpecialtyTemplateSource

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_TEMPLATE_NOT_FOUND = "Template not found."
_SPECIALTY = re.compile(SPECIALTY_PATTERN)


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


class SpecialtyTemplateService:

    def __init__(self, source: SpecialtyTemplateSource, notes: NoteRepository, *, allow_unreviewed: bool = False) -> None:
        self._source = source
        self._notes = notes
        self._allow_unreviewed = allow_unreviewed
        self._templates = {t.specialty: t for t in source.all()}      # read once, now: a source that is broken fails at start-up, not at a doctor's desk

    # --- helpers ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext) -> None:
        if not isinstance(ctx, ReviewerContext) or PERM_TEMPLATES_VIEW not in ctx.permissions:
            raise _denied()

    def _offered(self) -> list[SpecialtyTemplate]:
        return sorted((t for t in self._templates.values() if t.is_reviewed or self._allow_unreviewed), key=lambda t: t.specialty)

    def _template(self, specialty: str) -> SpecialtyTemplate:
        if not isinstance(specialty, str) or not _SPECIALTY.match(specialty):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A specialty code is lower-case letters, digits and underscores.")

        found = self._templates.get(specialty)

        if found is None or not (found.is_reviewed or self._allow_unreviewed):
            raise WorkflowError(ErrorCode.NOT_FOUND, _TEMPLATE_NOT_FOUND)

        return found

    async def _load_note(self, ctx: ReviewerContext, note_id: str) -> NoteDraft:
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return record.draft

    # --- the templates ---------------------------------------------------------------------------------------------------

    def list_templates(self, ctx: ReviewerContext) -> list[TemplateSummary]:
        self._authorize(ctx)

        return [t.summary() for t in self._offered()]

    def get_template(self, ctx: ReviewerContext, specialty: str) -> SpecialtyTemplate:
        self._authorize(ctx)

        return self._template(specialty)

    # --- a note laid out by a template -----------------------------------------------------------------------------------

    async def view(self, ctx: ReviewerContext, note_id: str, specialty: str) -> TemplateView:
        """The doctor's own note laid out by the template: for every SOAP field, how many statements it holds. The template's fields come first,
        in its order, then the fields it does not mention (still part of the note), in the note's order."""

        self._authorize(ctx)
        draft = await self._load_note(ctx, note_id)
        template = self._template(specialty)
        soap = draft.current_version.soap
        by_ref = {f.ref: f for f in template.fields}
        sections: list[TemplateSectionView] = []
        expected_missing: list[str] = []
        expected_documented = 0

        for section in SoapSection:
            content = getattr(soap, section.value)
            listed = [f.field for f in template.fields if f.section is section]
            ordered = listed + [f for f in SOAP_FIELDS[section.value] if f not in listed]
            views = []

            for name in ordered:
                spec = by_ref.get(f"{section.value}.{name}")
                count = len(content.items_in(name))
                documented = count > 0

                if spec is not None and spec.expected:
                    if documented:
                        expected_documented += 1
                    else:
                        expected_missing.append(f"{section.value}.{name}")

                views.append(TemplateFieldView(
                    field=name,
                    label_en=spec.label_en if spec else default_label(name),
                    label_ar=spec.label_ar if spec else None,
                    in_template=spec is not None,
                    expected=bool(spec and spec.expected),
                    item_count=count,
                    documented=documented,
                    prompts=list(spec.prompts) if spec else [],
                ))

            sections.append(TemplateSectionView(section=section, fields=views))

        return TemplateView(
            note_id=draft.note_id, note_version=draft.current_version.version, note_status=draft.status.value, specialty=template.specialty,
            template_version=template.version, template_sha256=template.content_sha256, review_status=template.review.status, sections=sections,
            expected_total=len(template.expected_refs), expected_documented=expected_documented, expected_missing=expected_missing,
        )
