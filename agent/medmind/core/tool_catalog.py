"""The one list of MCP tool names the booking agent knows, and what each group may do.

Every module that needs to know "is this tool a read", "may this be sent again after a reconnect", "does it act on a verified
patient" or "may it be traced with its arguments" reads it here, so the lists can no longer drift apart. Names only: no behaviour.
"""
from __future__ import annotations

# Provider catalog reads of ONE tenant. The first five are the only tools the language model may call directly (core.tools).
LLM_READ_TOOLS = frozenset({"get_provider_info", "list_specialties", "list_doctors", "list_services", "list_available_slots"})
CATALOG_READ_TOOLS = LLM_READ_TOOLS | {"get_working_hours"}

# Reads that need the verified patient's credential (never offered to the model).
PATIENT_READ_TOOLS = frozenset({"list_my_bookings", "get_verified_patient_profile"})

# The public, read-only tools of Global discovery. A Global conversation gets exactly these and nothing tenant-scoped.
GLOBAL_TOOL_NAMES = frozenset({
    "list_global_providers", "search_global_services", "search_global_doctors", "search_global_doctor_slots",
    "list_global_provider_branches",          # the public branch list of one provider (branch choice for laboratories)
    "search_global_lab_slots",
})

# Tools that only read. With ``raise_read_errors`` their failure is raised, so it can never be taken for an answer ("no appointments").
READ_TOOLS = CATALOG_READ_TOOLS | PATIENT_READ_TOOLS | GLOBAL_TOOL_NAMES

# Called ONCE more on a new session after the MCP server restarted. Only an idempotent catalog read qualifies: a booking, cancellation,
# reschedule, patient write or verification-code call is never sent again automatically.
REPLAY_SAFE_TOOLS = CATALOG_READ_TOOLS | GLOBAL_TOOL_NAMES

# What core.catalog_cache may keep for a few minutes: who and what exists. Never a free time ("..._slots"), a booking or anything of a patient.
CACHEABLE_TOOLS = frozenset({"list_global_providers", "list_global_provider_branches", "search_global_services", "search_global_doctors",
                             "get_provider_info", "list_specialties", "list_doctors", "list_services", "get_working_hours"})

# Tools that act on one verified PHONE. Only the agent's own code passes the credential to these (core.tool_executor); the model
# never sees or chooses it and no other tool ever receives it.
PATIENT_BOUND_TOOLS = frozenset({"confirm_patient_booking", "confirm_patient_lab_booking", "get_verified_patient_profile",
                                 "list_my_bookings", "cancel_my_booking", "reschedule_my_booking"})

# Tools whose arguments are public catalog data (ids, dates, search words): the only ones a test trace may record with arguments.
PUBLIC_ARGUMENT_TOOLS = GLOBAL_TOOL_NAMES
