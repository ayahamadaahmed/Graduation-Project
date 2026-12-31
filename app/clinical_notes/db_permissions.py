"""What each database identity of the consultation feature may do: the ONE list. ``migrations/clinical_notes/cn2_2_EXECUTE.sql`` grants it (a test compares the two),
``verify_permissions`` checks it on the real identities, and a test holds every statement of the application against it.

API    the Backend's own login, for a doctor's request and for the two doors (``db_doors``). A row is still decided by row-level security.
AGENT  a login of its own for the background Clinical Agent, member of the existing role ``sec_service_actor``: the call and its transcript, nothing else. No
       note, no patient, no staff table."""
from __future__ import annotations

API_ROLE, AGENT_ROLE, GATEWAY = "clinical_consultation_api", "clinical_consultation_agent", "clinical_consultation_gateway"
_CN = "clinical_notes."
_CLOSE = ("status", "revision", "change_token", "updated_at", "closed_at")
_DECIDED = ("status", "decided_by_ref", "decided_at", "revision", "updated_at")
PROCEDURES = tuple(_CN + n for n in ("consultation_patient_sessions", "consultation_patient_consents", "consultation_patient_consent_add", "consultation_patient_grant",
                                     "consultation_care_open", "consultation_care_approve", "consultation_care_end"))

# table -> {permission: None (the whole table) or the columns}
API = {
    _CN + "consultation_sessions": {"SELECT": None, "INSERT": None, "UPDATE": _CLOSE},
    _CN + "consultation_consents": {"SELECT": None, "INSERT": None},
    _CN + "consultation_join_grants": {"SELECT": None, "INSERT": None, "UPDATE": ("revoked_at",)},
    _CN + "consultation_agent_leases": {"SELECT": None, "UPDATE": ("close_requested_at",)},
    _CN + "consultation_transcript_lines": {"SELECT": None},
    _CN + "consultation_transcript_edits": {"SELECT": None, "INSERT": None},
    _CN + "consultation_transcript_status": {"SELECT": None},
    _CN + "clinical_note_versions": {"SELECT": None, "INSERT": None},
    _CN + "clinical_notes": {"SELECT": None, "INSERT": None},
    _CN + "clinical_agent_history": {"SELECT": None, "INSERT": None},
    _CN + "care_plan": {"SELECT": None, "INSERT": None, "UPDATE": _DECIDED + ("items_json", "approved_by_doctor_id")},
    _CN + "follow_up_item": {"SELECT": None, "INSERT": None, "UPDATE": _DECIDED + ("title", "detail", "priority", "timeframe_days", "due_on")},
    _CN + "referral": {"SELECT": None, "INSERT": None, "UPDATE": ("status", "revision", "updated_at")},
    _CN + "agent_v_chart_context": {"SELECT": None},                # the existing view: allergies and medicines, through the care relationship and share grants
    _CN + "record_chart_read": {"EXECUTE": None},                    # ... and its existing audit
    **{p: {"EXECUTE": None} for p in PROCEDURES},
}
AGENT = {
    _CN + "consultation_sessions": {"SELECT": None, "UPDATE": _CLOSE},
    _CN + "consultation_consents": {"SELECT": None},
    _CN + "consultation_join_grants": {"SELECT": None, "UPDATE": ("revoked_at",)},
    _CN + "consultation_agent_leases": {"SELECT": None, "INSERT": None, "UPDATE": (
        "holder_id", "run_no", "state", "acquired_at", "expires_at", "released_at", "close_requested_at")},
    _CN + "consultation_transcript_lines": {"SELECT": None, "INSERT": None},
    _CN + "consultation_transcript_status": {"SELECT": None, "INSERT": None},
    "booking_ai.providers": {"SELECT": ("id", "tenant_key", "is_active")},
    "booking_ai.appointments": {"SELECT": ("appointment_id", "provider_id", "doctor_id", "patient_id", "branch_id", "slot_id", "status", "consultation_mode",
                                           "scheduled_date", "start_time", "end_time")},
    "booking_ai.doctor_availability_slots": {"SELECT": ("id", "provider_id", "consultation_mode")},
    "booking_ai.branches": {"SELECT": ("id", "provider_id", "timezone")},
}
# The Backend reads these for every staff request already; they are checked, not granted here.
API_EXPECTED = {t: {"SELECT": None} for t in (
    "accounts.staff_permissions", "accounts.staff_accounts", "accounts.roles", "accounts.role_permissions", "accounts.permissions", "accounts.staff_branch_access",
    "booking_ai.providers", "booking_ai.branches", "booking_ai.doctors", "booking_ai.doctor_branches", "booking_ai.patient_provider_profiles",
    "booking_ai.appointments", "booking_ai.doctor_availability_slots", "booking_ai.specialties")} | {"accounts.account_audit_logs": {"INSERT": None}}
# The telehealth visit in the patient's record: a separate decision (cn2_2c). Without it consultations work and have no visit number.
VISIT_API = {"medical_records.ehr_encounters": {"INSERT": None, "UPDATE": ("status", "ended_at", "updated_at")}}
VISIT_AGENT = {"medical_records.ehr_encounters": {"SELECT": ("id", "provider_id", "appointment_id", "encounter_type", "status"), "UPDATE": ("status", "ended_at", "updated_at")}}

# Never, whatever other role the login is in: the migration DENIES these to both roles.
FORBIDDEN = {
    _CN + "clinical_notes": ("UPDATE", "DELETE"), _CN + "clinical_note_versions": ("UPDATE", "DELETE"), _CN + "clinical_agent_history": ("UPDATE", "DELETE"),
    _CN + "care_relationship": ("INSERT", "UPDATE", "DELETE"),      # only through the care-relationship procedures
    _CN + "consultation_consents": ("UPDATE", "DELETE"), _CN + "consultation_transcript_lines": ("UPDATE", "DELETE"),
}
FORBIDDEN_AGENT = {**{k: v for k, v in FORBIDDEN.items()}, **{_CN + t: ("SELECT", "INSERT", "UPDATE", "DELETE") for t in (
    "clinical_notes", "clinical_note_versions", "clinical_agent_history", "care_plan", "follow_up_item", "referral", "doctor_reference", "record_share_grant")},
    _CN + "care_relationship": ("SELECT", "INSERT", "UPDATE", "DELETE"), "accounts.patients": ("SELECT",), "medical_records.allergies": ("SELECT",)}
