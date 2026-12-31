"""Coding-suggestion contracts: which codes of a licensed reference might describe the diagnoses of an approved note, and what the doctor decides.

THIS IS A SUGGESTION LIST FOR A CLINICIAN TO DECIDE ON. For each diagnosis the doctor wrote in an APPROVED note, the list holds up to five codes
from the active, imported reference whose description shares words with the diagnosis (``coding_text``: plain word overlap, no model). Nothing
in this module (or anywhere in the coding code) assigns a final code, chooses between candidates, invents a code, bills, or sends anything
anywhere. A code only becomes the note's code when a clinician selects it and confirms the list; only a CONFIRMED list can be retrieved as the
confirmed codes. The schema enforces what must always be true, not only the service:

* a list starts as ``draft`` with exactly one event, the draft itself, written by the AI from the note;
* only a clinician (with a reference) can edit, confirm, discard or withdraw it;
* a status other than ``draft`` always names the clinician who decided and when; ``draft`` never does;
* the history is a chain: every event starts from the status the one before it ended in;
* a selected code is one of the entry's candidates: either suggested from the reference or looked up in the SAME pinned reference version at the
  clinician's request (``origin = clinician``); a code that is not in the pinned reference cannot be selected;
* a list that is confirmed, or was withdrawn after being confirmed, has at least one entry and no entry that is still undecided; an entry is
  decided when the doctor selected one to three of its codes or said that it has no code;
* ``discarded`` and ``withdrawn`` are final, and a confirmed list's entries are frozen: to change a confirmed list, withdraw it and draft a new one.

These rules mirror the database constraints of ``cod.suggestion_set`` and ``cod.suggestion_event`` (081_cod_tables.sql), so a state that the
domain accepts is one the database accepts, and a row read back that breaks them is refused.

Clinical text (diagnosis text, quotes, reasons) is PHI: it is kept out of ``repr`` and never put in an error message. Codes and code descriptions
come from the reference, not from the patient.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import List, Mapping, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .review import Author
from .types import MAX_QUOTE_CHARS, MAX_STATEMENT_CHARS, Ref, utcnow

MAX_ENTRIES = 20
MAX_SUGGESTED = 5     # codes the matcher proposes for one diagnosis
MAX_CANDIDATES = 8    # suggested codes plus codes the clinician looked up
MAX_SELECTED = 3      # codes the clinician selects for one diagnosis
MAX_QUOTES = 3
MAX_TERMS = 8
MAX_DIAGNOSIS_CHARS = MAX_STATEMENT_CHARS  # a note statement can be this long, so a diagnosis copied from the note always fits (it is never cut)
MAX_DESCRIPTION_CHARS = 400
MAX_EVENT_REASON_CHARS = 1_000
MAX_EVENTS = 200
MAX_EDIT_ENTRIES = MAX_ENTRIES

CODE_PATTERN = r"^[A-Z0-9][A-Z0-9.\-]{0,15}$"
_CODE = re.compile(CODE_PATTERN)
_REFERENCE_TEXT = r"^[A-Za-z0-9][A-Za-z0-9 ._\-/]{0,63}$"


def normalise_code(code: str) -> str:
    """A code as the reference spells it: trimmed and upper case. Raises ValueError when it is not shaped like a code."""

    if not isinstance(code, str):
        raise ValueError("a code is text")

    code = code.strip().upper()

    if not _CODE.match(code):
        raise ValueError("not a valid code")

    return code


class CodingStatus(str, Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    WITHDRAWN = "withdrawn"
    DISCARDED = "discarded"


class CodingAction(str, Enum):
    DRAFTED = "drafted"
    EDITED = "edited"
    CONFIRMED = "confirmed"
    DISCARDED = "discarded"
    WITHDRAWN = "withdrawn"


class CandidateStrength(str, Enum):
    """How much of the diagnosis's wording a code's description contains. NOT a clinical confidence."""

    EXACT = "exact"
    STRONG = "strong"
    PARTIAL = "partial"
    CLINICIAN = "clinician"  # looked up by the clinician, not suggested


class CandidateOrigin(str, Enum):
    AI = "ai"                # proposed by the matcher
    CLINICIAN = "clinician"  # looked up and added by the doctor


class EntryDecisionKind(str, Enum):
    PENDING = "pending"    # nobody has decided this diagnosis yet
    SELECTED = "selected"  # the clinician chose one to three codes
    NO_CODE = "no_code"    # the clinician decided that no code fits


_ACTION_STATUS = {
    CodingAction.DRAFTED: CodingStatus.DRAFT,
    CodingAction.CONFIRMED: CodingStatus.CONFIRMED,
    CodingAction.DISCARDED: CodingStatus.DISCARDED,
    CodingAction.WITHDRAWN: CodingStatus.WITHDRAWN,
}

# What a clinician may do from each status (EDITED keeps the status). Final statuses have nothing.
ALLOWED_ACTIONS = {
    CodingStatus.DRAFT: frozenset({CodingAction.EDITED, CodingAction.CONFIRMED, CodingAction.DISCARDED}),
    CodingStatus.CONFIRMED: frozenset({CodingAction.WITHDRAWN}),
    CodingStatus.WITHDRAWN: frozenset(),
    CodingStatus.DISCARDED: frozenset(),
}

# Actions that must say why: dropping a draft, and taking back something already confirmed.
REASON_REQUIRED = frozenset({CodingAction.DISCARDED, CodingAction.WITHDRAWN})

FINAL_STATUSES = frozenset({CodingStatus.WITHDRAWN, CodingStatus.DISCARDED})

# Statuses that have been confirmed at some point: they have entries, and none that is undecided.
CONFIRMED_FROM = frozenset({CodingStatus.CONFIRMED, CodingStatus.WITHDRAWN})

# A note has at most one list in these statuses at a time (also a database rule: a unique index).
LIVE_STATUSES = frozenset({CodingStatus.DRAFT, CodingStatus.CONFIRMED})

# The field a clinician edits while the list is a draft; after confirmation it is frozen.
CONTENT_FIELDS = ("entries",)


def resulting_status(action: CodingAction, current: CodingStatus) -> CodingStatus:
    """The status after ``action`` taken in ``current`` (an edit keeps it)."""

    return current if action is CodingAction.EDITED else _ACTION_STATUS[action]


class CodingReferenceVersion(DomainModel):
    """One imported edition of a code reference. Which one is ACTIVE is decided by a person (``scripts/load_coding_reference.py``), not by the
    agent. The licence under which the content was supplied is acknowledged at import time and recorded with the version."""

    version_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-.:]+$")
    system: str = Field(pattern=_REFERENCE_TEXT)    # for example "ICD-10"
    edition: str = Field(pattern=_REFERENCE_TEXT)   # for example the year or the national edition
    title: str = Field(min_length=1, max_length=200)
    entry_count: int = Field(ge=1)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    activated_at: Optional[AwareDatetime] = None


class CodingReferenceCode(DomainModel):
    """One code of a reference version, as imported."""

    code: str = Field(pattern=CODE_PATTERN)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    description_ar: Optional[str] = Field(default=None, min_length=1, max_length=MAX_DESCRIPTION_CHARS)


class CodingSearchHit(DomainModel):
    """One code found by a word search of the active reference (not tied to any note or patient)."""

    code: str = Field(pattern=CODE_PATTERN)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    description_ar: Optional[str] = Field(default=None, min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    strength: CandidateStrength
    matched_terms: List[str] = Field(default_factory=list, max_length=MAX_TERMS)


class CodeCandidate(DomainModel):
    """A code the doctor may select for a diagnosis. The description is the reference's own text."""

    code: str = Field(pattern=CODE_PATTERN)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    description_ar: Optional[str] = Field(default=None, min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    strength: CandidateStrength
    origin: CandidateOrigin
    matched_terms: List[str] = Field(default_factory=list, max_length=MAX_TERMS, repr=False)  # the diagnosis's words found in the description

    @field_validator("matched_terms")
    @classmethod
    def _terms_ok(cls, v: List[str]) -> List[str]:
        if any(not t.strip() or len(t) > 40 for t in v):
            raise ValueError("a matched term is blank or too long")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> "CodeCandidate":
        looked_up = self.origin is CandidateOrigin.CLINICIAN

        if looked_up != (self.strength is CandidateStrength.CLINICIAN):
            raise ValueError("a code the clinician looked up has strength 'clinician', and nothing else does")

        if looked_up and self.matched_terms:
            raise ValueError("a code the clinician looked up has no matched terms")

        return self


class CodingEntry(DomainModel):
    """One diagnosis of the note and the codes that might describe it. ``diagnosis_text`` is the doctor's own statement, copied from the note
    (whitespace tidied, nothing cut)."""

    entry_id: str = Field(min_length=1, max_length=64)
    source_item_id: str = Field(min_length=1, max_length=64)  # the note item it was copied from
    diagnosis_text: str = Field(min_length=1, max_length=MAX_DIAGNOSIS_CHARS, repr=False)
    uncertain: bool = False  # the note flags the diagnosis as uncertain: shown to the doctor, who decides
    quotes: List[str] = Field(default_factory=list, max_length=MAX_QUOTES, repr=False)  # the source item's transcript evidence
    candidates: List[CodeCandidate] = Field(default_factory=list, max_length=MAX_CANDIDATES)
    decision: EntryDecisionKind = EntryDecisionKind.PENDING
    selected_codes: List[str] = Field(default_factory=list, max_length=MAX_SELECTED)

    @field_validator("diagnosis_text")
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
    def _consistent(self) -> "CodingEntry":
        codes = [c.code for c in self.candidates]

        if len(set(codes)) != len(codes):
            raise ValueError("candidate codes must be distinct")

        if sum(1 for c in self.candidates if c.origin is CandidateOrigin.AI) > MAX_SUGGESTED:
            raise ValueError("too many suggested codes")

        if len(set(self.selected_codes)) != len(self.selected_codes):
            raise ValueError("selected codes must be distinct")

        if not set(self.selected_codes) <= set(codes):
            raise ValueError("a selected code must be one of the entry's candidates")

        if self.decision is EntryDecisionKind.SELECTED and not self.selected_codes:
            raise ValueError("a selected entry names at least one code")

        if self.decision is not EntryDecisionKind.SELECTED and self.selected_codes:
            raise ValueError("only a selected entry has selected codes")

        return self

    @property
    def decided(self) -> bool:
        return self.decision is not EntryDecisionKind.PENDING


class CodingEvent(DomainModel):
    """Append-only history entry of a list of coding suggestions."""

    event_id: str = Field(min_length=1, max_length=64)
    action: CodingAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[CodingStatus] = None
    to_status: CodingStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "CodingEvent":
        if self.action is CodingAction.DRAFTED:
            if self.from_status is not None or self.to_status is not CodingStatus.DRAFT:
                raise ValueError("'drafted' starts a list as a draft, with no previous status")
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


class CodingSuggestions(DomainModel):
    """The coding suggestions of one approved note (one version of it) for one patient, against one pinned version of the code reference."""

    set_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    doctor_ref: Ref                                   # the doctor of the note, who reviews and confirms the codes
    encounter_ref: Optional[Ref] = None

    reference_version_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-.:]+$")  # the imported edition the codes come from
    reference_system: str = Field(pattern=_REFERENCE_TEXT)
    reference_edition: str = Field(pattern=_REFERENCE_TEXT)

    status: CodingStatus = CodingStatus.DRAFT
    entries: List[CodingEntry] = Field(default_factory=list, max_length=MAX_ENTRIES)

    decided_by_ref: Optional[Ref] = None
    decided_at: Optional[AwareDatetime] = None

    events: List[CodingEvent] = Field(min_length=1, max_length=MAX_EVENTS)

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
    def confirm_blockers(self) -> List[str]:
        """Why a draft cannot be confirmed yet (empty for any other status). Short codes, never text."""

        if self.status is not CodingStatus.DRAFT:
            return []

        blockers = []

        if not self.entries:
            blockers.append("no_entries")

        if any(not e.decided for e in self.entries):
            blockers.append("unresolved")

        return blockers

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "CodingSuggestions":
        first = self.events[0]

        if first.action is not CodingAction.DRAFTED or first.actor.kind != "ai":
            raise ValueError("the first event must be the AI's 'drafted'")

        previous = first
        for event in self.events[1:]:
            if event.action is CodingAction.DRAFTED:
                raise ValueError("'drafted' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.status is CodingStatus.DRAFT:
            if self.decided_by_ref is not None or self.decided_at is not None:
                raise ValueError("a draft has no decision")
        else:
            decisions = [e for e in self.events if e.action not in (CodingAction.DRAFTED, CodingAction.EDITED)]
            last = decisions[-1]
            if self.decided_by_ref != last.actor.ref or self.decided_at != last.at:
                raise ValueError("the decision does not match the last decision event")

        if len({e.entry_id for e in self.entries}) != len(self.entries):
            raise ValueError("entry ids must be distinct")

        if len({e.source_item_id for e in self.entries}) != len(self.entries):
            raise ValueError("a note diagnosis has one entry")

        if self.status in CONFIRMED_FROM and (not self.entries or any(not e.decided for e in self.entries)):
            raise ValueError("a confirmed list has entries and none that is still undecided")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self

    def released(self) -> "ConfirmedCodes":
        """What may leave the clinic's own review screens once the doctor has confirmed: for each diagnosis, the codes the doctor selected (with
        the reference's descriptions) or that no code fits, and who confirmed and when. Never the candidates, quotes, events or reasons. Only a
        CONFIRMED list can be released."""

        if self.status is not CodingStatus.CONFIRMED or self.decided_by_ref is None or self.decided_at is None:
            raise ValueError("only a confirmed list can be released")

        entries = []

        for entry in self.entries:
            by_code = {c.code: c for c in entry.candidates}
            entries.append(ConfirmedEntry(
                diagnosis_text=entry.diagnosis_text,
                uncertain=entry.uncertain,
                no_code=entry.decision is EntryDecisionKind.NO_CODE,
                codes=[
                    ConfirmedCode(code=c, description=by_code[c].description, description_ar=by_code[c].description_ar)
                    for c in entry.selected_codes
                ],
            ))

        return ConfirmedCodes(
            set_id=self.set_id, tenant_id=self.tenant_id, patient_ref=self.patient_ref, note_id=self.note_id, note_version=self.note_version,
            reference_version_id=self.reference_version_id, reference_system=self.reference_system, reference_edition=self.reference_edition,
            confirmed_by_ref=self.decided_by_ref, confirmed_at=self.decided_at, revision=self.revision, entries=entries,
        )


class ConfirmedCode(DomainModel):
    code: str = Field(pattern=CODE_PATTERN)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    description_ar: Optional[str] = Field(default=None, min_length=1, max_length=MAX_DESCRIPTION_CHARS)


class ConfirmedEntry(DomainModel):
    diagnosis_text: str = Field(min_length=1, max_length=MAX_DIAGNOSIS_CHARS, repr=False)
    uncertain: bool = False
    no_code: bool = False
    codes: List[ConfirmedCode] = Field(default_factory=list, max_length=MAX_SELECTED)

    @model_validator(mode="after")
    def _consistent(self) -> "ConfirmedEntry":
        if self.no_code == bool(self.codes):
            raise ValueError("a confirmed entry has codes, or says that no code fits, and not both")
        return self


class ConfirmedCodes(DomainModel):
    """The confirmed list as it may be shown beyond the review screens. It exists only for a confirmed list."""

    set_id: str
    tenant_id: Ref
    patient_ref: Ref
    note_id: str
    note_version: int = Field(ge=1)
    reference_version_id: str
    reference_system: str
    reference_edition: str
    confirmed_by_ref: Ref
    confirmed_at: AwareDatetime
    revision: int = Field(ge=1)
    entries: List[ConfirmedEntry] = Field(min_length=1)


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class CodingDecisionRequest(DomainModel):
    """Confirm, discard or withdraw. ``base_revision`` is the revision the doctor was looking at: a decision is only taken on exactly what was
    reviewed."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)


class EntryDecision(DomainModel):
    """What the doctor decides for one diagnosis: select one to three codes, say that no code fits, or take the decision back. Exactly one."""

    entry_id: str = Field(min_length=1, max_length=64)
    select: List[str] = Field(default_factory=list, max_length=MAX_SELECTED)
    no_code: bool = False
    clear: bool = False

    @field_validator("select")
    @classmethod
    def _codes_ok(cls, v: List[str]) -> List[str]:
        out = [normalise_code(c) for c in v]

        if len(set(out)) != len(out):
            raise ValueError("a code is selected once")

        return out

    @model_validator(mode="after")
    def _exactly_one(self) -> "EntryDecision":
        if sum((bool(self.select), self.no_code, self.clear)) != 1:
            raise ValueError("choose exactly one: select codes, no_code, or clear")
        return self


class EditCodingRequest(DomainModel):
    """Decide diagnoses of a draft: choose codes, say that no code fits, or take a decision back. A code that was not suggested can be chosen
    when it exists in the list's own reference version; the note, the patient and the diagnoses cannot be edited."""

    base_revision: int = Field(ge=1)
    decisions: List[EntryDecision] = Field(min_length=1, max_length=MAX_EDIT_ENTRIES)
    note: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)  # why (kept in the history)

    @model_validator(mode="after")
    def _one_per_entry(self) -> "EditCodingRequest":
        ids = [d.entry_id for d in self.decisions]

        if len(ids) != len(set(ids)):
            raise ValueError("an entry is decided once per edit")

        return self


class CodingEditError(ValueError):
    """An edit that cannot be applied. The message is a short code, never text from the list."""


def codes_to_look_up(entries: List[CodingEntry], request: EditCodingRequest) -> List[str]:
    """The selected codes that are not yet candidates of their entry, so the service can look them up in the reference. Unknown entries are
    ignored here (``apply_edit`` reports them)."""

    by_id = {e.entry_id: e for e in entries}
    missing: List[str] = []

    for decision in request.decisions:
        entry = by_id.get(decision.entry_id)

        if entry is None:
            continue

        have = {c.code for c in entry.candidates}

        for code in decision.select:
            if code not in have and code not in missing:
                missing.append(code)

    return missing


def apply_edit(entries: List[CodingEntry], request: EditCodingRequest, known: Mapping[str, CodingReferenceCode]) -> List[CodingEntry]:
    """The entries after the edit. ``known`` maps the codes from ``codes_to_look_up`` that exist in the pinned reference to their reference row.

    Raises ``CodingEditError`` (code only) when the edit names an entry that is not there, selects a code that is not in the reference, would
    give an entry more than MAX_CANDIDATES candidates, or changes nothing."""

    by_id = {e.entry_id: e for e in entries}

    if not {d.entry_id for d in request.decisions} <= set(by_id):
        raise CodingEditError("unknown_entry")

    changes = {}

    for decision in request.decisions:
        entry = by_id[decision.entry_id]
        candidates = list(entry.candidates)

        if decision.select:
            have = {c.code for c in candidates}

            for code in decision.select:
                if code in have:
                    continue

                if code not in known:
                    raise CodingEditError("unknown_code")

                row = known[code]
                candidates.append(CodeCandidate(
                    code=code, description=row.description, description_ar=row.description_ar,
                    strength=CandidateStrength.CLINICIAN, origin=CandidateOrigin.CLINICIAN,
                ))

            if len(candidates) > MAX_CANDIDATES:
                raise CodingEditError("too_many_candidates")

            new = entry.model_copy(update={"candidates": candidates, "decision": EntryDecisionKind.SELECTED, "selected_codes": list(decision.select)})
        elif decision.no_code:
            new = entry.model_copy(update={"decision": EntryDecisionKind.NO_CODE, "selected_codes": []})
        else:
            new = entry.model_copy(update={"decision": EntryDecisionKind.PENDING, "selected_codes": []})

        changes[entry.entry_id] = new

    if all(changes[i] == by_id[i] for i in changes):
        raise CodingEditError("no_change")

    return [CodingEntry.model_validate(changes.get(e.entry_id, e).model_dump()) for e in entries]


def edit_summary(request: EditCodingRequest) -> str:
    """The part of the history reason that says what kind of edit it was: counts only, no text and no codes."""

    selected = sum(1 for d in request.decisions if d.select)
    no_code = sum(1 for d in request.decisions if d.no_code)
    cleared = sum(1 for d in request.decisions if d.clear)
    parts = [(selected, "selected"), (no_code, "no_code"), (cleared, "cleared")]

    return "entries " + ", ".join(f"{name} {n}" for n, name in parts if n)
