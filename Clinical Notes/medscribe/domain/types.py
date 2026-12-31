"""Shared constrained types, limits and constants.

Identifiers are *opaque* strings supplied by the authenticated backend. The
agent never invents, parses or hardcodes them. The character whitelist keeps
them safe to embed in logs and prompts (no whitespace, quotes or control
characters) while still allowing UUIDs, integers-as-strings and SQL Server keys.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated

from pydantic import StringConstraints

SCHEMA_VERSION = "1.0"

# Bounds that keep cost and abuse potential predictable.
MAX_TRANSCRIPT_CHARS = 60_000
MAX_SEGMENT_CHARS = 4_000
MAX_SEGMENTS = 2_000
MAX_STATEMENT_CHARS = 2_000
MAX_QUOTE_CHARS = 500
MAX_CONTEXT_CHARS = 5_000

# Opaque identifier (tenant, patient, doctor, encounter, provider, note ...).
Ref = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_\-.:@]+$",
    ),
]

# Permissions the *backend* grants to the caller. Names are a proposal to be
# aligned with the RBAC model owned by the Backend & Security team.
PERM_GENERATE = "clinical_notes:generate"
PERM_VIEW = "clinical_notes:view"
PERM_EDIT = "clinical_notes:edit"
PERM_APPROVE = "clinical_notes:approve"

# Follow-up permissions (same proposal status as above). Proposing, deciding and viewing are separate grants.
PERM_FU_VIEW = "follow_ups:view"
PERM_FU_PROPOSE = "follow_ups:propose"
PERM_FU_DECIDE = "follow_ups:decide"

# Patient-history permissions (same proposal status). Searching a patient's history and indexing an approved note are separate grants.
PERM_HISTORY_VIEW = "patient_history:view"
PERM_HISTORY_INDEX = "patient_history:index"

# Outreach permissions (same proposal status). Preparing a draft, authorizing and sending it, and viewing are separate grants.
PERM_OUTREACH_VIEW = "outreach:view"
PERM_OUTREACH_PREPARE = "outreach:prepare"
PERM_OUTREACH_AUTHORIZE = "outreach:authorize"

# Voice permissions (same proposal status). Recording a consultation, reviewing its transcript and viewing it are separate grants.
PERM_VOICE_VIEW = "voice:view"
PERM_VOICE_RECORD = "voice:record"
PERM_VOICE_REVIEW = "voice:review"

# Doctor voice-reference permission (same proposal status): enroll, re-enroll, revoke, delete and view a doctor's OWN persistent voiceprint.
# One grant for all of it, because every one of these operations is already self-scoped to the caller's own doctor_ref (see voice_reference.py)
# -- there is no "someone else's voice profile" view to separate out the way patient-facing voice data needs voice:view vs voice:record to.
PERM_VOICE_REFERENCE_MANAGE = "voice_reference:manage"

# Referral permissions (same proposal status). Drafting, deciding (edit, approve, discard, cancel) and recording what happened to an approved
# referral (sent, accepted, declined, completed) are separate grants, and so is viewing.
PERM_REFERRAL_VIEW = "referrals:view"
PERM_REFERRAL_DRAFT = "referrals:draft"
PERM_REFERRAL_DECIDE = "referrals:decide"
PERM_REFERRAL_STATUS = "referrals:status"
PERM_CARE_PLAN_VIEW = "care_plans:view"
PERM_CARE_PLAN_DRAFT = "care_plans:draft"
PERM_CARE_PLAN_DECIDE = "care_plans:decide"
PERM_PATIENT_INSTRUCTIONS_VIEW = "patient_instructions:view"
PERM_PATIENT_INSTRUCTIONS_DRAFT = "patient_instructions:draft"
PERM_PATIENT_INSTRUCTIONS_DECIDE = "patient_instructions:decide"
PERM_CODING_VIEW = "coding:view"
PERM_CODING_DRAFT = "coding:draft"
PERM_CODING_DECIDE = "coding:decide"
PERM_TEMPLATES_VIEW = "templates:view"
PERM_POST_CONSULTATION_VIEW = "post_consultation:view"
PERM_POST_CONSULTATION_RUN = "post_consultation:run"
PERM_WORKSPACE_VIEW = "workspace:view"

# Patient permissions (same proposal status). Finding one's own patients and registering a (fictional, demo) patient are separate grants.
PERM_PATIENT_VIEW = "patients:view"
PERM_PATIENT_REGISTER = "patients:register"


def utcnow() -> datetime:
    """Timezone-aware UTC timestamp (naive datetimes are rejected by schemas)."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Random, non-sensitive identifier such as ``note_3f9a...``."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"
