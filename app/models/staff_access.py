"""Staff permissions and branch scope (P2-18, decisions D-R1 and D-R2). Two new tables; nothing existing is altered.

  staff_permissions    which permission codes the Provider Admin granted to a staff membership (default deny: no row = no permission)
  staff_branch_access  which branches the Provider Admin granted to a staff membership (default deny: no row = sees nothing)

A grant is never deleted: revoking sets ``revoked_at`` (the history stays). A filtered unique index allows one ACTIVE grant per
(membership, permission) and per (membership, branch). A Provider Admin has no rows: they hold every permission on every branch of
their own provider by role. Nobody changes their own grants."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StaffPermission(Base):
    __tablename__ = "staff_permissions"

    __table_args__ = (
        Index("ux_sp_active", "membership_id", "permission_code", unique=True,
              mssql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL")),
        Index("ix_sp_provider_membership", "provider_id", "membership_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("booking_ai.providers.id"), nullable=False)
    membership_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("accounts.staff_permissions.id"), nullable=False)
    permission_code: Mapped[str] = mapped_column(String(60), nullable=False)
    granted_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StaffBranchAccess(Base):
    __tablename__ = "staff_branch_access"

    __table_args__ = (
        Index("ux_sba_active", "membership_id", "branch_id", unique=True,
              mssql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL")),
        Index("ix_sba_provider_membership", "provider_id", "membership_id"),
        {"schema": "accounts", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=False)
    membership_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.staff_permissions.id"), nullable=False)
    branch_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.branches.id"), nullable=False)
    granted_by_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)