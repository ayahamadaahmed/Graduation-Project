"""Patient instructions: what a patient is told, in Arabic or English, and what the doctor decides about it.

A set of patient instructions here is a DOCUMENT FOR A CLINICIAN TO DECIDE ON, made from an APPROVED care plan. Every line either is the doctor's own
sentence from that plan, unchanged (``wording = verbatim``), or is a plainer wording of it (``rewritten``) that the doctor must read and confirm,
or is something the doctor wrote in review (``clinician``). Nothing here invents a medication, a dose, a diagnosis or a treatment change, and
nothing sends anything to a patient: ``approved`` means "a clinician has read this and stands behind it", and only an approved set can be
retrieved in its released shape (and exported).

The schema enforces what must always be true, not only the service:

* a set starts as ``draft`` with exactly one event, the draft itself, written by the AI from the care plan;
* only a clinician (with a reference) can edit, approve, discard or withdraw it;
* a status other than ``draft`` always names the clinician who decided and when; ``draft`` never does;
* the history is a chain: every event starts from the status the one before it ended in;
* a line the AI reworded is never silently accepted: it ``needs_confirmation`` until the doctor confirms, rewords or removes it, and a set that
  still has such a line cannot be approved;
* a reworded line keeps every number of the original and adds no Latin-script word that is neither in the original nor an ordinary plain word
  (``instruction_text.fidelity_ok``); a planned medication can be removed, or reworded by the doctor within that same guard, and never added;
* an approved set has at least one line and none that still needs confirmation;
* ``discarded`` and ``withdrawn`` are final, and an approved set's lines are frozen: to change them, withdraw it and draft a new one.

These rules mirror the database constraints of ``pins.instruction`` and ``pins.instruction_event`` (078_pins_tables.sql).

What the document says is missing is part of the document: ``gaps`` lists, as short codes, what the care plan did not say (no follow-up, no
timing, no instructions, no medicines) and lines that are in another language than the document. They are shown to the doctor, and in the
released shape so the exported document can say so to the patient instead of staying silent.

Clinical text (line text, the original sentence, reasons) is PHI: it is kept out of ``repr`` and never put in an error message.
"""

from __future__ import annotations

from enum import Enum
from typing import Callable, List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .care_plan import MAX_ITEM_CHARS, MAX_ITEMS, SECTION_ORDER, CarePlanSection
from .instruction_text import fidelity_ok, mentions_timing, text_language
from .review import Author
from .types import Ref, utcnow

MAX_EVENT_REASON_CHARS = 1_000
MAX_EVENTS = 200
MAX_EDIT_ITEMS = 20


class InstructionLanguage(str, Enum):
    AR = "ar"
    EN = "en"


class InstructionStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    WITHDRAWN = "withdrawn"
    DISCARDED = "discarded"


class InstructionAction(str, Enum):
    DRAFTED = "drafted"
    EDITED = "edited"
    APPROVED = "approved"
    DISCARDED = "discarded"
    WITHDRAWN = "withdrawn"


class InstructionWording(str, Enum):
    VERBATIM = "verbatim"    # the doctor's own sentence from the approved care plan, unchanged
    REWRITTEN = "rewritten"  # a plainer wording written by the AI: shown beside the original and confirmed by the doctor
    CLINICIAN = "clinician"  # written or reworded by the doctor in review


# What a clinician may do from each status (EDITED keeps the status). Final statuses have nothing.
ALLOWED_ACTIONS = {
    InstructionStatus.DRAFT: frozenset({InstructionAction.EDITED, InstructionAction.APPROVED, InstructionAction.DISCARDED}),
    InstructionStatus.APPROVED: frozenset({InstructionAction.WITHDRAWN}),
    InstructionStatus.WITHDRAWN: frozenset(),
    InstructionStatus.DISCARDED: frozenset(),
}

_ACTION_STATUS = {
    InstructionAction.DRAFTED: InstructionStatus.DRAFT,
    InstructionAction.APPROVED: InstructionStatus.APPROVED,
    InstructionAction.DISCARDED: InstructionStatus.DISCARDED,
    InstructionAction.WITHDRAWN: InstructionStatus.WITHDRAWN,
}

REASON_REQUIRED = frozenset({InstructionAction.DISCARDED, InstructionAction.WITHDRAWN})
FINAL_STATUSES = frozenset({InstructionStatus.WITHDRAWN, InstructionStatus.DISCARDED})
APPROVED_FROM = frozenset({InstructionStatus.APPROVED, InstructionStatus.WITHDRAWN})

# A care plan has at most one set of instructions per language in these statuses at a time (also a database rule: a unique index).
LIVE_STATUSES = frozenset({InstructionStatus.DRAFT, InstructionStatus.APPROVED})

CONTENT_FIELDS = ("items",)

# Gap codes, in the order they are shown.
GAP_NO_FOLLOW_UP = "no_follow_up"
GAP_FOLLOW_UP_TIMING = "follow_up_timing_not_found"
GAP_NO_INSTRUCTIONS = "no_instructions"
GAP_NO_MEDICATIONS = "no_medications"
GAP_OTHER_LANGUAGE = "other_language_text"
GAP_CODES = (GAP_NO_FOLLOW_UP, GAP_FOLLOW_UP_TIMING, GAP_NO_INSTRUCTIONS, GAP_NO_MEDICATIONS, GAP_OTHER_LANGUAGE)


def resulting_status(action: InstructionAction, current: InstructionStatus) -> InstructionStatus:
    return current if action is InstructionAction.EDITED else _ACTION_STATUS[action]


def gaps_of(items: List["InstructionItem"], language: InstructionLanguage) -> List[str]:
    """What the lines leave out, as codes. The sections come from the care plan the doctor approved, so 'no follow-up' means the care plan has
    none, not that the AI dropped one. Medicine names written in Latin script inside an Arabic document are not counted as another language."""

    sections = {i.section for i in items}
    follow_ups = [i for i in items if i.section is CarePlanSection.FOLLOW_UP]
    gaps: List[str] = []

    if not follow_ups:
        gaps.append(GAP_NO_FOLLOW_UP)
    elif not any(mentions_timing(i.text) for i in follow_ups):
        gaps.append(GAP_FOLLOW_UP_TIMING)

    if CarePlanSection.INSTRUCTION not in sections:
        gaps.append(GAP_NO_INSTRUCTIONS)

    if CarePlanSection.MEDICATION not in sections:
        gaps.append(GAP_NO_MEDICATIONS)

    if any(i.section is not CarePlanSection.MEDICATION and text_language(i.text) not in (None, language.value) for i in items):
        gaps.append(GAP_OTHER_LANGUAGE)

    return gaps


class InstructionItem(DomainModel):
    """One line of the instructions. ``text`` is what the patient reads. ``source_text`` is the sentence of the approved care plan it comes from,
    kept so the doctor can read the two side by side (it is never part of the released shape)."""

    item_id: str = Field(min_length=1, max_length=64)
    section: CarePlanSection
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)
    wording: InstructionWording
    source_item_id: Optional[str] = Field(default=None, min_length=1, max_length=64)  # the care plan item it comes from, when there is one
    source_text: Optional[str] = Field(default=None, min_length=1, max_length=MAX_ITEM_CHARS, repr=False)
    needs_confirmation: bool = False  # an AI wording the doctor has not yet confirmed

    @field_validator("text", "source_text")
    @classmethod
    def _not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        if not v:
            raise ValueError("text is blank")

        return v

    @model_validator(mode="after")
    def _consistent(self) -> "InstructionItem":
        if (self.source_item_id is None) != (self.source_text is None):
            raise ValueError("a line names the care plan item and its sentence together, or neither")

        if self.wording is InstructionWording.VERBATIM:
            if self.source_text is None or self.text != self.source_text:
                raise ValueError("a verbatim line is the care plan's sentence, unchanged")

            if self.needs_confirmation:
                raise ValueError("a verbatim line needs no confirmation")

        elif self.wording is InstructionWording.REWRITTEN:
            if self.source_text is None or not fidelity_ok(self.source_text, self.text):
                raise ValueError("a reworded line keeps the numbers and the drug names of its original")

        else:
            if self.needs_confirmation:
                raise ValueError("a line the doctor wrote or reworded needs no confirmation")

        if self.section is CarePlanSection.MEDICATION:
            if self.source_text is None:
                raise ValueError("a medicine line can only come from the care plan")

            if not fidelity_ok(self.source_text, self.text):
                raise ValueError("a medicine line keeps the numbers and the drug names of its original")

        return self


class InstructionEvent(DomainModel):
    """Append-only history entry."""

    event_id: str = Field(min_length=1, max_length=64)
    action: InstructionAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[InstructionStatus] = None
    to_status: InstructionStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "InstructionEvent":
        if self.action is InstructionAction.DRAFTED:
            if self.from_status is not None or self.to_status is not InstructionStatus.DRAFT:
                raise ValueError("'drafted' starts the instructions as a draft, with no previous status")
        else:
            if self.actor.kind != "clinician":
                raise ValueError("only a clinician can perform this action")
            if self.from_status is None:
                raise ValueError("from_status is required")
            if self.action not in ALLOWED_ACTIONS[self.from_status]:
                raise ValueError("this action is not allowed from the previous status")
            if self.to_status is not resulting_status(self.action, self.from_status):
                raise ValueError("to_status does not match the action")
        if self.action in REASON_REQUIRED and not self.reason:
            raise ValueError("a reason is required for this action")
        return self


class PatientInstructions(DomainModel):
    """The instructions, in one language, made from one approved care plan, for one patient."""

    instruction_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    care_plan_id: str = Field(min_length=1, max_length=64)
    care_plan_revision: int = Field(ge=1)  # the revision of the care plan these were made from (an approved one)
    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    language: InstructionLanguage
    doctor_ref: Ref
    encounter_ref: Optional[Ref] = None

    status: InstructionStatus = InstructionStatus.DRAFT
    items: List[InstructionItem] = Field(default_factory=list, max_length=MAX_ITEMS)

    decided_by_ref: Optional[Ref] = None
    decided_at: Optional[AwareDatetime] = None

    events: List[InstructionEvent] = Field(min_length=1, max_length=MAX_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every state change (each appends one event): the compare-and-set value, and what the portal sends back as
        ``base_revision``."""

        return len(self.events)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def approval_blockers(self) -> List[str]:
        """Why a draft cannot be approved yet (empty for any other status). Short codes, never text."""

        if self.status is not InstructionStatus.DRAFT:
            return []

        blockers = []

        if not self.items:
            blockers.append("no_items")

        if any(i.needs_confirmation for i in self.items):
            blockers.append("needs_confirmation")

        return blockers

    @computed_field  # type: ignore[prop-decorator]
    @property
    def gaps(self) -> List[str]:
        """What the instructions leave out or leave unclear (codes, see ``gaps_of``)."""

        return gaps_of(self.items, self.language)

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "PatientInstructions":
        first = self.events[0]

        if first.action is not InstructionAction.DRAFTED or first.actor.kind != "ai":
            raise ValueError("the first event must be the AI's 'drafted'")

        previous = first
        for event in self.events[1:]:
            if event.action is InstructionAction.DRAFTED:
                raise ValueError("'drafted' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.status is InstructionStatus.DRAFT:
            if self.decided_by_ref is not None or self.decided_at is not None:
                raise ValueError("a draft has no decision")
        else:
            decisions = [e for e in self.events if e.action not in (InstructionAction.DRAFTED, InstructionAction.EDITED)]
            last = decisions[-1]
            if self.decided_by_ref != last.actor.ref or self.decided_at != last.at:
                raise ValueError("the decision does not match the last decision event")

        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("item ids must be distinct")

        if self.status in APPROVED_FROM and (not self.items or any(i.needs_confirmation for i in self.items)):
            raise ValueError("approved instructions have lines and none that still needs confirmation")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self

    def released(self) -> "ReleasedInstructions":
        """What may leave the review screens once the doctor has approved: the lines the patient reads, grouped in a fixed order, what is
        missing, and who approved and when. Never the events, the original sentences or the reasons. Only APPROVED instructions can be released."""

        if self.status is not InstructionStatus.APPROVED or self.decided_by_ref is None or self.decided_at is None:
            raise ValueError("only approved instructions can be released")

        order = {s: n for n, s in enumerate(SECTION_ORDER)}
        items = sorted(self.items, key=lambda i: order[i.section])  # stable: the care plan's order inside a section

        return ReleasedInstructions(
            instruction_id=self.instruction_id, tenant_id=self.tenant_id, patient_ref=self.patient_ref, care_plan_id=self.care_plan_id,
            note_id=self.note_id, note_version=self.note_version, language=self.language, approved_by_ref=self.decided_by_ref,
            approved_at=self.decided_at, revision=self.revision, items=[ReleasedInstructionItem(section=i.section, text=i.text) for i in items],
            gaps=self.gaps,
        )


class ReleasedInstructionItem(DomainModel):
    section: CarePlanSection
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)


class ReleasedInstructions(DomainModel):
    """Approved instructions as they may be shown beyond the review screens. They exist only for approved instructions."""

    instruction_id: str
    tenant_id: Ref
    patient_ref: Ref
    care_plan_id: str
    note_id: str
    note_version: int = Field(ge=1)
    language: InstructionLanguage
    approved_by_ref: Ref
    approved_at: AwareDatetime
    revision: int = Field(ge=1)
    items: List[ReleasedInstructionItem] = Field(min_length=1)
    gaps: List[str] = Field(default_factory=list)


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class DraftInstructionsRequest(DomainModel):
    language: InstructionLanguage


class InstructionDecisionRequest(DomainModel):
    """Approve, discard or withdraw. ``base_revision`` is the revision the doctor was looking at: a decision is only taken on exactly what was
    reviewed."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)


class NewInstructionItem(DomainModel):
    section: CarePlanSection
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text is blank")
        return v

    @model_validator(mode="after")
    def _not_a_medication(self) -> "NewInstructionItem":
        if self.section is CarePlanSection.MEDICATION:
            raise ValueError("a medicine cannot be added to patient instructions: it must come from the approved care plan")
        return self


class ChangeInstructionItem(DomainModel):
    item_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text is blank")
        return v


class EditInstructionsRequest(DomainModel):
    """Change a draft: remove lines, reword lines, add lines the doctor writes, confirm AI wordings. A medicine line can be removed or reworded
    (keeping its numbers and drug names) but not added. The care plan, the patient and the language cannot be edited."""

    base_revision: int = Field(ge=1)
    remove_item_ids: List[str] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    change_items: List[ChangeInstructionItem] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    add_items: List[NewInstructionItem] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    confirm_item_ids: List[str] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    note: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)  # why it was changed (kept in the history)

    @model_validator(mode="after")
    def _something_changes(self) -> "EditInstructionsRequest":
        if not (self.remove_item_ids or self.change_items or self.add_items or self.confirm_item_ids):
            raise ValueError("an edit must change at least one thing")

        touched = [*self.remove_item_ids, *(c.item_id for c in self.change_items), *self.confirm_item_ids]

        if len(touched) != len(set(touched)):
            raise ValueError("a line can be touched once per edit")

        return self


class InstructionEditError(ValueError):
    """An edit that cannot be applied. The message is a short code, never text from the instructions."""


def apply_edit(items: List[InstructionItem], request: EditInstructionsRequest, new_item_id: Callable[[int], str]) -> List[InstructionItem]:
    """The lines after the edit. Raises ``InstructionEditError`` (code only) when the edit names a line that is not there, rewords a medicine
    line so that a number or a drug name changes, confirms a line that needs no confirmation, changes nothing, or would leave more than MAX_ITEMS."""

    by_id = {i.item_id: i for i in items}
    removed = set(request.remove_item_ids)
    changes = {c.item_id: c.text for c in request.change_items}
    confirmed = set(request.confirm_item_ids)

    if not (removed | set(changes) | confirmed) <= set(by_id):
        raise InstructionEditError("unknown_item")

    for item_id, text in changes.items():
        item = by_id[item_id]

        if item.section is CarePlanSection.MEDICATION and (item.source_text is None or not fidelity_ok(item.source_text, text)):
            raise InstructionEditError("medication_changed")

    if any(not by_id[i].needs_confirmation for i in confirmed):
        raise InstructionEditError("nothing_to_confirm")

    if any(by_id[i].text == text for i, text in changes.items()):
        raise InstructionEditError("no_change")

    out: List[InstructionItem] = []

    for item in items:
        if item.item_id in removed:
            continue

        if item.item_id in changes:
            item = item.model_copy(update={"text": changes[item.item_id], "wording": InstructionWording.CLINICIAN, "needs_confirmation": False})
        elif item.item_id in confirmed:
            item = item.model_copy(update={"needs_confirmation": False})

        out.append(item)

    for position, new in enumerate(request.add_items):
        out.append(InstructionItem(item_id=new_item_id(position), section=new.section, text=new.text, wording=InstructionWording.CLINICIAN))

    if len(out) > MAX_ITEMS:
        raise InstructionEditError("too_many_items")

    try:
        return [InstructionItem.model_validate(i.model_dump()) for i in out]
    except ValueError:
        raise InstructionEditError("invalid_item") from None


def edit_summary(request: EditInstructionsRequest) -> str:
    """The part of the history reason that says what kind of edit it was: counts only, no text."""

    parts = [
        (len(request.add_items), "added"), (len(request.remove_item_ids), "removed"), (len(request.change_items), "reworded"),
        (len(request.confirm_item_ids), "confirmed"),
    ]

    return "lines " + ", ".join(f"{name} {n}" for n, name in parts if n)
