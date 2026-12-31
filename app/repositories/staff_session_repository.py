"""Storage of staff login sessions and their refresh tokens (feature adoption Step 3).

Nothing here commits unless its name says so: the service owns the transaction, so a change and its audit row are saved together.
Every state change that two requests could race on (using a refresh token, ending a session, recording activity) is ONE
conditional UPDATE whose WHERE clause holds the precondition; the caller reads the row count to learn whether it won.
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.auth import ProviderMembership, UserAccount
from app.models.patient import Patient
from app.models.platform import PlatformAdmin
from app.models.provider import Provider
from app.models.staff_audit_log import StaffAuditLog
from app.models.staff_session import StaffRefreshToken, StaffSession


class StaffSessionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ----------------------------------------------------------- unit of work
    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def flush(self) -> None:
        self.session.flush()

    def add(self, row) -> None:
        self.session.add(row)

    def add_audit(self, row: StaffAuditLog) -> None:
        self.session.add(row)

    # ------------------------------------------------------------------ reads
    def get_session(self, session_id: UUID) -> StaffSession | None:
        """Always read from the database (never an identity-map copy): another request may have ended the session."""
        return self.session.scalars(
            select(StaffSession).where(StaffSession.id == session_id).execution_options(populate_existing=True)
        ).first()

    def get_token_by_hash(self, token_hash: str) -> StaffRefreshToken | None:
        return self.session.scalars(
            select(StaffRefreshToken).where(StaffRefreshToken.token_hash == token_hash).execution_options(populate_existing=True)
        ).first()

    def get_token(self, token_id: UUID) -> StaffRefreshToken | None:
        return self.session.scalars(
            select(StaffRefreshToken).where(StaffRefreshToken.id == token_id).execution_options(populate_existing=True)
        ).first()

    def get_user(self, user_id: UUID) -> UserAccount | None:
        return self.session.scalars(
            select(UserAccount).where(UserAccount.id == user_id).execution_options(populate_existing=True)
        ).first()

    def get_membership(self, *, provider_id: UUID, membership_id: UUID) -> ProviderMembership | None:
        """The membership only if it belongs to this provider (tenant-bound: another provider's id is simply not found)."""
        return self.session.scalars(
            select(ProviderMembership)
            .where(ProviderMembership.id == membership_id, ProviderMembership.provider_id == provider_id)
            .execution_options(populate_existing=True)
        ).first()

    def get_provider(self, provider_id: UUID) -> Provider | None:
        return self.session.scalars(
            select(Provider).where(Provider.id == provider_id).execution_options(populate_existing=True)
        ).first()

    def get_platform_admin(self, user_id: int) -> PlatformAdmin | None:
        return self.session.scalars(
            select(PlatformAdmin).where(PlatformAdmin.user_id == user_id).execution_options(populate_existing=True)
        ).first()

    def get_patient(self, patient_id: int) -> Patient | None:
        return self.session.scalars(
            select(Patient).where(Patient.id == patient_id).execution_options(populate_existing=True)
        ).first()

    def list_open(self, *, user_id: UUID, provider_id: UUID, now: datetime) -> list[StaffSession]:
        """Open sessions of one user AT ONE PROVIDER (sessions at other providers are not shown: tenant isolation)."""
        return list(
            self.session.scalars(
                select(StaffSession)
                .where(
                    StaffSession.user_id == user_id,
                    StaffSession.provider_id == provider_id,
                    StaffSession.revoked_at.is_(None),
                    StaffSession.expires_at > now,
                )
                .order_by(StaffSession.created_at.desc())
                .limit(100)
            )
        )

    # ---------------------------------------------------------------- changes
    def consume_token(self, *, token_id: UUID, now: datetime) -> bool:
        """Mark a refresh token used, only if nobody else did first. True = this caller won the token."""
        result = self.session.execute(
            update(StaffRefreshToken)
            .where(
                StaffRefreshToken.id == token_id,
                StaffRefreshToken.used_at.is_(None),
                StaffRefreshToken.revoked_at.is_(None),
                StaffRefreshToken.expires_at > now,
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def set_replaced_by(self, *, token_id: UUID, replacement_id: UUID) -> None:
        self.session.execute(
            update(StaffRefreshToken)
            .where(StaffRefreshToken.id == token_id, StaffRefreshToken.used_at.is_not(None))
            .values(replaced_by_id=replacement_id)
            .execution_options(synchronize_session=False)
        )

    def mark_refreshed(self, *, session_id: UUID, now: datetime) -> bool:
        result = self.session.execute(
            update(StaffSession)
            .where(StaffSession.id == session_id, StaffSession.revoked_at.is_(None))
            .values(last_refreshed_at=now)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def touch(self, *, session_id: UUID, now: datetime, older_than: datetime) -> bool:
        """Record activity at most once per interval: only if the last record is older than ``older_than``."""
        result = self.session.execute(
            update(StaffSession)
            .where(
                StaffSession.id == session_id,
                StaffSession.revoked_at.is_(None),
                StaffSession.last_activity_at < older_than,
            )
            .values(last_activity_at=now)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def revoke(self, *conditions, now: datetime, reason: str) -> int:
        """End every OPEN session matching ``conditions`` and void their unused refresh tokens. Returns how many sessions ended."""
        open_ids = select(StaffSession.id).where(*conditions, StaffSession.revoked_at.is_(None))
        self.session.execute(
            update(StaffRefreshToken)
            .where(
                StaffRefreshToken.session_id.in_(open_ids.scalar_subquery()),
                StaffRefreshToken.revoked_at.is_(None),
                StaffRefreshToken.used_at.is_(None),
            )
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        )
        result = self.session.execute(
            update(StaffSession)
            .where(*conditions, StaffSession.revoked_at.is_(None))
            .values(revoked_at=now, revoke_reason=reason)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount or 0
