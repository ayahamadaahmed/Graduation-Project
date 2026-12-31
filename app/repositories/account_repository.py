"""Storage used by sign-in, password and registration flows that both staff and patient accounts share. Nothing here commits
unless its name says so."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, column, func, insert, select, table, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.account_challenge import AccountAuthChallenge as Challenge
from app.models.auth import ProviderMembership, UserAccount
from app.models.patient import Patient
from app.models.platform import PlatformAdmin
from app.models.provider import Provider
from app.models.staff_audit_log import account_audit_logs

_patient_security = table(
    "account_security",
    column("patient_account_id"),
    column("must_change_password"),
    column("password_changed_at", DateTime(timezone=True)),
    column("failed_login_count"),
    column("locked_until", DateTime(timezone=True)),
    column("updated_at", DateTime(timezone=True)),
    schema="accounts",
)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PatientSecurityRepository:
    """Lock-out and password change time of patient accounts (same table as staff, found by patient_account_id). The method
    names are those of AccountSecurityRepository, so the session and sign-in code can use either."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def get(self, patient_id: int):
        t = _patient_security
        return self.session.execute(
            select(t.c.failed_login_count, t.c.locked_until, t.c.password_changed_at, t.c.must_change_password)
            .where(t.c.patient_account_id == patient_id)
        ).first()

    def _ensure(self, patient_id: int, now: datetime) -> None:
        if self.get(patient_id) is not None:
            return
        try:
            with self.session.begin_nested():
                self.session.execute(insert(_patient_security).values(
                    patient_account_id=patient_id, must_change_password=False, failed_login_count=0, updated_at=now))
        except IntegrityError:
            pass  # another request created it

    def _set(self, patient_id: int, **values) -> None:
        self.session.execute(
            update(_patient_security).where(_patient_security.c.patient_account_id == patient_id).values(**values))

    def is_locked(self, patient_id: int, now: datetime) -> bool:
        row = self.get(patient_id)
        return row is not None and row.locked_until is not None and _utc(row.locked_until) > now

    def register_failure(self, patient_id: int, now: datetime, *, max_attempts: int, lock_minutes: int) -> bool:
        self._ensure(patient_id, now)
        self._set(patient_id, failed_login_count=_patient_security.c.failed_login_count + 1, updated_at=now)
        row = self.get(patient_id)
        if row.failed_login_count >= max_attempts:
            self._set(patient_id, failed_login_count=0, locked_until=now + timedelta(minutes=lock_minutes))
            return True
        return False

    def reset_failures(self, patient_id: int, now: datetime) -> None:
        row = self.get(patient_id)
        if row is not None and (row.failed_login_count or row.locked_until is not None):
            self._set(patient_id, failed_login_count=0, locked_until=None, updated_at=now)

    def set_password_changed(self, patient_id: int, now: datetime) -> None:
        self._ensure(patient_id, now)
        self._set(patient_id, must_change_password=False, password_changed_at=now, failed_login_count=0, locked_until=None,
                  updated_at=now)


class AccountRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    # ------------------------------------------------------------------ accounts
    def staff_by_email(self, email: str) -> UserAccount | None:
        return self.session.scalar(select(UserAccount).where(UserAccount.email == email).execution_options(populate_existing=True))

    def staff_by_id(self, user_id: int) -> UserAccount | None:
        return self.session.scalar(select(UserAccount).where(UserAccount.id == user_id).execution_options(populate_existing=True))

    def patient_login_by_email(self, email: str) -> Patient | None:
        """Only a VERIFIED e-mail is a login e-mail (contact e-mails may be shared, for example by a family)."""
        return self.session.scalar(
            select(Patient).where(Patient.email == email, Patient.email_verified_at.is_not(None))
            .execution_options(populate_existing=True))

    def patient_by_id(self, patient_id: int) -> Patient | None:
        return self.session.scalar(select(Patient).where(Patient.id == patient_id).execution_options(populate_existing=True))

    def platform_admin(self, user_id: int) -> PlatformAdmin | None:
        return self.session.scalar(select(PlatformAdmin).where(PlatformAdmin.user_id == user_id))

    def memberships(self, user_id: int) -> list[tuple[ProviderMembership, Provider]]:
        """Active memberships at active providers."""
        rows = self.session.execute(
            select(ProviderMembership, Provider).join(Provider, Provider.id == ProviderMembership.provider_id)
            .where(ProviderMembership.user_id == user_id, ProviderMembership.is_active == True,  # noqa: E712
                   Provider.is_active == True)  # noqa: E712
            .order_by(Provider.id)
            .execution_options(populate_existing=True))
        return [(row[0], row[1]) for row in rows]

    def provider_by_id(self, provider_id: int) -> Provider | None:
        return self.session.scalar(select(Provider).where(Provider.id == provider_id))

    # ---------------------------------------------------------------- challenges
    def add_challenge(self, challenge: Challenge) -> None:
        self.session.add(challenge)
        self.session.flush()

    def challenge_by_hash(self, token_hash: str) -> Challenge | None:
        return self.session.scalar(
            select(Challenge).where(Challenge.token_hash == token_hash).execution_options(populate_existing=True))

    def _owner(self, user_id: int | None, patient_id: int | None):
        return Challenge.user_id == user_id if user_id is not None else Challenge.patient_account_id == patient_id

    def revoke_pending(self, *, purpose: str, user_id: int | None = None, patient_id: int | None = None) -> None:
        self.session.execute(
            update(Challenge).where(self._owner(user_id, patient_id), Challenge.purpose == purpose, Challenge.status == "pending")
            .values(status="revoked").execution_options(synchronize_session=False))

    def count_since(self, *, purpose: str, since: datetime, user_id: int | None = None, patient_id: int | None = None) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Challenge)
            .where(self._owner(user_id, patient_id), Challenge.purpose == purpose, Challenge.created_at >= since)) or 0

    def consume(self, *, challenge_id: int, now: datetime) -> bool:
        """pending and unexpired -> consumed, exactly once."""
        result = self.session.execute(
            update(Challenge).where(Challenge.id == challenge_id, Challenge.status == "pending", Challenge.expires_at > now)
            .values(status="consumed", consumed_at=now).execution_options(synchronize_session=False))
        return result.rowcount == 1

    # --------------------------------------------------------------------- audit
    def audit(self, *, actor_type: str, action: str, resource_type: str, outcome: str, resource_id: str | None = None,
              user_id: int | None = None, patient_account_id: int | None = None, membership_id: int | None = None,
              provider_id: int | None = None, platform_admin_id: int | None = None, patient_id: int | None = None) -> None:
        """One audit row. Never an e-mail, a password, a token, a national ID or a phone number."""
        self.session.execute(insert(account_audit_logs).values(
            actor_type=actor_type, user_id=user_id, patient_account_id=patient_account_id, membership_id=membership_id,
            provider_id=provider_id, platform_admin_id=platform_admin_id, patient_id=patient_id, action=action[:100],
            resource_type=resource_type, resource_id=resource_id, outcome=outcome, created_at=datetime.now(timezone.utc)))
