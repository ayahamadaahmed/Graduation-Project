"""What each account may do, derived from accounts.role_permissions (read on every request, so a change applies at once).

There are no individual grants: a staff member has exactly what their role has. A capability of the application is allowed only when
the role holds every database permission it needs AND the role is one the capability is meant for. No row, no access."""
from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

from app.models.auth import role_id_for

# the account types that may sign in (Lab Staff and Branch Admin keep their data but cannot sign in)
STAFF_ACCOUNT_ROLES = ("provider_admin", "receptionist", "doctor")

_ADMIN = "provider_admin"
_DESK = ("receptionist", _ADMIN)

# application code -> (database permissions required, roles it is meant for)
CAPABILITIES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "availability.view": (("appointments.read",), (*_DESK, "doctor")),
    "availability.slot.add": (("appointments.write",), _DESK),
    "availability.slot.block": (("appointments.write",), _DESK),
    "availability.doctor.unavailable": (("appointments.write",), _DESK),
    "availability.working_hours.manage": (("staff.manage",), (_ADMIN,)),
    "booking.view": (("appointments.read",), _DESK),
    "booking.create": (("appointments.write",), _DESK),
    "booking.cancel": (("appointments.write",), _DESK),
    "booking.reschedule": (("appointments.write",), _DESK),
    "patient.lookup": (("patients.read",), (*_DESK, "doctor")),     # a doctor: treated patients only
    "ehr.record.view": (("records.read",), ("doctor",)),            # treated patients only
    "ai.escalation.manage": (("appointments.write",), _DESK),
    "clinical_notes.view": (("records.read",), ("doctor",)),
    "clinical_notes.generate": (("records.read", "records.write"), ("doctor",)),
    "clinical_notes.edit": (("records.read", "records.write"), ("doctor",)),
    "clinical_notes.approve": (("records.read", "records.write"), ("doctor",)),
    "staff.manage": (("staff.manage",), (_ADMIN,)),
}

_permissions = table("permissions", column("id"), column("permission_code"), schema="accounts")
_role_permissions = table("role_permissions", column("role_id"), column("permission_id"), schema="accounts")


def role_permissions(session: Session, role: str) -> frozenset[str]:
    """The permission codes stored for a role ('provider_admin', 'doctor', 'receptionist', 'patient', 'platform_admin')."""
    statement = (
        select(_permissions.c.permission_code)
        .select_from(_permissions.join(_role_permissions, _role_permissions.c.permission_id == _permissions.c.id))
        .where(_role_permissions.c.role_id == role_id_for(role))
    )
    return frozenset(session.scalars(statement))


def capabilities(role: str, granted: frozenset[str]) -> frozenset[str]:
    if role not in STAFF_ACCOUNT_ROLES:
        return frozenset()
    return frozenset(
        code for code, (needed, roles) in CAPABILITIES.items() if role in roles and granted.issuperset(needed)
    )
