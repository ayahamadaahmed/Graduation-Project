"""Audit rows of staff and platform actions, both in accounts.account_audit_logs. The database makes the table append-only."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, Integer, String, Table, event
from sqlalchemy.orm import synonym

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


account_audit_logs = Table(
    "account_audit_logs",
    Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("actor_type", String(20), nullable=False),
    Column("user_id", Integer),
    Column("patient_account_id", Integer),
    Column("membership_id", Integer),
    Column("provider_id", Integer),
    Column("patient_id", Integer),  # nullable: denied or not-found operations may not resolve a patient
    Column("platform_admin_id", Integer),
    Column("action", String(100), nullable=False),
    Column("resource_type", String(50), nullable=False),
    Column("resource_id", String(100)),  # never a National ID, phone, e-mail or message content
    Column("outcome", String(30), nullable=False),
    Column("safe_details", String(1000)),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),  # no database default
    CheckConstraint("outcome IN ('success','not_found','denied','error')", name="ck_account_audit_outcome"),
    schema="accounts",
    implicit_returning=False,
)


class StaffAuditLog(Base):
    """A staff action inside one provider."""

    __table__ = account_audit_logs


@event.listens_for(StaffAuditLog, "before_insert")
def _staff_actor(mapper, connection, row) -> None:
    if row.actor_type is None:
        row.actor_type = "staff"


class PlatformAuditLog(Base):
    """A platform action. Listing these must filter on actor_type, because the table is shared with staff and patient events."""

    __table__ = account_audit_logs

    actor_user_id = synonym("user_id")
    details = synonym("safe_details")


PLATFORM_ACTOR_TYPES = ("platform_admin", "system")
