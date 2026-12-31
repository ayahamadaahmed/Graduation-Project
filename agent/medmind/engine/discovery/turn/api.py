"""
The Global chat's request and response models (the JSON the caller sends and gets).

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_serializer, model_validator

MEDICAL_FIELDS = ("agent", "response_type", "sources", "suggested_actions", "booking_progress")   # Folder 15

logger = logging.getLogger(__name__)


class GlobalChatRequest(BaseModel):
    session_id: str = Field(
        min_length=1,
        max_length=128,
    )
    message: str = Field(
        min_length=1,
        max_length=4000,
    )

    @field_validator("session_id", "message")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Empty text is not allowed.")
        return value


class GlobalSessionResponse(BaseModel):
    session_id: str
    scope: Literal["global"] = "global"


# Pending conditions that keep a found slot from being bookable.
_BOOKING_BLOCKERS = frozenset({
    "visit_purpose",
    "branch_service_eligibility",
    "consultation_mode",
    "time_clarification",
    "online_availability",
})


class GlobalChatResponse(BaseModel):
    session_id: str
    scope: Literal["global"] = "global"
    # p50: "answer" = an information answer about places of the conversation (where, specialties, doctors, services, tests); it
    # searched nothing new, chose nothing and changed no booking condition.
    action: Literal["search", "clarify", "answer"]
    reply: str
    providers: list[dict[str, Any]]
    applied_filters: list[str]
    pending_filters: list[str]
    doctors: list[dict] = Field(default_factory=list)
    slots: list[dict[str, Any]] = Field(
        default_factory=list,
    )
    availability_status: Literal[
        "not_checked",
        "complete",
        "partial",
        "failed",
    ] = "not_checked"

    # Only when nothing matched: how many results exist if ONLY that condition is removed (from real searches).
    relaxed_matches: dict[str, int] = Field(
        default_factory=dict,
    )

    # What happened to availability: state, counts and error TYPES (see GlobalDiscoveryService).
    availability_lookups: dict[str, Any] = Field(
        default_factory=dict,
    )

    # Stage 2: one verified summary per provider a doctor search found (name, type, sector, areas, counts, nearest opening).
    # A later-day opening here is information only: it is not a slot that can be selected.
    provider_summaries: list[dict[str, Any]] = Field(
        default_factory=list,
    )

    # Where the reply text came from: "llm" (written by the model from this turn's verified results) or "template" (deterministic).
    reply_source: Literal["llm", "template"] = "template"

    # Why the deterministic reply was used instead of the model's, in fixed words only ("rejected: <rule>", "models_failed",
    # "disabled"); empty when the model wrote the reply or when no reply was asked for. Never the model's text.
    reply_fallback_reason: str = ""

    # p30: milliseconds per stage of this turn (planner, doctor search, availability, nearest dates, provider list, reply writing);
    # numbers only, no patient data. Empty for the turns that do not search.
    timings: dict[str, float] = Field(
        default_factory=dict,
    )

    # Identifiers (provider, doctor, slot) that an "llm" reply refers to: always results of this turn, never anything else.
    reply_refs: list[str] = Field(
        default_factory=list,
    )

    # Stage 3B: the providers this reply SHOWED, in the order shown, as stored in the session (position, shown_number, provider_id,
    # official names, type, sector, availability). Empty on turns that did not search, and when nothing was stored.
    displayed_providers: list[dict[str, Any]] = Field(
        default_factory=list,
    )

    # Stage 3C: the provider the patient chose in THIS turn (from the list of this session), or None.
    selected_provider: dict[str, Any] | None = None

    # Stage 3D: the services of the chosen provider this reply showed, in number order (position, shown_number, service_id,
    # provider_id, the catalog's Arabic and English names, type), all of that provider. No price, duration or time: none is confirmed.
    services: list[dict[str, Any]] = Field(
        default_factory=list,
    )

    # Stage 3D final: the read-only search this reply OFFERS ("ممكن أشوفلك المواعيد هناك؟"): its kind, the service or test, and the
    # verified other places it named (provider_ids). A "yes" in the next turn runs that search; it is never a booking.
    offer: dict[str, Any] | None = None

    # Stage 3E: the numbered doctor / service / branch list this reply showed inside the chosen provider (shown_number, kind, item_id,
    # the catalog's names), and the selection made there so far (doctor, services, branch, how each was decided, complete or not).
    # Catalog data only: no price, time or availability; nothing is booked.
    choices: list[dict[str, Any]] = Field(
        default_factory=list,
    )
    selection: dict[str, Any] | None = None

    # Stage 3F: the numbered times this reply showed for the finished choice (number, option_id, slot_id, date, time), and the time
    # chosen in this session (ids and time, reserved=false). Verified search results only; NOTHING is booked or held.
    slot_choices: list[dict[str, Any]] = Field(
        default_factory=list,
    )
    selected_slot: dict[str, Any] | None = None

    # Stage 3G: while the booking continues with the chosen provider's booking agent: {"active", "stage"} (no id of that session,
    # no patient detail). None otherwise.
    handoff: dict[str, Any] | None = None

    # Folder 15 (additive): which agent answered ("booking" | "medical_information"); for a medical answer its type
    # (medical_answered | medical_insufficient | medical_boundary | medical_emergency | medical_unavailable), the knowledge sources it
    # used (document id, title, section), SUGGESTED next actions (catalog names only; never a booking) and whether a booking is in
    # progress (unchanged by the medical answer). ("booking_progress", not "booking_state": that name is the discovery field below.)
    agent: str = "booking"
    response_type: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    suggested_actions: list[dict[str, Any]] = Field(default_factory=list)
    booking_progress: dict[str, Any] | None = None

    # The diagnostic conversation (agent = "diagnostics"): {"images" (number, status, kind of each), "waiting_for", "technical" (testing only)}. Absent otherwise.
    diagnostic: dict[str, Any] | None = None

    @model_serializer(mode="wrap")
    def _booking_answers_keep_their_shape(self, handler):
        """A Booking Agent answer serializes exactly as before Folder 15 (the five fields above appear only on a medical answer)."""
        data = handler(self)
        if self.agent == "booking" and isinstance(data, dict):
            for name in MEDICAL_FIELDS:
                data.pop(name, None)
        if self.diagnostic is None and isinstance(data, dict):
            data.pop("diagnostic", None)
        return data

    # p50: what an information answer was about: {"topic", "provider_ids" (the places described, verified public ids), "complete"}.
    # None on every other turn. No patient data.
    info: dict[str, Any] | None = None

    # A slot found by a search is a verified OPENING, not a booking. While this says "discovery_only", every slot carries
    # bookable=false and the reasons (booking_blockers): the patient still has to say what the visit is for, the doctor-branch-service
    # combination has to be confirmed for it, and the opening is checked again right before anything is booked.
    booking_state: Literal["not_applicable", "discovery_only"] = "not_applicable"
    booking_blockers: list[str] = Field(
        default_factory=list,
    )

    # Phase 3 evidence, TEST ONLY (GLOBAL_AI_TOOL_TRACE=on with APP_ENV=test; always empty otherwise): the MCP tools this turn really
    # called, in order: {"tool", "status", "ms", "arguments" (public Global tools only), "reason", "http_status"}. No patient data.
    tool_trace: list[dict[str, Any]] = Field(
        default_factory=list,
    )

    # P1-E evidence, TEST ONLY (GLOBAL_AI_STATE_TRACE=on with APP_ENV=test; always empty otherwise): THIS session's conversation
    # state after the turn, so the live evaluation measures state as the offline one does. Catalog ids and names, the picked time,
    # the search conditions the server keeps and the kind of the pending question - never a national ID, phone, code, token,
    # message text, the booking agent's session or anything of another session (see session_state_of).
    session_state: dict[str, Any] = Field(
        default_factory=dict,
    )

    @model_validator(mode="after")
    def _a_found_slot_is_not_bookable_yet(self) -> "GlobalChatResponse":
        if not self.slots:
            return self

        blockers = sorted(
            {name for name in self.pending_filters if name in _BOOKING_BLOCKERS}
            | {"booking_revalidation"}
        )

        self.booking_state = "discovery_only"
        self.booking_blockers = blockers
        self.slots = [
            {**slot, "bookable": False, "booking_blockers": blockers}
            for slot in self.slots
        ]

        return self
