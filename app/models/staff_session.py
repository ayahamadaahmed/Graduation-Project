"""Staff login sessions (feature adoption Step 3).

One row of ``staff_sessions`` per staff login. It belongs to exactly one membership of one provider and to that membership's
account (composite key (provider_id, membership_id, user_id) -> provider_memberships), and it ends at the latest at ``expires_at``
(absolute lifetime) or after ``idle_timeout_minutes`` without activity.
Every access token of the session names it (claim ``sid``), and every staff request checks that it is still open.

``staff_refresh_tokens`` holds the rotating refresh tokens of a session, ONLY as a keyed hash (HMAC-SHA256). A token is used once:
presenting a used token again outside a short concurrency window is treated as theft and ends the whole session.

No IP address, device text, token or password is stored. The tables are created by the reviewed SQL package
DB_FINAL/sql/p121_ss_*.sql, never by this module.
"""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

TRANSPORTS = ("cookie", "body")
REVOKE_REASONS = (
    "logout", "logout_all", "password_change", "password_reset", "deactivated", "idle_timeout", "expired", "refresh_reuse",
    "admin_revoke", "account_inactive", "transport_mismatch",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class StaffSession(Base):
    __tablename__ = "account_sessions"
    __table_args__ = (
        # the session's provider, membership AND account must be one membership row: a session can never name another provider's
        # membership, nor a membership of another account (target: the unique index ux_pm_provider_id_user of the SQL package)
        ForeignKeyConstraint(["provider_id", "membership_id", "user_id"],
                             ["accounts.staff_permissions.provider_id", "accounts.staff_permissions.id", "accounts.staff_permissions.user_id"],
                             name="fk_ss_membership_owner"),
        CheckConstraint(_in("transport", TRANSPORTS), name="ck_ss_transport"),
        CheckConstraint("idle_timeout_minutes BETWEEN 1 AND 30", name="ck_ss_idle"),
        CheckConstraint("expires_at > created_at", name="ck_ss_expiry"),
        CheckConstraint("DATEDIFF(MINUTE, created_at, expires_at) <= 720", name="ck_ss_max_lifetime"),
        CheckConstraint("last_activity_at >= created_at", name="ck_ss_activity"),
        CheckConstraint("last_refreshed_at IS NULL OR last_refreshed_at >= created_at", name="ck_ss_refreshed"),
        CheckConstraint("(revoked_at IS NULL AND revoke_reason IS NULL) OR (revoked_at IS NOT NULL AND " + _in("revoke_reason", REVOKE_REASONS) + ")",
                        name="ck_ss_revoked"),
        CheckConstraint("(transport = 'cookie' AND csrf_hash IS NOT NULL) OR (transport = 'body' AND csrf_hash IS NULL)",
                        name="ck_ss_csrf"),
        CheckConstraint("csrf_hash IS NULL OR (LEN(csrf_hash) = 64 AND csrf_hash NOT LIKE '%[^0-9a-f]%')", name="ck_ss_csrf_hash"),
        Index("ix_ss_user_open", "user_id", "revoked_at"),
        Index("ix_ss_membership_open", "provider_id", "membership_id", "revoked_at"),
        {"schema": "accounts", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.staff_accounts.id"), nullable=True)
    membership_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.staff_permissions.id"), nullable=True)
    provider_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=True)
    account_type: Mapped[str] = mapped_column(String(20), nullable=False, default="staff")   # staff / platform_admin / patient
    patient_account_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.patients.id"), nullable=True)
    transport: Mapped[str] = mapped_column(String(10), nullable=False)
    csrf_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idle_timeout_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)


class StaffRefreshToken(Base):
    __tablename__ = "account_refresh_tokens"
    __table_args__ = (
        CheckConstraint("expires_at > issued_at", name="ck_srt_expiry"),
        CheckConstraint("LEN(token_hash) = 64 AND token_hash NOT LIKE '%[^0-9a-f]%'", name="ck_srt_hash"),
        CheckConstraint("used_at IS NULL OR used_at >= issued_at", name="ck_srt_used"),
        CheckConstraint("replaced_by_id IS NULL OR used_at IS NOT NULL", name="ck_srt_replaced"),
        CheckConstraint("replaced_by_id IS NULL OR replaced_by_id <> id", name="ck_srt_not_self"),
        Index("ux_srt_token_hash", "token_hash", unique=True),
        Index("ix_srt_session", "session_id"),
        # at most ONE live (unused, not revoked) refresh token per session: the database itself refuses a second one
        Index("ux_srt_one_live", "session_id", unique=True,
              mssql_where=text("used_at IS NULL AND revoked_at IS NULL"), sqlite_where=text("used_at IS NULL AND revoked_at IS NULL")),
        {"schema": "accounts", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.account_sessions.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.account_refresh_tokens.id"), nullable=True)
