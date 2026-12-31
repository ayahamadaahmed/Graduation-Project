"""Route registry: the single table of every HTTP route and how it is protected.

Why it exists (P2-06): the tenant must come from a verified credential, never from a caller-controlled header, and a route that
nobody classified must not silently become reachable. A test compares this table with the real application routes, and the route
guard (``route_guard.py``) uses it to keep unintegrated sensitive routes disabled in ``enforce`` mode.

Classes
  A    anonymous public, read-only catalog data; the ``X-Tenant-ID`` header is only a public selector
  G    anonymous session-scoped POST (Global AI); reviewed separately, never treated as a read-only catalog route
  L    login (credentials choose the staff membership)
  B    staff
  D    service
  E    staff, or a service acting with a verified patient credential
  C    a signed-in patient account (own data only)
  P    Platform Admin (``/api/v1/platform``): a platform credential only; never a tenant credential, never clinical data
  DOC  generated documentation (disabled in enforce mode)

Principal kinds
  anonymous, staff, service, service_patient (a service token PLUS a verified-patient token; a service token alone never
  authorizes access to a patient)

``target`` is the final design. ``enabled`` is what the code enforces today; an empty ``enabled`` means the route is disabled in
``enforce`` mode (it is never exposed through header-only authentication). Update ``enabled`` only together with the code and
tests that integrate the route.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

API = "/api/v1"
WORKING_HOURS_MANAGE = "availability.working_hours.manage"   # = app.security.permissions.WORKING_HOURS_MANAGE (kept literal: no import cycle)
# the other permission codes of app.security.permissions, kept literal for the same reason; a test compares both lists
AVAILABILITY_VIEW = "availability.view"
SLOT_BLOCK = "availability.slot.block"
DOCTOR_UNAVAILABLE = "availability.doctor.unavailable"
BOOKING_VIEW = "booking.view"
BOOKING_CREATE = "booking.create"
BOOKING_CANCEL = "booking.cancel"
BOOKING_RESCHEDULE = "booking.reschedule"
PATIENT_LOOKUP = "patient.lookup"
EHR_LAB_REPORT_VIEW = "ehr.lab_report.view"   # checked in app/services/staff_ehr_service.py for lab staff (doctors are gated by care relationship)
AI_ESCALATION_MANAGE = "ai.escalation.manage"
CLINICAL_NOTES_GENERATE = "clinical_notes.generate"
CLINICAL_NOTES_VIEW = "clinical_notes.view"
CLINICAL_NOTES_EDIT = "clinical_notes.edit"
CLINICAL_NOTES_APPROVE = "clinical_notes.approve"

CLASSES = frozenset({"A", "G", "L", "B", "D", "E", "P", "C", "DOC"})
KINDS = frozenset({"anonymous", "staff", "service", "service_patient", "platform_admin", "patient_account"})


@dataclass(frozen=True)
class RouteSpec:
    method: str
    path: str
    cls: str
    target: tuple[str, ...]
    enabled: tuple[str, ...]
    scopes: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    note: str = ""
    # true: reachable while the account still has a temporary password (only /auth/me and /auth/change-password)
    password_change_exempt: bool = False
    # P2-18: a permission code (app/security/permissions.py). A Provider Admin passes by role; any other staff role needs the grant,
    # which is read from the database on every request (default deny, revocation is immediate).
    permission: str | None = None

    def __post_init__(self) -> None:
        if self.cls not in CLASSES:
            raise ValueError(f"unknown route class {self.cls!r} for {self.method} {self.path}")
        bad = (set(self.target) | set(self.enabled)) - KINDS
        if bad:
            raise ValueError(f"unknown principal kind(s) {sorted(bad)} for {self.method} {self.path}")
        if not set(self.enabled) <= set(self.target):
            raise ValueError(f"enabled must be inside target for {self.method} {self.path}")


def _a(method: str, path: str, note: str = "") -> RouteSpec:
    return RouteSpec(method, path, "A", ("anonymous",), ("anonymous",), note=note)


_ADMIN_ROLES = ("provider_admin",)
# working hours: the Provider Admin by role; a receptionist only with the exceptional grant availability.working_hours.manage (P2-18)
_WH_ROLES = ("provider_admin", "receptionist")
_BOOK_ROLES = ("receptionist", "provider_admin")
_VIEW_ROLES = ("provider_admin", "receptionist", "doctor", "lab_staff")
# the national-ID routes below are for STAFF only: a service (AI chat, call center) can never reach a patient or an appointment through a
# national ID; it uses the phone-based /patient-bookings routes with a verified-PHONE credential (F2, redesign 2026-11-03)
_STAFF_BOOK = ("staff",)
_PHONE = ("service_patient",)

ROUTES: tuple[RouteSpec, ...] = (
    # ---- A: anonymous public read-only (the 13 routes verified by the P1-05 smoke test, plus root and lab slots) ----
    _a("GET", "/", "service banner"),
    _a("GET", "/health/live"),
    _a("GET", "/health", "discloses the database name: finding L2"),
    _a("GET", API + "/providers/current"),
    _a("GET", API + "/branches"),
    _a("GET", API + "/specialties"),
    _a("GET", API + "/services"),
    _a("GET", API + "/doctors"),
    _a("GET", API + "/slots"),
    _a("GET", API + "/appointments/lab/slots", "capacity slots; not in the 13 reviewed routes"),
    _a("GET", API + "/public/providers"),
    _a("GET", API + "/public/providers/{provider_id}/branches"),
    _a("GET", API + "/public/services/search"),
    _a("GET", API + "/public/doctors/search"),
    _a("GET", API + "/public/doctors/slots"),
    _a("GET", API + "/public/labs/slots", "Stage 3F-lab: one public laboratory branch, one day; ids and times only (no capacity)"),
    # ---- G: Global AI, anonymous POST. Enabled 2026-11-14 after the review items were closed: per-client rate limit (rate_limit.py), idle-expiring
    # capped sessions (state store), four read-only public MCP tools only (global_tools.py, MCP guard scope global:read), public response fields
    # reviewed for patient data (tests/security/test_global_ai_enabled.py). A new review item must DISABLE them again here. ----
    RouteSpec("POST", API + "/ai/global/sessions", "G", ("anonymous",), ("anonymous",), note="anonymous; rate limited; sessions expire and are capped"),
    RouteSpec("POST", API + "/ai/global/chat", "G", ("anonymous",), ("anonymous",), note="anonymous; rate limited; public read-only tools; no patient data"),
    # the images of the same anonymous conversation (reviewed 2026-12-26): belongs to the server-issued session only; own rate limit and size limit before the body is
    # parsed; reads and explains, stores nothing, names no tenant; a lab image is sent outside only with the operator's switch and the patient's agreement
    RouteSpec("POST", API + "/ai/global/chat/images", "G", ("anonymous",), ("anonymous",), note="anonymous; rate and size limited; needs a live Global session; nothing stored; no tenant"),
    # ---- L: login ----
    RouteSpec("POST", API + "/auth/login", "L", ("anonymous",), ("anonymous",), note="credentials plus tenant_key choose the membership"),
    RouteSpec("POST", API + "/platform/auth/login", "L", ("anonymous",), ("anonymous",), note="Platform Admin login: no tenant key, generic failure, audited"),
    RouteSpec("POST", API + "/auth/refresh", "L", ("anonymous",), ("anonymous",),
              note="Step 3: refresh token (HttpOnly cookie + CSRF header, or mobile body) is the credential; rotated, replay ends the session; throttled"),
    # ---- B: staff ----
    RouteSpec("GET", API + "/auth/me", "B", ("staff",), ("staff",), password_change_exempt=True),
    RouteSpec("POST", API + "/auth/change-password", "B", ("staff",), ("staff",), password_change_exempt=True,
              note="own password; needs the current password; ends a forced change"),
    RouteSpec("POST", API + "/auth/logout", "B", ("staff",), ("staff",), password_change_exempt=True, note="Step 3: ends the current session"),
    RouteSpec("POST", API + "/auth/logout-all", "B", ("staff",), ("staff",), password_change_exempt=True,
              note="Step 3: ends every session of the account, the current one included"),
    RouteSpec("GET", API + "/auth/sessions", "B", ("staff",), ("staff",), note="Step 3: own open sessions at this provider; no tokens"),
    RouteSpec("POST", API + "/admin/staff/{membership_id}/sessions/revoke", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES,
              note="Step 3: Provider Admin ends the sessions of a staff member of the same provider"),
    RouteSpec("POST", API + "/staff/patients/lookup", "B", ("staff",), ("staff",), roles=("doctor", "receptionist", "lab_staff"), permission=PATIENT_LOOKUP, note="P2-18"),
    RouteSpec("POST", API + "/appointments/lab", "B", ("staff",), ("staff",), roles=_BOOK_ROLES + ("lab_staff",),
              note="lab capacity booking; separate system, depends on P1-16 for data"),
    RouteSpec("POST", API + "/admin/working-hours", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=WORKING_HOURS_MANAGE, note="S2; P2-18"),
    RouteSpec("GET", API + "/admin/working-hours", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="S2"),
    RouteSpec("PATCH", API + "/admin/working-hours/{working_hour_id}", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=WORKING_HOURS_MANAGE, note="P3-09; P2-18"),
    RouteSpec("POST", API + "/admin/working-hours/{working_hour_id}/activate", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=WORKING_HOURS_MANAGE, note="P3-09; P2-18"),
    RouteSpec("POST", API + "/admin/working-hours/{working_hour_id}/deactivate", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=WORKING_HOURS_MANAGE, note="P3-09; P2-18"),
    RouteSpec("POST", API + "/admin/working-hours/generate-slots", "B", ("staff", "service"), ("staff", "service"), scopes=("slots:generate",),
              roles=_ADMIN_ROLES, note="S2; job identity of P5-14 later"),
    RouteSpec("POST", API + "/admin/working-hours/generate-lab-slots", "B", ("staff", "service"), ("staff", "service"),
              scopes=("slots:generate",), roles=_ADMIN_ROLES, note="laboratory times; same policy as generate-slots"),
    RouteSpec("POST", API + "/admin/branches", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("GET", API + "/admin/branches", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("GET", API + "/admin/branches/{branch_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("PATCH", API + "/admin/branches/{branch_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("POST", API + "/admin/branches/{branch_id}/activate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("POST", API + "/admin/branches/{branch_id}/deactivate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-05"),
    RouteSpec("POST", API + "/admin/staff", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-07"),
    RouteSpec("GET", API + "/admin/staff", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-07"),
    RouteSpec("POST", API + "/admin/staff/{membership_id}/activate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-07"),
    RouteSpec("POST", API + "/admin/staff/{membership_id}/deactivate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-07"),
    RouteSpec("POST", API + "/admin/staff/{membership_id}/reset-password", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-07"),
    RouteSpec("POST", API + "/admin/specialties", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("GET", API + "/admin/specialties", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("GET", API + "/admin/specialties/{specialty_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("PATCH", API + "/admin/specialties/{specialty_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("POST", API + "/admin/specialties/{specialty_id}/activate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("POST", API + "/admin/specialties/{specialty_id}/deactivate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06/P3-08"),
    RouteSpec("POST", API + "/admin/services", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("GET", API + "/admin/services", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("GET", API + "/admin/services/{service_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("PATCH", API + "/admin/services/{service_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("POST", API + "/admin/services/{service_id}/activate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("POST", API + "/admin/services/{service_id}/deactivate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("PUT", API + "/admin/services/{service_id}/specialties", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-08"),
    RouteSpec("POST", API + "/admin/doctors", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("GET", API + "/admin/doctors", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("GET", API + "/admin/doctors/{doctor_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("PATCH", API + "/admin/doctors/{doctor_id}", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("POST", API + "/admin/doctors/{doctor_id}/activate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("POST", API + "/admin/doctors/{doctor_id}/deactivate", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("PUT", API + "/admin/doctors/{doctor_id}/branches", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("PUT", API + "/admin/doctors/{doctor_id}/services", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P3-06"),
    RouteSpec("GET", API + "/admin/staff/{membership_id}/access", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P2-18"),
    RouteSpec("PUT", API + "/admin/staff/{membership_id}/permissions", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P2-18"),
    RouteSpec("PUT", API + "/admin/staff/{membership_id}/branches", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="P2-18"),
    RouteSpec("GET", API + "/staff/availability/working-hours", "B", ("staff",), ("staff",), roles=_VIEW_ROLES, permission=AVAILABILITY_VIEW, note="P3-12"),
    RouteSpec("GET", API + "/staff/availability/working-hours/{working_hour_id}/impact", "B", ("staff",), ("staff",), roles=_VIEW_ROLES, permission=AVAILABILITY_VIEW, note="P3-12"),
    RouteSpec("GET", API + "/staff/availability/slots", "B", ("staff",), ("staff",), roles=_VIEW_ROLES, permission=AVAILABILITY_VIEW, note="P3-12"),
    RouteSpec("POST", API + "/staff/availability/slots/block", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=SLOT_BLOCK, note="P3-12"),
    RouteSpec("POST", API + "/staff/availability/slots/unblock", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=SLOT_BLOCK, note="P3-12"),
    RouteSpec("POST", API + "/staff/availability/doctor-unavailability", "B", ("staff",), ("staff",), roles=_WH_ROLES, permission=DOCTOR_UNAVAILABLE, note="P3-13"),
    RouteSpec("GET", API + "/ai/debug/router", "B", ("staff",), (), roles=_ADMIN_ROLES, note="P2-16; disabled until platform admin exists"),
    # ---- B: staff patient records (Step 1 staff EHR read, 2026-11-22). Read-only; no Provider Admin, receptionist, service or AI access.
    # The access rule is in app/services/staff_ehr_service.py: doctor = verified care relationship; lab staff = lab reports only, with the
    # grant ehr.lab_report.view and only in granted branches. Every attempt is audited. ----
    RouteSpec("GET", API + "/staff/patients/{patient_id}/visits", "B", ("staff",), ("staff",), roles=("doctor",),
              note="EHR read: doctor with a care relationship"),
    # ---- B: human escalations of AI conversations (Step 2, 2026-11-22): this provider's only; codes and times, no patient data ----
    RouteSpec("GET", API + "/staff/ai/escalations", "B", ("staff",), ("staff",), roles=("provider_admin", "receptionist"),
              permission=AI_ESCALATION_MANAGE, note="Step 2"),
    RouteSpec("POST", API + "/staff/ai/escalations/{escalation_id}/acknowledge", "B", ("staff",), ("staff",),
              roles=("provider_admin", "receptionist"), permission=AI_ESCALATION_MANAGE, note="Step 2"),
    RouteSpec("POST", API + "/staff/ai/escalations/{escalation_id}/resolve", "B", ("staff",), ("staff",),
              roles=("provider_admin", "receptionist"), permission=AI_ESCALATION_MANAGE, note="Step 2"),
    # ---- B: booking analytics (Step 4, 2026-11-23): the own provider's appointment counts; Provider Admin only; counts, no identities ----
    RouteSpec("GET", API + "/analytics/appointments", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES, note="Step 4"),
    # ---- B: front-desk day list (Step 5, 2026-11-24): one day of the own provider; Provider Admin, or a receptionist with booking.view
    # (granted branches only); doctor and lab staff stay out (decision F1) ----
    RouteSpec("GET", API + "/staff/appointments/day", "B", ("staff",), ("staff",), roles=_BOOK_ROLES, permission=BOOKING_VIEW,
              note="Step 5"),
    # ---- B: clinical notes: enabled here since 2026-12-29 (reviewed for MedMind_1213_Integration), still OFF by CLINICAL_NOTES_ENABLED and
    # CLINICAL_NOTES_WORKFLOW_ENABLED (default false). Doctor role only (a Provider Admin passes a permission by role, so the role list is what
    # keeps the admin out); every route also needs the matching permission. ----
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/start", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_GENERATE, note="clinical notes; CLINICAL_NOTES_WORKFLOW_ENABLED"),
    RouteSpec("GET", API + "/staff/clinical-notes/consultations/{consultation_id}/notes", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_VIEW, note="clinical notes; CLINICAL_NOTES_WORKFLOW_ENABLED"),
    RouteSpec("GET", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_VIEW, note="clinical notes; CLINICAL_NOTES_WORKFLOW_ENABLED"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/edit", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_EDIT, note="clinical notes; CLINICAL_NOTES_WORKFLOW_ENABLED"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/speakers", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_GENERATE, note="clinical notes; the doctor says who spoke; the draft is made again"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/approve", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_APPROVE, note="clinical notes; CLINICAL_NOTES_APPROVAL_ENABLED; final one-action approval"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/reject", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_APPROVE, note="clinical notes; CLINICAL_NOTES_WORKFLOW_ENABLED"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents/{agent}/draft", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_GENERATE, note="supporting agents of an approved note; CLINICAL_NOTES_APPROVAL_ENABLED"),
    RouteSpec("GET", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents/{agent}", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_VIEW, note="supporting agents of an approved note; CLINICAL_NOTES_APPROVAL_ENABLED"),
    RouteSpec("GET", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents/coding-suggestions/search", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_VIEW, note="supporting agents of an approved note; CLINICAL_NOTES_APPROVAL_ENABLED"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents/referral/create", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_APPROVE, note="supporting agents of an approved note; CLINICAL_NOTES_APPROVAL_ENABLED"),
    RouteSpec("POST", API + "/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents/{agent}/{record_id}/{action}", "B", ("staff",), ("staff",),
              roles=("doctor",), permission=CLINICAL_NOTES_APPROVE, note="supporting agents of an approved note; CLINICAL_NOTES_APPROVAL_ENABLED"),
    # ---- B: consultation sessions (H4c Phase 1, 2026-12-07): enabled here, gated by CONSULTATION_SESSIONS_ENABLED
    # (default false). Doctor role only, each needs its clinical_notes grant. Separate from the note routes above (".../start" stays reserved for
    # SOAP note generation). No patient-consent route exists: the verified-patient credential cannot carry join_consultation yet. ----
    RouteSpec("POST", API + "/staff/consultation-sessions", "B", ("staff",), ("staff",), roles=("doctor",), permission=CLINICAL_NOTES_GENERATE,
              note="H4c; CONSULTATION_SESSIONS_ENABLED; open a persistent session"),
    RouteSpec("POST", API + "/staff/consultation-sessions/lookup", "B", ("staff",), ("staff",), roles=("doctor",), permission=CLINICAL_NOTES_VIEW,
              note="H4c; CONSULTATION_SESSIONS_ENABLED; ids in the body, never in the URL"),
    RouteSpec("GET", API + "/staff/consultation-sessions/{consultation_id}", "B", ("staff",), ("staff",), roles=("doctor",), permission=CLINICAL_NOTES_VIEW,
              note="H4c; CONSULTATION_SESSIONS_ENABLED"),
    RouteSpec("POST", API + "/staff/consultation-sessions/{consultation_id}/doctor-consent", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_GENERATE, note="H4c; CONSULTATION_SESSIONS_ENABLED; the doctor's own consent only"),
    RouteSpec("POST", API + "/staff/care-relationships/end", "B", ("staff",), ("staff",), roles=("doctor",), permission=CLINICAL_NOTES_VIEW,
              note="2026-12-29; CONSULTATION_SESSIONS_ENABLED; the doctor gives up his own access to a patient"),
    RouteSpec("POST", API + "/admin/care-relationships/approve", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES,
              note="2026-12-29; CONSULTATION_SESSIONS_ENABLED; a doctor's access to a patient who has earlier records; staff.manage is checked in the database"),
    RouteSpec("POST", API + "/admin/care-relationships/end", "B", ("staff",), ("staff",), roles=_ADMIN_ROLES,
              note="2026-12-29; CONSULTATION_SESSIONS_ENABLED; ends a doctor's access to a patient"),
    RouteSpec("POST", API + "/staff/consultation-sessions/{consultation_id}/close", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_GENERATE, note="H4c; CONSULTATION_SESSIONS_ENABLED; compare-and-set on revision"),
    # ---- B: consultation ROOM (MedMind online-consultation integration, 2026-12-07): enabled here, gated by
    # CONSULTATION_ROOM_ENABLED (default false). The doctor routes need the doctor role + the clinical_notes grant; the patient routes need a service
    # token PLUS a verified-phone credential carrying join_consultation (the existing service_patient path; booking scopes are reused). ----
    RouteSpec("POST", API + "/staff/consultation-sessions/{consultation_id}/room-token", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_GENERATE, note="room integration; CONSULTATION_ROOM_ENABLED; LiveKit token for the doctor of this session"),
    RouteSpec("GET", API + "/staff/consultation-sessions/{consultation_id}/transcript", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_VIEW, note="room integration; CONSULTATION_ROOM_ENABLED; the consented transcript"),
    RouteSpec("POST", API + "/staff/consultation-sessions/{consultation_id}/transcript/{utterance_seq}/correct", "B", ("staff",), ("staff",), roles=("doctor",),
              permission=CLINICAL_NOTES_GENERATE, note="room integration; CONSULTATION_ROOM_ENABLED; a speaker or text correction is a new row"),
    RouteSpec("POST", API + "/patient-consultations/{consultation_id}/room-token", "E", _PHONE, _PHONE, scopes=("booking:write",),
              note="room integration; CONSULTATION_ROOM_ENABLED; the verified patient of this consultation only"),
    RouteSpec("POST", API + "/patient-consultations/{consultation_id}/consent", "E", _PHONE, _PHONE, scopes=("booking:write",),
              note="room integration; CONSULTATION_ROOM_ENABLED; the patient's own consent or withdrawal"),
    RouteSpec("POST", API + "/patient-consultations/{consultation_id}/state", "E", _PHONE, _PHONE, scopes=("booking:read",),
              note="room integration; CONSULTATION_ROOM_ENABLED; open/consent state only"),
    RouteSpec("GET", "/consultation-ui/{asset}", "A", ("anonymous",), ("anonymous",),
              note="room integration; CONSULTATION_ROOM_ENABLED; static doctor/patient test pages (no secret, no data; the room routes authenticate)"),
    RouteSpec("GET", API + "/staff/patients/{patient_id}/clinical-notes", "B", ("staff",), ("staff",), roles=("doctor",),
              note="EHR read of APPROVED online-consultation SOAP notes; care relationship; 404 until CLINICAL_NOTES_APPROVAL_ENABLED"),
    RouteSpec("GET", API + "/staff/patients/{patient_id}/reports", "B", ("staff",), ("staff",), roles=("doctor", "lab_staff"),
              note="EHR read: doctor all reports; lab staff granted lab reports in granted branches"),
    RouteSpec("GET", API + "/staff/patients/{patient_id}/reports/lab/{report_id}", "B", ("staff",), ("staff",), roles=("doctor", "lab_staff"),
              note="EHR read: doctor; lab staff with the grant and the branch"),
    RouteSpec("GET", API + "/staff/patients/{patient_id}/reports/radiology/{report_id}", "B", ("staff",), ("staff",), roles=("doctor",),
              note="EHR read: doctor with a care relationship"),
    # ---- B: staff diagnostic analysis (Folder 20.3, decision D2): upload -> Diagnostic Agent -> ai_diagnostics. Doctor only, with
    # ehr.record.view and a verified care relationship (app/services/staff_ehr_service.py); audited ----
    RouteSpec("POST", API + "/staff/patients/{patient_id}/diagnostics/radiology", "B", ("staff",), ("staff",), roles=("doctor",),
              note="Folder 20.3: radiology analysis (brain_mri, kidney_ct, chest_xray) by a doctor with a care relationship"),
    RouteSpec("POST", API + "/staff/patients/{patient_id}/diagnostics/pathology", "B", ("staff",), ("staff",), roles=("doctor",),
              note="Folder 20.3: lab report analysis by a doctor with a care relationship"),
    # ---- E: booking and patient routes: staff, or a service with a verified patient credential ----
    RouteSpec("POST", API + "/appointments", "E", _STAFF_BOOK, ("staff",), scopes=("booking:write",), roles=_BOOK_ROLES, permission=BOOKING_CREATE),
    RouteSpec("POST", API + "/appointments/{appointment_reference}/cancel", "E", _STAFF_BOOK, ("staff",), scopes=("booking:write",), roles=_BOOK_ROLES, permission=BOOKING_CANCEL),
    RouteSpec("POST", API + "/appointments/{appointment_reference}/reschedule", "E", _STAFF_BOOK, ("staff",), scopes=("booking:write",), roles=_BOOK_ROLES, permission=BOOKING_RESCHEDULE),
    RouteSpec("GET", API + "/appointments/reference/{appointment_reference}", "E", _STAFF_BOOK, ("staff",), scopes=("booking:read",), roles=_BOOK_ROLES, permission=BOOKING_VIEW),
    RouteSpec("GET", API + "/appointments/patient/{patient_id}", "E", _STAFF_BOOK, ("staff",), scopes=("booking:read",), roles=_BOOK_ROLES, permission=BOOKING_VIEW),
    RouteSpec("POST", API + "/appointments/search-by-national-id", "E", _STAFF_BOOK, ("staff",), scopes=("booking:read",), roles=_BOOK_ROLES,
              note="national ID alone must never authorize this for a service", permission=BOOKING_VIEW),
    RouteSpec("POST", API + "/appointments/lookup", "E", _STAFF_BOOK, ("staff",), scopes=("booking:read",), roles=_BOOK_ROLES, permission=BOOKING_VIEW),
    RouteSpec("POST", API + "/patients/resolve", "E", _STAFF_BOOK, ("staff",), scopes=("patients:resolve",), roles=_BOOK_ROLES, permission=PATIENT_LOOKUP),
    RouteSpec("POST", API + "/patients/lookup", "E", _STAFF_BOOK, ("staff",), scopes=("patients:read",), roles=_BOOK_ROLES,
              note="national ID alone must never authorize this for a service", permission=PATIENT_LOOKUP),
    RouteSpec("PATCH", API + "/patients/{patient_id}/profile", "E", _STAFF_BOOK, ("staff",), scopes=("patients:write",), roles=_BOOK_ROLES),
    # ---- E (phone credential): the ONLY booking routes a service can use; each needs a verified-PHONE credential, never a national ID ----
    RouteSpec("POST", API + "/patient-bookings/confirm", "E", _PHONE, _PHONE, scopes=("booking:write",), note="book: the credential must be for the phone in the request"),
    RouteSpec("POST", API + "/patient-bookings/lab/confirm", "E", _PHONE, _PHONE, scopes=("booking:write",),
              note="L-1 lab book: the credential must be for the phone in the request; the p45 rule; a verified lab's own slot and tests"),
    RouteSpec("POST", API + "/patient-bookings/list", "E", _PHONE, _PHONE, scopes=("booking:read",), note="manage: only appointments whose own phone is the verified phone"),
    RouteSpec("POST", API + "/patient-bookings/profile", "E", _PHONE, _PHONE, scopes=("booking:read",), note="p45 book: the reusable name and language only for the national ID's own record with the verified phone, this provider"),
    RouteSpec("POST", API + "/patient-bookings/{appointment_reference}/cancel", "E", _PHONE, _PHONE, scopes=("booking:write",), note="manage: only an appointment tied to the verified phone"),
    RouteSpec("POST", API + "/patient-bookings/{appointment_reference}/reschedule", "E", _PHONE, _PHONE, scopes=("booking:write",), note="manage: only an appointment tied to the verified phone"),
    # ---- D: service ----
    RouteSpec("POST", API + "/ai/chat", "D", ("service",), ("service",), scopes=("ai:chat",)),
    RouteSpec("POST", API + "/ai/channel/chat", "D", ("service",), ("service",), scopes=("ai:chat",),
              note="voice / WhatsApp / mobile entry of the Global AI"),
    RouteSpec("POST", API + "/ai/chat-v2", "D", ("service",), ("service",), scopes=("ai:chat",)),
    RouteSpec("POST", API + "/ai/warmup", "D", ("service",), ("service",), scopes=("ai:chat",)),
    RouteSpec("POST", API + "/patient-verification/challenges", "D", ("service",), ("service",), scopes=("patients:verify",),
              note="F2: sends a one-time code to the phone on file; the answer never reveals whether a patient exists"),
    RouteSpec("POST", API + "/patient-verification/challenges/{challenge_id}/verify", "D", ("service",), ("service",), scopes=("patients:verify",),
              note="F2: exchanges the code for a short-lived verified-patient credential"),
    RouteSpec("POST", API + "/patient-verification/challenges/{challenge_id}/revoke", "D", ("service",), ("service",), scopes=("patients:verify",),
              note="F2: revokes a challenge or the credential it produced"),
    RouteSpec("POST", API + "/post-call/booking-confirmation", "D", ("service",), ("service",), scopes=("postcall:write",)),
    RouteSpec("POST", API + "/diagnostics/attachments", "D", ("service",), ("service",), scopes=("diagnostics:write",), note="S3; phase IP-2"),
    RouteSpec("POST", API + "/diagnostics/pathology-results", "D", ("service",), ("service",), scopes=("diagnostics:write",), note="S3; phase IP-2"),
    RouteSpec("POST", API + "/diagnostics/radiology-results", "D", ("service",), ("service",), scopes=("diagnostics:write",), note="S3; phase IP-2"),
    # Folder 20.3 chat workflow: the AI chat channel analyses an attachment it uploaded, and polls its status
    RouteSpec("POST", API + "/diagnostics/attachments/{attachment_id}/analysis", "D", ("service",), ("service",),
              scopes=("diagnostics:write",), note="Folder 20.3: analyse an uploaded attachment (radiology or pathology)"),
    RouteSpec("GET", API + "/diagnostics/attachments/{attachment_id}", "D", ("service",), ("service",),
              scopes=("diagnostics:write",), note="Folder 20.3: attachment status and report reference (no EHR link)"),
    # the diagnostic conversation (2026-12-26): same credential, scope and tenant rule as the two routes above; a turn handed to booking also needs ai:chat
    RouteSpec("POST", API + "/diagnostics/chat", "D", ("service",), ("service",), scopes=("diagnostics:write",),
              note="images recognised, explained and asked about; stores nothing unless DIAGNOSTIC_CHAT_STORE is on"),
    # Step 2 AI conversation storage (2026-11-22): the AI chat / voice channel asks for a human; codes only, no text
    RouteSpec("POST", API + "/ai/escalations", "D", ("service",), ("service",), scopes=("ai:escalate",),
              note="Step 2: opens one escalation of this provider's conversation (keyed hash of the session id)"),
    # ---- P: Platform Admin (a platform credential; no tenant; never clinical data) ----
    RouteSpec("GET", API + "/platform/auth/me", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("GET", API + "/platform/providers", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("GET", API + "/platform/providers/{provider_id}", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("PATCH", API + "/platform/providers/{provider_id}", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/publish", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/suspend", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/activate", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/deactivate", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/admins", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("GET", API + "/platform/providers/{provider_id}/admins", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/admins/{membership_id}/activate", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/admins/{membership_id}/deactivate", "P", ("platform_admin",), ("platform_admin",)),
    RouteSpec("GET", API + "/platform/audit", "P", ("platform_admin",), ("platform_admin",)),
    # ---- Accounts: one sign-in for every account type, password reset, patient accounts ----
    *(RouteSpec("POST", API + path, "L", ("anonymous",), ("anonymous",), note="throttled; generic refusals")
      for path in ("/auth/sign-in", "/auth/password/forgot", "/auth/password/reset", "/patient/auth/complete-registration")),
    RouteSpec("GET", API + "/patient/me", "C", ("patient_account",), ("patient_account",)),
    # the patient portal's online consultations: own sessions only; CONSULTATION_ROOM_ENABLED
    RouteSpec("GET", API + "/patient/consultations", "C", ("patient_account",), ("patient_account",)),
    RouteSpec("GET", API + "/patient/consultations/{consultation_id}", "C", ("patient_account",), ("patient_account",)),
    RouteSpec("POST", API + "/patient/consultations/{consultation_id}/room-token", "C", ("patient_account",), ("patient_account",)),
    RouteSpec("POST", API + "/patient/consultations/{consultation_id}/consent", "C", ("patient_account",), ("patient_account",)),
    *(RouteSpec("POST", API + "/patient/auth/" + name, "C", ("patient_account",), ("patient_account",))
      for name in ("change-password", "logout", "logout-all")),
    *(RouteSpec("POST", API + "/platform/auth/" + name, "P", ("platform_admin",), ("platform_admin",))
      for name in ("change-password", "logout", "logout-all")),
    RouteSpec("POST", API + "/platform/providers/{provider_id}/admins/{membership_id}/reset-password", "P",
              ("platform_admin",), ("platform_admin",)),
    RouteSpec("POST", API + "/staff/patients/registrations", "B", ("staff",), ("staff",), roles=_BOOK_ROLES,
              permission=PATIENT_LOOKUP, note="clinic-assisted patient account"),
    # ---- DOC: generated documentation, disabled in enforce mode ----
    RouteSpec("GET", "/docs", "DOC", ("anonymous",), ()),
    RouteSpec("GET", "/docs/oauth2-redirect", "DOC", ("anonymous",), ()),
    RouteSpec("GET", "/redoc", "DOC", ("anonymous",), ()),
    RouteSpec("GET", "/openapi.json", "DOC", ("anonymous",), ()),
)


def _index() -> dict[tuple[str, str], RouteSpec]:
    table: dict[tuple[str, str], RouteSpec] = {}
    for spec in ROUTES:
        key = (spec.method, spec.path)
        if key in table:
            raise ValueError(f"duplicate registry entry {key}")
        table[key] = spec
    return table


_TABLE = _index()
def _compile(path: str) -> "re.Pattern[str]":
    parts = ["[^/]+" if seg.startswith("{") and seg.endswith("}") else re.escape(seg) for seg in path.split("/")]
    return re.compile("^" + "/".join(parts) + "$")


_COMPILED = tuple((spec, _compile(spec.path)) for spec in ROUTES)


def header_only_today(spec: RouteSpec) -> bool:
    """True for routes that are protected by nothing but the public tenant header in the current code (S1, S2, S3)."""
    if spec.path.startswith(API + "/patient-bookings"):   # new routes: never reachable by the public header alone, in any mode
        return False
    return spec.cls in ("E", "D") or spec.path.startswith(API + "/admin/") or spec.path == API + "/ai/debug/router"


def lookup(method: str, template: str) -> RouteSpec | None:
    """Exact lookup by method and route template."""
    return _TABLE.get((method.upper(), template))


def classify_request(method: str, path: str) -> RouteSpec | None:
    """Find the spec for a concrete request path (used by the route guard). Literal paths win over parameterized ones."""
    method = method.upper()
    best: RouteSpec | None = None
    for spec, rx in _COMPILED:
        if spec.method == method and rx.match(path):
            if "{" not in spec.path:
                return spec
            best = best or spec
    return best


def enumerate_app_routes(app: Any) -> set[tuple[str, str]]:
    """(method, template) of every HTTP route of a FastAPI app, tolerant of FastAPI versions.

    Older versions expose plain routes; newer ones wrap included routers. Anything not recognised is returned as an
    ``("UNKNOWN", description)`` entry so a test fails closed instead of silently passing.
    """
    found: set[tuple[str, str]] = set()

    def walk(route: Any) -> None:
        if hasattr(route, "effective_route_contexts"):
            for ctx in route.effective_route_contexts():
                walk(ctx)
        elif hasattr(route, "path") and getattr(route, "methods", None):
            for method in route.methods:
                if method not in ("HEAD", "OPTIONS"):
                    found.add((method, str(route.path)))
        else:
            found.add(("UNKNOWN", f"{type(route).__name__} {getattr(route, 'path', '')}"))

    for route in app.routes:
        walk(route)
    return found


def compare_with_app(app: Any) -> dict[str, list[tuple[str, str]]]:
    """Differences between the registry and the real app: unclassified routes, stale registry rows, unknown route types."""
    real = enumerate_app_routes(app)
    unknown = sorted(r for r in real if r[0] == "UNKNOWN")
    real_http = {r for r in real if r[0] != "UNKNOWN"}
    registered = set(_TABLE)
    return {
        "unclassified": sorted(real_http - registered),
        "stale": sorted(registered - real_http),
        "unknown": unknown,
    }


def disabled_in_enforce() -> list[RouteSpec]:
    return [spec for spec in ROUTES if not spec.enabled]


def all_specs() -> Iterable[RouteSpec]:
    return ROUTES
