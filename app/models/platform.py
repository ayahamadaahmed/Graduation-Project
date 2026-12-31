"""Platform Admin accounts and per-account security state.

  accounts.platform_admins    who is a Platform Admin (a staff account); NOT a provider membership role
  accounts.account_security   per account: forced password change after a temporary password, and lock-out after repeated failures

Platform audit rows live in the shared audit table (see staff_audit_log.py).
"""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, event, select
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.staff_audit_log import PlatformAuditLog

__all__ = ["PlatformAdmin", "PlatformAuditLog", "UserAccountSecurity"]


class PlatformAdmin(Base):
    __tablename__ = "platform_admins"
    __table_args__ = {"schema": "accounts", "implicit_returning": False}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.staff_accounts.id"), nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserAccountSecurity(Base):
    """The staff rows of accounts.account_security. The table has its own ``id``; the application finds rows by ``user_id``,
    which is unique for staff, so that is what the mapping uses as the identity (patient rows have no user_id)."""

    __tablename__ = "account_security"

    __table_args__ = (
        CheckConstraint("failed_login_count >= 0", name="ck_uas_failed_count"),
        {"schema": "accounts", "implicit_returning": False},
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.staff_accounts.id"), primary_key=True, autoincrement=False
    )
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


@event.listens_for(PlatformAuditLog, "before_insert")
def _platform_actor(mapper, connection, row) -> None:
    """The database requires a platform admin actor to name both the account and the admin row; anything else is 'system'."""
    if row.actor_type not in (None, "platform_admin"):
        return
    if row.user_id is not None and row.platform_admin_id is None:
        row.platform_admin_id = connection.execute(
            select(PlatformAdmin.id).where(PlatformAdmin.user_id == row.user_id)
        ).scalar()
    if row.user_id is not None and row.platform_admin_id is not None:
        row.actor_type = "platform_admin"
        return
    if row.user_id is not None:
        row.safe_details = f"{row.safe_details or ''} by_user_id={row.user_id}".strip()[:1000]
    row.actor_type, row.user_id, row.platform_admin_id = "system", None, None
