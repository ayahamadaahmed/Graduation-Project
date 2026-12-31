from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator

ConversationChannel = Literal[
    "web",
    "mobile",
    "voice",
    "whatsapp",
]

Language = Literal[
    "ar",
    "en",
    "mixed",
]


OperationType = Literal[
    "book_appointment",
    "cancel_appointment",
    "reschedule_appointment",
    "lookup_appointment",
    "search_appointments",
]


# ============================================================
# READ CONTEXT
# ============================================================

class SpecialtySnapshot(
    BaseModel
):
    id: str
    code: str

    name_ar: str | None = None
    name_en: str | None = None


class DoctorSnapshot(
    BaseModel
):
    id: str

    specialty_id: str

    full_name_ar: str | None = None
    full_name_en: str | None = None

    specialty_name_ar: str | None = None
    specialty_name_en: str | None = None

    consultation_fee: str | None = None

    experience_years: int | None = None

    rating_avg: str | None = None

    review_count: int | None = None


class ServiceSnapshot(
    BaseModel
):
    id: str
    code: str

    name_ar: str | None = None
    name_en: str | None = None

    voice_label_ar: str | None = None
    voice_label_en: str | None = None
    voice_featured_rank: int | None = None

    price: str | None = None

    service_type: str | None = None

    price: str | None = None

    service_type: str | None = None



class AppointmentSnapshot(
    BaseModel
):
    appointment_reference: str

    doctor_name: str | None = None
    service_name: str | None = None
    specialty_name: str | None = None
    branch_name: str | None = None

    scheduled_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None

    status: str | None = None

    kind: str | None = None          # the Backend's appointment_kind ("lab_test" for a laboratory appointment)

class SlotSnapshot(
    BaseModel
):
    id: str

    doctor_id: str

    branch_id: str

    slot_date: str

    start_time: str

    end_time: str

    status: str

    consultation_mode: str | None = None

# ============================================================
# SESSION STATE
# ============================================================

# The only request fields a write journal keeps: catalog and appointment references, and the request's channel and language.
# No phone, national ID, name, note, credential or code.
WRITE_REFERENCES = frozenset({"slot_id", "lab_slot_id", "service_id", "service_ids", "appointment_reference", "new_slot_id", "channel",
                              "preferred_language"})


class PendingWrite(BaseModel):
    """The write journal entry of a booking, cancellation or reschedule whose outcome is not known yet (workflows/transaction.py).

    It is written durably BEFORE the request is sent and lives with the session (sealed in Redis), so a restart or another worker
    re-sends the SAME idempotency key and the Backend (SQL Server) answers from its own record instead of booking twice.

    Data minimization: it holds the idempotency key, a KEYED fingerprint of the whole request (personal fields included, never the fields
    themselves), the non-personal references (``WRITE_REFERENCES``) and the expected day/time. A retry is rebuilt from the session and sent
    only when its fingerprint is equal. Knowing the key proves nothing: a retry needs a live verification of the phone and an explicit yes."""

    kind: str
    tool: str
    key: str
    references: dict[str, Any] = Field(default_factory=dict)
    fingerprint: str
    expected: dict[str, Any] = Field(default_factory=dict)
    status: str = "sending"          # sending | unknown | set_aside
    attempts: int = 0
    created_at: float | None = None  # seconds since the epoch; for retention and audit

    @field_validator("references")
    @classmethod
    def _only_references(cls, value: dict[str, Any]) -> dict[str, Any]:
        return {name: item for name, item in value.items() if name in WRITE_REFERENCES}


class SessionState(
    BaseModel
):
    channel: ConversationChannel 
    session_id: str

    tenant_id: str

    language: Language = "ar"

    # --------------------------------------------------------
    # Current workflow
    # --------------------------------------------------------

    operation_type: (
        OperationType
        | None
    ) = None

    stage: str = "new"

    pending_patient_profile_updates: dict[
        str,
        str,
    ] = Field(
        default_factory=dict,
    )

    pending_operation_entities: dict[
        str,
        str,
    ] = Field(
        default_factory=dict,
    )
    # --------------------------------------------------------
    # Selected specialty
    # --------------------------------------------------------

    specialty_id: (
        str
        | None
    ) = None

    specialty_name: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Selected doctor
    # --------------------------------------------------------

    doctor_id: (
        str
        | None
    ) = None

    doctor_name: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Selected service
    # --------------------------------------------------------

    service_id: (
        str
        | None
    ) = None

    service_name: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Selected slot
    # --------------------------------------------------------

    slot_id: (
        str
        | None
    ) = None

    slot_date: (
        str
        | None
    ) = None

    slot_time: (
        str
        | None
    ) = None



    new_slot_id: (
        str
        | None
    ) = None

    new_slot_date: (
        str
        | None
    ) = None

    new_slot_time: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Visit mode: "in_person" or "online"
    # --------------------------------------------------------

    consultation_mode: str | None = None          # what the patient asked for (None: not said, both are shown)
    slot_consultation_mode: str | None = None     # the mode of the chosen (or new) slot, from the backend
    # --------------------------------------------------------
    # Patient
    # --------------------------------------------------------

    patient_id: str | None = None

    national_id: str | None = None

    patient_name: str | None = None

    phone: str | None = None

    phone_confirmed: bool = False

    # changing or cancelling: "lab" or "doctor" when the patient said which kind; the number given that is not among this mobile's appointments (then
    # no other appointment is offered in its place, only a corrected number, a list the patient asks for, or another place)
    wanted_kind: Literal["doctor", "lab"] | None = None
    reference_unknown: bool = False
    asked_reference: str | None = None
    # a mobile shared by several people: the numbers of the appointments whose patient's national ID was given, for THIS mobile (``own_of``), and
    # how many IDs did not fit. The ID itself is never kept
    own_references: list[str] = Field(default_factory=list)
    own_of: str | None = None
    identity_tries: int = 0
    # how the last code was delivered, as the Backend said ("message" | "test_console")
    code_delivery: str | None = None

    # F2 patient verification (workflows/patient_verification_gate.py). The credential is a short-lived bearer token: it is excluded
    # from every dump and from repr, so it can never reach a log or a model prompt through the state.
    verification_challenge_id: str | None = None

    # the previous turn's step and reply, to notice a conversation that repeats itself
    stall_key: str | None = Field(default=None, exclude=True, repr=False)

    stalled_turns: int = 0

    # how often the final request of this booking was refused, by what was refused (workflows/booking_refusal.py): no answer is repeated for ever
    identity_refusals: int = 0

    credential_renewals: int = 0

    service_refusals: int = 0

    verified_national_id: str | None = None

    patient_credential: str | None = Field(
        default=None,
        exclude=True,
        repr=False,
    )

    # An unresolved write and an emergency stop. Neither is cleared by reset_operation. The write is stored with the session (see PendingWrite)
    # so that a restart does not turn "not sure" into "nothing happened"; the emergency stop stays in this process.
    pending_write: PendingWrite | None = Field(default=None, repr=False)

    safety_stop: bool = Field(default=False, exclude=True, repr=False)

    # the storage version this copy was read at (RedisStateStore); never dumped, never shown
    _store_version: int | None = PrivateAttr(default=None)

    confirmed_writes: int = Field(default=0, exclude=True, repr=False)

    patient_credential_expires_at: float | None = Field(
        default=None,
        exclude=True,
        repr=False,
    )

    patient_credential_operations: list[str] = Field(
        default_factory=list,
        exclude=True,
        repr=False,
    )
    # F2 phone verification (redesign): the phone a code was sent to, why, where to go back to, and the phone the credential is for
    verification_phone: str | None = None

    verification_intent: str | None = None

    verification_return_stage: str | None = None

    verified_phone: str | None = Field(
        default=None,
        exclude=True,
        repr=False,
    )


    # Stage 3G (Global handoff): set ONLY by medmind.engine.discovery.handoff.links when a Global session hands its verified choice to this agent.
    # booking_writes_allowed False stops the booking right before the appointment is created (the test-safe 3G boundary); every
    # other session keeps the default True and behaves exactly as before.
    handoff_source: str | None = None

    booking_writes_allowed: bool = True

    # Stage 3H: True ONLY when the server opened this handoff with real booking allowed (GLOBAL_HANDOFF_BOOKING=on, APP_ENV=test,
    # MedMind_1213_Integration: app.api.global_handoff_bridge.handoff_booking_enabled). Then the flow, after the phone code and the
    # patient's yes, creates the appointment through the EXISTING confirm_patient_booking (all of its checks: the slot re-checked and
    # locked, RB-4, the p45 identity rule, idempotency). Never set by the patient; False keeps the Stage 3G hold.
    global_booking_allowed: bool = False

    # L-3 (a laboratory time handed over by the Global search; set ONLY by medmind.engine.discovery.handoff.links): "lab" makes slot_id the LAB slot,
    # the tests lab_service_ids (1 to 5, that laboratory's own catalog ids) and the final write confirm_patient_lab_booking. The names
    # are catalog names; lab_preparation is the laboratory catalog's own preparation text of the chosen tests (read by the workflow,
    # never written by the patient or a model). "doctor" (the default) leaves every other booking exactly as before.
    booking_kind: Literal["doctor", "lab"] = "doctor"

    lab_service_ids: list[str] = Field(default_factory=list, max_length=5)

    lab_test_names: list[str] = Field(default_factory=list, max_length=5)

    visit_place_name: str | None = None          # a doctor's visit: the branch of the verified choice, for the summary
    lab_place_name: str | None = None

    lab_branch_name: str | None = None

    lab_branch_id: str | None = None          # the branch of a laboratory appointment that is being moved: its new times are read there

    lab_preparation: list[dict[str, str]] = Field(default_factory=list, max_length=5)

    # p46: the preferred language of the verified patient's own record (only after the phone code AND the national ID's own record with
    # that phone at this provider); None otherwise. The display name is reused as patient_name. Nothing else is ever taken.
    verified_profile_language: str | None = None

    # --------------------------------------------------------
    # Appointment
    # --------------------------------------------------------

    appointment_reference: (
        str
        | None
    ) = None

    candidate_appointments: list[
        AppointmentSnapshot
    ] = Field(
        default_factory=list
    )
    # --------------------------------------------------------
    # Confirmation
    # --------------------------------------------------------

    awaiting_confirmation: bool = False

    pending_action: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Read memory
    # --------------------------------------------------------

    recent_specialties: list[
        SpecialtySnapshot
    ] = Field(
        default_factory=list
    )

    recent_doctors: list[
        DoctorSnapshot
    ] = Field(
        default_factory=list
    )

    recent_services: list[
        ServiceSnapshot
    ] = Field(
        default_factory=list
    )
    recent_slots: list[
        SlotSnapshot
    ] = Field(
        default_factory=list
    )

    conversation_specialty_id: (
        str
        | None
    ) = None

    conversation_specialty_name: (
        str
        | None
    ) = None

    conversation_doctor_id: (
        str
        | None
    ) = None

    conversation_doctor_name: (
        str
        | None
    ) = None

    conversation_service_id: (
        str
        | None
    ) = None

    conversation_service_name: (
        str
        | None
    ) = None

    conversation_date_text: str | None = None

    conversation_focus_capability: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Safe LLM context
    # --------------------------------------------------------

    def safe_llm_context(
        self,
    ) -> dict:

        return {
            "language":
                self.language,

            "operation_type":
                self.operation_type,

            "stage":
                self.stage,

            "specialty_id":
                self.specialty_id,

            "specialty_name":
                self.specialty_name,

            "doctor_id":
                self.doctor_id,

            "doctor_name":
                self.doctor_name,

            "service_id":
                self.service_id,

            "conversation_date_text":
                self.conversation_date_text,
                
            "service_name":
                self.service_name,

            "slot_id":
                self.slot_id,

            "slot_date":
                self.slot_date,

            "slot_time":
                self.slot_time,

            "new_slot_id":
                self.new_slot_id,

            "new_slot_date":
                self.new_slot_date,

            "new_slot_time":
                self.new_slot_time,
                
            "appointment_reference":
                self.appointment_reference,

            "awaiting_confirmation":
                self.awaiting_confirmation,

            "pending_action":
                self.pending_action,

            "pending_operation_entities":
                dict(
                    self.pending_operation_entities
                ),    

            "conversation_specialty_id":
                self.conversation_specialty_id,

            "conversation_specialty_name":
                self.conversation_specialty_name,

            "conversation_doctor_id":
                self.conversation_doctor_id,

            "conversation_doctor_name":
                self.conversation_doctor_name,

            "conversation_service_id":
                self.conversation_service_id,

            "conversation_service_name":
                self.conversation_service_name,

            "conversation_focus_capability":
                self.conversation_focus_capability,  

            "recent_doctors": [
                doctor.model_dump()
                for doctor
                in self.recent_doctors
            ],

            "recent_services": [
                service.model_dump()
                for service
                in self.recent_services
            ],
            "recent_slots": [
                slot.model_dump()
                for slot
                in self.recent_slots
            ],
        }

    # --------------------------------------------------------
    # Reset operation
    # --------------------------------------------------------

    def reset_operation(
    self,
    *,
    preserve_patient: bool = True,
) -> None:

        patient_id = self.patient_id
        national_id = self.national_id
        patient_name = self.patient_name
        phone = self.phone
        phone_confirmed = self.phone_confirmed

        self.operation_type = None
        self.stage = "new"

        self.specialty_id = None
        self.specialty_name = None

        self.doctor_id = None
        self.doctor_name = None

        self.service_id = None
        self.service_name = None

        self.slot_id = None
        self.slot_date = None
        self.slot_time = None

        self.new_slot_id = None
        self.new_slot_date = None
        self.new_slot_time = None

        self.consultation_mode = None
        self.slot_consultation_mode = None

        self.pending_patient_profile_updates.clear()
        self.appointment_reference = None
        self.wanted_kind, self.asked_reference, self.reference_unknown = None, None, False
        self.own_references, self.own_of, self.identity_tries = [], None, 0
        self.candidate_appointments = []
        self.pending_operation_entities.clear()
        self.awaiting_confirmation = False
        self.pending_action = None

        self.recent_specialties = []
        self.recent_doctors = []
        self.recent_services = []
        self.recent_slots = []

        if not preserve_patient:

            self.patient_id = None
            self.national_id = None
            self.patient_name = None
            self.phone = None
            self.phone_confirmed = False

            return

        self.patient_id = patient_id
        self.national_id = national_id
        self.patient_name = patient_name
        self.phone = phone
        self.phone_confirmed = phone_confirmed
