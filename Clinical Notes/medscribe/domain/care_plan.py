"""Care plan contracts: what a care-plan draft says, and what the doctor decides about it.

A care plan here is a DOCUMENT FOR A CLINICIAN TO DECIDE ON, built from what the doctor already stated in an APPROVED note: the follow-up,
the investigations to monitor, the treatment-plan instructions and the planned medications, each copied word for word. Nothing in this module
(or anywhere in the care-plan code) invents a medication, a dose, a diagnosis or a treatment change, sends anything to a patient, or books
anything. ``approved`` means "a clinician has read this and stands behind it": only an approved plan can be retrieved as the released plan.
The schema enforces what must always be true, not only the service:

* a plan starts as ``draft`` with exactly one event, the draft itself, written by the AI from the note;
* only a clinician (with a reference) can edit, approve, discard or withdraw it;
* a status other than ``draft`` always names the clinician who decided and when; ``draft`` never does;
* the history is a chain: every event starts from the status the one before it ended in;
* a planned medication can only be one the note documents: it can be removed, never added and never reworded (to change a medication,
  change and approve the note);
* a plan that is approved, or was withdrawn after approval, has at least one item and no item that still needs the doctor's confirmation;
* ``discarded`` and ``withdrawn`` are final, and an approved plan's items are frozen: to change an approved plan, withdraw it and draft a
  new one.

These rules mirror the database constraints of ``cp.care_plan`` and ``cp.care_plan_event`` (075_cp_tables.sql), so a state that the domain
accepts is one the database accepts, and a row read back that breaks them is refused.

Clinical text (item text, quotes, context, reasons) is PHI: it is kept out of ``repr`` and never put in an error message.
"""

from __future__ import annotations

from enum import Enum
from typing import Callable, List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .review import Author
from .types import MAX_QUOTE_CHARS, MAX_STATEMENT_CHARS, Ref, utcnow

MAX_ITEMS = 40
MAX_ITEM_CHARS = MAX_STATEMENT_CHARS  # a note statement can be this long, so an item copied from the note always fits (it is never cut)
MAX_QUOTES = 3
MAX_CONTEXT_ITEMS = 20
MAX_CONTEXT_CHARS = 500
MAX_EVENT_REASON_CHARS = 1_000
MAX_EVENTS = 200
MAX_EDIT_ITEMS = 20


class CarePlanSection(str, Enum):
    FOLLOW_UP = "follow_up"    # from plan.follow_up
    MONITORING = "monitoring"  # from plan.investigations
    INSTRUCTION = "instruction"  # from plan.treatment_plan
    MEDICATION = "medication"  # from plan.medications (planned medication, as the note documents it)


SECTION_ORDER = (CarePlanSection.FOLLOW_UP, CarePlanSection.MONITORING, CarePlanSection.INSTRUCTION, CarePlanSection.MEDICATION)


class CarePlanStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    WITHDRAWN = "withdrawn"
    DISCARDED = "discarded"


class CarePlanAction(str, Enum):
    DRAFTED = "drafted"
    EDITED = "edited"
    APPROVED = "approved"
    DISCARDED = "discarded"
    WITHDRAWN = "withdrawn"


class CarePlanItemSource(str, Enum):
    AI = "ai"                # copied from the note by the drafter
    CLINICIAN = "clinician"  # added or reworded by the doctor


_ACTION_STATUS = {
    CarePlanAction.DRAFTED: CarePlanStatus.DRAFT,
    CarePlanAction.APPROVED: CarePlanStatus.APPROVED,
    CarePlanAction.DISCARDED: CarePlanStatus.DISCARDED,
    CarePlanAction.WITHDRAWN: CarePlanStatus.WITHDRAWN,
}

# What a clinician may do from each status (EDITED keeps the status). Final statuses have nothing.
ALLOWED_ACTIONS = {
    CarePlanStatus.DRAFT: frozenset({CarePlanAction.EDITED, CarePlanAction.APPROVED, CarePlanAction.DISCARDED}),
    CarePlanStatus.APPROVED: frozenset({CarePlanAction.WITHDRAWN}),
    CarePlanStatus.WITHDRAWN: frozenset(),
    CarePlanStatus.DISCARDED: frozenset(),
}

# Actions that must say why: dropping a draft, and taking back something already approved.
REASON_REQUIRED = frozenset({CarePlanAction.DISCARDED, CarePlanAction.WITHDRAWN})

FINAL_STATUSES = frozenset({CarePlanStatus.WITHDRAWN, CarePlanStatus.DISCARDED})

# Statuses that have been approved at some point: they have items, and no item that still needs confirmation.
APPROVED_FROM = frozenset({CarePlanStatus.APPROVED, CarePlanStatus.WITHDRAWN})

# A note has at most one plan in these statuses at a time (also a database rule: a unique index).
LIVE_STATUSES = frozenset({CarePlanStatus.DRAFT, CarePlanStatus.APPROVED})

# The field a clinician edits while the plan is a draft; after approval it is frozen.
CONTENT_FIELDS = ("items",)


def resulting_status(action: CarePlanAction, current: CarePlanStatus) -> CarePlanStatus:
    """The status after ``action`` taken in ``current`` (an edit keeps it)."""

    return current if action is CarePlanAction.EDITED else _ACTION_STATUS[action]


class CarePlanContextItem(DomainModel):
    """One statement of the approved note, copied word for word: the clinical context the plan is read with (diagnoses, allergies, current
    medications). Never written by a model, and never an instruction."""

    item_id: str = Field(min_length=1, max_length=64)
    field: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")
    text: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS, repr=False)
    uncertain: bool = False


class CarePlanItem(DomainModel):
    """One line of the plan. ``text`` is the doctor's own words from the note (``source = ai`` means only that the drafter copied it) or what
    the doctor wrote or reworded in review (``source = clinician``)."""

    item_id: str = Field(min_length=1, max_length=64)
    section: CarePlanSection
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)
    source: CarePlanItemSource
    source_item_id: Optional[str] = Field(default=None, min_length=1, max_length=64)  # the note item it was copied from, when there is one
    needs_confirmation: bool = False  # the note flags the source statement as uncertain: the doctor must confirm or reword it
    quotes: List[str] = Field(default_factory=list, max_length=MAX_QUOTES, repr=False)  # the source item's transcript evidence

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text is blank")
        return v

    @field_validator("quotes")
    @classmethod
    def _quotes_ok(cls, v: List[str]) -> List[str]:
        if any(not q.strip() or len(q) > MAX_QUOTE_CHARS for q in v):
            raise ValueError("a quote is blank or too long")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> "CarePlanItem":
        if self.source is CarePlanItemSource.AI and self.source_item_id is None:
            raise ValueError("an item copied from the note names the note item it came from")
        if self.section is CarePlanSection.MEDICATION and (self.source is not CarePlanItemSource.AI):
            raise ValueError("a planned medication can only be one the note documents")
        if self.needs_confirmation and self.source is not CarePlanItemSource.AI:
            raise ValueError("an item the doctor wrote or reworded needs no confirmation")
        return self


class CarePlanEvent(DomainModel):
    """Append-only history entry of a care plan."""

    event_id: str = Field(min_length=1, max_length=64)
    action: CarePlanAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[CarePlanStatus] = None
    to_status: CarePlanStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "CarePlanEvent":
        if self.action is CarePlanAction.DRAFTED:
            if self.from_status is not None or self.to_status is not CarePlanStatus.DRAFT:
                raise ValueError("'drafted' starts a care plan as a draft, with no previous status")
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


class CarePlan(DomainModel):
    """The care plan of one approved note (one version of it) for one patient."""

    care_plan_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    doctor_ref: Ref                                   # the doctor of the note, who reviews and approves the plan
    encounter_ref: Optional[Ref] = None

    status: CarePlanStatus = CarePlanStatus.DRAFT
    items: List[CarePlanItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    context: List[CarePlanContextItem] = Field(default_factory=list, max_length=MAX_CONTEXT_ITEMS)

    decided_by_ref: Optional[Ref] = None
    decided_at: Optional[AwareDatetime] = None

    events: List[CarePlanEvent] = Field(min_length=1, max_length=MAX_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every state change (each appends one event). The compare-and-set value, and the value the portal sends back as
        ``base_revision``."""

        return len(self.events)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def approval_blockers(self) -> List[str]:
        """Why a draft cannot be approved yet (empty for any other status). Short codes, never text."""

        if self.status is not CarePlanStatus.DRAFT:
            return []

        blockers = []

        if not self.items:
            blockers.append("no_items")

        if any(i.needs_confirmation for i in self.items):
            blockers.append("needs_confirmation")

        return blockers

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "CarePlan":
        first = self.events[0]

        if first.action is not CarePlanAction.DRAFTED or first.actor.kind != "ai":
            raise ValueError("the first event must be the AI's 'drafted'")

        previous = first
        for event in self.events[1:]:
            if event.action is CarePlanAction.DRAFTED:
                raise ValueError("'drafted' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.status is CarePlanStatus.DRAFT:
            if self.decided_by_ref is not None or self.decided_at is not None:
                raise ValueError("a draft has no decision")
        else:
            decisions = [e for e in self.events if e.action not in (CarePlanAction.DRAFTED, CarePlanAction.EDITED)]
            last = decisions[-1]
            if self.decided_by_ref != last.actor.ref or self.decided_at != last.at:
                raise ValueError("the decision does not match the last decision event")

        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("item ids must be distinct")

        if len({c.item_id for c in self.context}) != len(self.context):
            raise ValueError("context items must be distinct")

        if self.status in APPROVED_FROM and (not self.items or any(i.needs_confirmation for i in self.items)):
            raise ValueError("an approved plan has items and none that still needs confirmation")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self

    def released(self) -> "ReleasedCarePlan":
        """What may leave the clinic's own review screens once the doctor has approved: the items, grouped in a fixed order, and who approved
        and when. Never the events, quotes, context or reasons. Only an APPROVED plan can be released."""

        if self.status is not CarePlanStatus.APPROVED or self.decided_by_ref is None or self.decided_at is None:
            raise ValueError("only an approved care plan can be released")

        order = {s: n for n, s in enumerate(SECTION_ORDER)}
        items = sorted(self.items, key=lambda i: order[i.section])  # stable: the note's order inside a section

        return ReleasedCarePlan(
            care_plan_id=self.care_plan_id, tenant_id=self.tenant_id, patient_ref=self.patient_ref, note_id=self.note_id,
            note_version=self.note_version, approved_by_ref=self.decided_by_ref, approved_at=self.decided_at, revision=self.revision,
            items=[ReleasedItem(section=i.section, text=i.text) for i in items],
        )


class ReleasedItem(DomainModel):
    section: CarePlanSection
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)


class ReleasedCarePlan(DomainModel):
    """The approved plan as it may be shown beyond the review screens. It exists only for an approved plan."""

    care_plan_id: str
    tenant_id: Ref
    patient_ref: Ref
    note_id: str
    note_version: int = Field(ge=1)
    approved_by_ref: Ref
    approved_at: AwareDatetime
    revision: int = Field(ge=1)
    items: List[ReleasedItem] = Field(min_length=1)


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class CarePlanDecisionRequest(DomainModel):
    """Approve, discard or withdraw. ``base_revision`` is the revision the doctor was looking at: a decision is only taken on exactly what was
    reviewed."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)


class NewCarePlanItem(DomainModel):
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
    def _not_a_medication(self) -> "NewCarePlanItem":
        if self.section is CarePlanSection.MEDICATION:
            raise ValueError("a medication cannot be added to a care plan: it must come from the note")
        return self


class ChangeCarePlanItem(DomainModel):
    item_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=MAX_ITEM_CHARS, repr=False)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text is blank")
        return v


class EditCarePlanRequest(DomainModel):
    """Change a draft: remove items, reword items, add items the doctor writes, confirm items the note flagged as uncertain. Planned medications
    can be removed but not reworded or added. The note, the patient and the context cannot be edited."""

    base_revision: int = Field(ge=1)
    remove_item_ids: List[str] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    change_items: List[ChangeCarePlanItem] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    add_items: List[NewCarePlanItem] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    confirm_item_ids: List[str] = Field(default_factory=list, max_length=MAX_EDIT_ITEMS)
    note: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)  # why it was changed (kept in the history)

    @model_validator(mode="after")
    def _something_changes(self) -> "EditCarePlanRequest":
        if not (self.remove_item_ids or self.change_items or self.add_items or self.confirm_item_ids):
            raise ValueError("an edit must change at least one thing")

        touched = [*self.remove_item_ids, *(c.item_id for c in self.change_items), *self.confirm_item_ids]

        if len(touched) != len(set(touched)):
            raise ValueError("an item can be touched once per edit")

        return self


class CarePlanEditError(ValueError):
    """An edit that cannot be applied. The message is a short code, never text from the plan."""


def apply_edit(items: List[CarePlanItem], request: EditCarePlanRequest, new_item_id: Callable[[int], str]) -> List[CarePlanItem]:
    """The items after the edit. Raises ``CarePlanEditError`` (code only) when the edit names an item that is not there, rewords a planned
    medication, confirms an item that needs no confirmation, changes nothing, or would leave more than MAX_ITEMS."""

    by_id = {i.item_id: i for i in items}
    removed = set(request.remove_item_ids)
    changes = {c.item_id: c.text for c in request.change_items}
    confirmed = set(request.confirm_item_ids)

    if not (removed | set(changes) | confirmed) <= set(by_id):
        raise CarePlanEditError("unknown_item")

    if any(by_id[i].section is CarePlanSection.MEDICATION for i in changes):
        raise CarePlanEditError("medication_locked")

    if any(not by_id[i].needs_confirmation for i in confirmed):
        raise CarePlanEditError("nothing_to_confirm")

    if any(by_id[i].text == text for i, text in changes.items()):
        raise CarePlanEditError("no_change")

    out: List[CarePlanItem] = []

    for item in items:
        if item.item_id in removed:
            continue

        if item.item_id in changes:
            item = item.model_copy(update={"text": changes[item.item_id], "source": CarePlanItemSource.CLINICIAN, "needs_confirmation": False})
        elif item.item_id in confirmed:
            item = item.model_copy(update={"needs_confirmation": False})

        out.append(item)

    for position, new in enumerate(request.add_items):
        out.append(CarePlanItem(item_id=new_item_id(position), section=new.section, text=new.text, source=CarePlanItemSource.CLINICIAN))

    if len(out) > MAX_ITEMS:
        raise CarePlanEditError("too_many_items")

    return [CarePlanItem.model_validate(i.model_dump()) for i in out]


def edit_summary(request: EditCarePlanRequest) -> str:
    """The part of the history reason that says what kind of edit it was: counts only, no text."""

    parts = [
        (len(request.add_items), "added"), (len(request.remove_item_ids), "removed"), (len(request.change_items), "reworded"),
        (len(request.confirm_item_ids), "confirmed"),
    ]

    return "items " + ", ".join(f"{name} {n}" for n, name in parts if n)
