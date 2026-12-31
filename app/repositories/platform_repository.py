"""Storage for the Platform Admin feature: platform admins, providers (all states), provider admins, the platform audit and the
per-account security state (forced password change, lock-out). Nothing here commits unless its name says so; the service owns the
transaction, so a change and its audit row are always saved together."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.auth import ProviderMembership, UserAccount
from app.models.branch import Branch
from app.models.platform import PlatformAdmin, PlatformAuditLog, UserAccountSecurity
from app.models.provider import Provider
from app.models.staff_audit_log import PLATFORM_ACTOR_TYPES


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class PlatformRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ----------------------------------------------------------- unit of work
    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def flush(self) -> None:
        self.session.flush()

    # ---------------------------------------------------------- platform admins
    def get_admin(self, admin_id: UUID) -> PlatformAdmin | None:
        return self.session.get(PlatformAdmin, admin_id)

    def get_admin_by_user_id(self, user_id: UUID) -> PlatformAdmin | None:
        return self.session.scalar(select(PlatformAdmin).where(PlatformAdmin.user_id == user_id))

    def count_active_admins(self) -> int:
        return self.session.scalar(select(func.count()).select_from(PlatformAdmin).where(PlatformAdmin.is_active == True)) or 0  # noqa: E712

    def add_admin(self, admin: PlatformAdmin) -> PlatformAdmin:
        self.session.add(admin)
        self.session.flush()
        return admin

    # ---------------------------------------------------------------- providers
    def get_provider(self, provider_id: UUID) -> Provider | None:
        """A provider in ANY state (the catalog lookups only return active ones)."""
        return self.session.get(Provider, provider_id)

    def get_provider_by_tenant_key(self, tenant_key: str) -> Provider | None:
        return self.session.scalar(select(Provider).where(Provider.tenant_key == tenant_key))

    def get_provider_by_slug(self, slug: str) -> Provider | None:
        return self.session.scalar(select(Provider).where(Provider.slug == slug))

    def add_provider(self, provider: Provider) -> Provider:
        self.session.add(provider)
        self.session.flush()
        return provider

    def list_providers(
        self,
        *,
        sector_type: str | None,
        org_type: str | None,
        is_active: bool | None,
        verification_status: str | None,
        search: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Provider], int]:
        conditions = []
        if sector_type is not None:
            conditions.append(Provider.sector_type == sector_type)
        if org_type is not None:
            conditions.append(Provider.org_type == org_type)
        if is_active is not None:
            conditions.append(Provider.is_active == is_active)
        if verification_status is not None:
            conditions.append(Provider.verification_status == verification_status)
        if search:
            like = f"%{search.strip()}%"
            conditions.append(or_(Provider.name.ilike(like), Provider.tenant_key.ilike(like)))
        total = self.session.scalar(select(func.count()).select_from(Provider).where(*conditions)) or 0
        rows = list(
            self.session.scalars(
                select(Provider).where(*conditions).order_by(Provider.name, Provider.id).limit(limit).offset(offset)
            )
        )
        return rows, total

    def counts_for(self, provider_ids: list[UUID]) -> dict[UUID, tuple[int, int]]:
        """provider id -> (active branches, active Provider Admins whose account is also active). Counts only, no patient data."""
        if not provider_ids:
            return {}
        branches = dict(
            self.session.execute(
                select(Branch.provider_id, func.count())
                .where(Branch.provider_id.in_(provider_ids), Branch.is_active == True)  # noqa: E712
                .group_by(Branch.provider_id)
            ).all()
        )
        admins = dict(
            self.session.execute(
                select(ProviderMembership.provider_id, func.count())
                .join(UserAccount, UserAccount.id == ProviderMembership.user_id)
                .where(
                    ProviderMembership.provider_id.in_(provider_ids),
                    ProviderMembership.role == "provider_admin",
                    ProviderMembership.is_active == True,  # noqa: E712
                    UserAccount.is_active == True,  # noqa: E712
                )
                .group_by(ProviderMembership.provider_id)
            ).all()
        )
        return {pid: (int(branches.get(pid, 0)), int(admins.get(pid, 0))) for pid in provider_ids}

    # ---------------------------------------------------------- provider admins
    def list_provider_admins(self, provider_id: UUID) -> list[tuple[ProviderMembership, UserAccount]]:
        return list(
            self.session.execute(
                select(ProviderMembership, UserAccount)
                .join(UserAccount, UserAccount.id == ProviderMembership.user_id)
                .where(ProviderMembership.provider_id == provider_id, ProviderMembership.role == "provider_admin")
                .order_by(UserAccount.email)
            ).all()
        )

    def get_provider_admin_membership(
        self, *, provider_id: UUID, membership_id: UUID
    ) -> tuple[ProviderMembership, UserAccount] | None:
        row = self.session.execute(
            select(ProviderMembership, UserAccount)
            .join(UserAccount, UserAccount.id == ProviderMembership.user_id)
            .where(
                ProviderMembership.id == membership_id,
                ProviderMembership.provider_id == provider_id,
                ProviderMembership.role == "provider_admin",
            )
        ).first()
        return None if row is None else (row[0], row[1])

    # -------------------------------------------------------------------- audit
    def add_audit(self, row: PlatformAuditLog) -> None:
        self.session.add(row)
        self.session.flush()

    def list_audit(
        self,
        *,
        provider_id: UUID | None,
        action: str | None,
        since: datetime | None,
        until: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[list[PlatformAuditLog], int]:
        conditions = [PlatformAuditLog.actor_type.in_(PLATFORM_ACTOR_TYPES)]  # never staff or patient events
        if provider_id is not None:
            conditions.append(PlatformAuditLog.provider_id == provider_id)
        if action:
            conditions.append(PlatformAuditLog.action == action)
        if since is not None:
            conditions.append(PlatformAuditLog.created_at >= since)
        if until is not None:
            conditions.append(PlatformAuditLog.created_at < until)
        total = self.session.scalar(select(func.count()).select_from(PlatformAuditLog).where(*conditions)) or 0
        rows = list(
            self.session.scalars(
                select(PlatformAuditLog)
                .where(*conditions)
                .order_by(PlatformAuditLog.created_at.desc(), PlatformAuditLog.id)
                .limit(limit)
                .offset(offset)
            )
        )
        return rows, total


class AccountSecurityRepository:
    """Forced password change and lock-out, one row per account. Missing row = no restriction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def get(self, user_id: UUID) -> UserAccountSecurity | None:
        self.session.expire_all()
        return self.session.get(UserAccountSecurity, user_id)

    def _ensure(self, user_id: UUID, now: datetime) -> UserAccountSecurity:
        row = self.session.get(UserAccountSecurity, user_id)
        if row is not None:
            return row
        try:
            with self.session.begin_nested():
                row = UserAccountSecurity(
                    user_id=user_id, must_change_password=False, failed_login_count=0, updated_at=now
                )
                self.session.add(row)
                self.session.flush()
        except IntegrityError:
            row = self.session.get(UserAccountSecurity, user_id)
        return row

    def set_must_change(self, user_id: UUID, value: bool, now: datetime) -> None:
        row = self._ensure(user_id, now)
        row.must_change_password = value
        row.updated_at = now
        self.session.flush()

    def set_password_changed(self, user_id: UUID, now: datetime) -> None:
        row = self._ensure(user_id, now)
        row.must_change_password = False
        row.password_changed_at = now
        row.failed_login_count = 0
        row.locked_until = None
        row.updated_at = now
        self.session.flush()

    def is_locked(self, user_id: UUID, now: datetime) -> bool:
        row = self.get(user_id)
        return row is not None and row.locked_until is not None and utc(row.locked_until) > now

    def register_failure(self, user_id: UUID, now: datetime, *, max_attempts: int, lock_minutes: int) -> bool:
        """Count one wrong password with an atomic increment; lock the account when the limit is reached. True = locked now."""
        self._ensure(user_id, now)
        self.session.execute(
            update(UserAccountSecurity)
            .where(UserAccountSecurity.user_id == user_id)
            .values(failed_login_count=UserAccountSecurity.failed_login_count + 1, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        self.session.expire_all()
        row = self.session.get(UserAccountSecurity, user_id)
        if row.failed_login_count >= max_attempts:
            row.locked_until = now + timedelta(minutes=lock_minutes)
            row.failed_login_count = 0
            self.session.flush()
            return True
        return False

    def reset_failures(self, user_id: UUID, now: datetime) -> None:
        row = self.session.get(UserAccountSecurity, user_id)
        if row is not None and (row.failed_login_count or row.locked_until is not None):
            row.failed_login_count = 0
            row.locked_until = None
            row.updated_at = now
            self.session.flush()