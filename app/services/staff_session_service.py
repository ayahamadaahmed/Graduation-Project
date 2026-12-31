"""Staff login sessions: issue, refresh (rotation with replay detection), per-request check and revocation (feature adoption Step 3).

It EXTENDS the existing staff authentication and replaces none of it: the access token is still the 15-minute staff JWT, and every
request still re-reads the account, the membership, the role and the grants. What this adds is a server-side session that every
access token names (claim ``sid``), so a login can be ended before its access token expires, and a refresh token so the browser or
the mobile app can get a new access token without the password.

Rules (decisions of 23 Nov 2026):
  * idle timeout 30 minutes and absolute lifetime 12 hours at most, both enforced here, on the server; a role may be stricter
    (STAFF_SESSION_IDLE_MINUTES_BY_ROLE, STAFF_SESSION_MAX_HOURS_BY_ROLE), never looser;
  * a refresh token is stored only as a keyed hash and is used ONCE. Using a used token again ends the whole session (theft
    signal), except inside a short window (STAFF_REFRESH_REUSE_GRACE_SECONDS) while its replacement is still unused: two tabs that
    refreshed at the same moment get 409 and no token instead of being logged out;
  * the browser receives the refresh token only in an HttpOnly cookie, plus a CSRF token (double submit, stored as a hash); the
    mobile app receives it in the response body and sends it in the request body. A token is accepted only the way it was issued;
  * a password change ends every session of the account, the current one included; a reset by a Provider Admin ends every session of
    the account; deactivating a membership ends its sessions; an inactive account, membership or provider ends a session when seen.

Off unless STAFF_SESSIONS_ENABLED=true: then nothing here runs and staff authentication behaves exactly as before. Never logged or
stored: a refresh token, a CSRF token, an access token, a password.
"""
from __future__ import annotations

import functools
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.core.config import Settings
from app.models.staff_audit_log import PlatformAuditLog, StaffAuditLog
from app.models.staff_session import REVOKE_REASONS, StaffRefreshToken, StaffSession
from app.security.role_access import STAFF_ACCOUNT_ROLES
from app.security.staff_context import StaffContext
from app.repositories.account_repository import PatientSecurityRepository
from app.security.tokens import read_secret
from app.services.staff_access_service import ALLOWED_STAFF_ROLES

TRANSPORT_COOKIE = "cookie"
TRANSPORT_BODY = "body"
MAX_IDLE_MINUTES = 30
MAX_LIFETIME_HOURS = 12
TOUCH_INTERVAL = timedelta(seconds=60)
_TOKEN_FORMAT = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
# who may be the target of a Provider Admin's revoke (same rule as the other staff-management actions)
_ADMIN_MANAGEABLE_ROLES = ("receptionist", "doctor", "lab_staff")


class RoleLimitError(ValueError):
    """A per-role session limit setting is malformed. The message names the problem, never a secret."""


def parse_role_limits(value: str | None, *, ceiling: int) -> dict[str, int]:
    """``"doctor=15,lab_staff=20"`` -> {"doctor": 15, "lab_staff": 20}. Each value 1..ceiling; known staff roles only."""
    limits: dict[str, int] = {}
    if value is None or not value.strip():
        return limits
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        role, sep, number = part.partition("=")
        role, number = role.strip(), number.strip()
        if not sep or role not in ALLOWED_STAFF_ROLES:
            raise RoleLimitError(f"unknown staff role or malformed entry: {part[:40]!r}")
        if role in limits:
            raise RoleLimitError(f"role listed twice: {role}")
        if not number.isdigit() or not 1 <= int(number) <= ceiling:
            raise RoleLimitError(f"the limit for {role} must be a whole number from 1 to {ceiling}")
        limits[role] = int(number)
    return limits


def _error(code: int, error: str, message: str, *, bearer: bool = False) -> HTTPException:
    return HTTPException(
        status_code=code,
        detail={"code": error, "message": message},
        headers={"WWW-Authenticate": "Bearer"} if bearer else None,
    )


def _invalid_refresh() -> HTTPException:
    # one answer for every refusal of a refresh token: unknown, ended, expired, reused, wrong transport (no oracle)
    return _error(401, "INVALID_REFRESH_TOKEN", "The session has ended. Please sign in again.")


def _session_ended() -> HTTPException:
    return _error(401, "STAFF_SESSION_ENDED", "The staff session has ended. Please sign in again.", bearer=True)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _atomic(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.repository.rollback()
            raise

    return wrapper


@dataclass(frozen=True)
class IssuedSession:
    session_id: UUID
    transport: str
    refresh_token: str = ""
    csrf_token: str | None = None
    refresh_expires_at: datetime | None = None
    session_expires_at: datetime | None = None

    def __repr__(self) -> str:  # never print a token
        return f"IssuedSession(session_id={self.session_id}, transport={self.transport})"


@dataclass(frozen=True)
class RefreshedSession:
    session_id: int
    transport: str
    user_id: int | None
    membership_id: int | None
    provider_id: int | None
    role: str
    account_type: str = "staff"
    patient_id: int | None = None
    platform_admin_id: int | None = None
    refresh_token: str = ""
    refresh_expires_at: datetime | None = None
    session_expires_at: datetime | None = None

    def __repr__(self) -> str:
        return f"RefreshedSession(session_id={self.session_id}, transport={self.transport})"


class StaffSessionService:
    def __init__(self, repository, *, settings: Settings, security=None, clock=None) -> None:
        self.repository = repository
        self.settings = settings
        # optional: user_account_security (lock-out, password_changed_at); read only when ACCOUNT_SECURITY_ENABLED is true
        self.security = security
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ----------------------------------------------------------------- helpers
    @property
    def enabled(self) -> bool:
        return bool(getattr(self.settings, "staff_sessions_enabled", False))

    def require_enabled(self) -> None:
        if not self.enabled:
            raise _error(503, "STAFF_SESSIONS_DISABLED", "Staff sessions are not enabled on this server.")

    def _now(self) -> datetime:
        return _utc(self._clock())

    def now(self) -> datetime:
        return self._now()

    def _key(self, label: bytes) -> bytes:
        secret = read_secret(self.settings.jwt_secret_key, "JWT_SECRET_KEY")
        return hmac.new(secret.encode("utf-8"), b"medmind-staff-session-v1:" + label, hashlib.sha256).digest()

    def hash_refresh_token(self, token: str) -> str:
        return hmac.new(self._key(b"refresh"), token.encode("utf-8"), hashlib.sha256).hexdigest()

    def hash_csrf_token(self, token: str) -> str:
        return hmac.new(self._key(b"csrf"), token.encode("utf-8"), hashlib.sha256).hexdigest()

    def limits_for(self, role: str) -> tuple[int, int]:
        """(idle minutes, absolute lifetime minutes) for a role: the global values, or a stricter per-role value."""
        idle = min(int(self.settings.staff_session_idle_minutes), MAX_IDLE_MINUTES)
        hours = min(int(self.settings.staff_session_max_hours), MAX_LIFETIME_HOURS)
        idle = min(idle, parse_role_limits(self.settings.staff_session_idle_minutes_by_role, ceiling=MAX_IDLE_MINUTES).get(role, idle))
        hours = min(hours, parse_role_limits(self.settings.staff_session_max_hours_by_role, ceiling=MAX_LIFETIME_HOURS).get(role, hours))
        return idle, hours * 60

    def _token_expiry(self, session: StaffSession, now: datetime) -> datetime:
        # after a refresh, activity can continue at most for one access token's life, then the idle limit runs: beyond that the
        # session is idle anyway, so the token need not live longer
        bound = now + timedelta(minutes=session.idle_timeout_minutes + int(self.settings.jwt_access_token_minutes))
        return min(_utc(session.expires_at), bound)

    def _audit(self, *, provider_id: UUID, user_id: UUID, membership_id: UUID, action: str, outcome: str,
               resource_type: str = "staff_session", resource_id: str | None = None) -> None:
        self.repository.add_audit(
            StaffAuditLog(
                provider_id=provider_id, user_id=user_id, membership_id=membership_id, patient_id=None,
                action=action[:100], resource_type=resource_type, resource_id=resource_id, outcome=outcome,
            )
        )

    def _audit_session(self, session: StaffSession, action: str, outcome: str) -> None:
        if session.account_type == "staff":
            self._audit(provider_id=session.provider_id, user_id=session.user_id, membership_id=session.membership_id,
                        action=action, outcome=outcome, resource_id=str(session.id))
        elif session.account_type == "platform_admin":
            self.repository.add_audit(PlatformAuditLog(
                actor_user_id=session.user_id, action=action[:100], resource_type="platform_session",
                resource_id=str(session.id), outcome=outcome, created_at=self._now()))
        else:
            self.repository.add_audit(StaffAuditLog(
                actor_type="patient", patient_account_id=session.patient_account_id, action=action[:100],
                resource_type="account_session", resource_id=str(session.id), outcome=outcome))

    def _identity(self, session: StaffSession) -> tuple[str, int | None] | None:
        """(role, platform admin id) while the account behind the session may still sign in, else None."""
        if session.account_type == "patient":
            patient = self.repository.get_patient(session.patient_account_id)
            if patient is None or not patient.is_active or patient.email_verified_at is None:
                return None
            return "patient", None
        user = self.repository.get_user(session.user_id)
        if user is None or not user.is_active:
            return None
        if session.account_type == "platform_admin":
            admin = self.repository.get_platform_admin(session.user_id)
            return ("platform_admin", admin.id) if admin is not None and admin.is_active else None
        membership = self.repository.get_membership(provider_id=session.provider_id, membership_id=session.membership_id)
        provider = self.repository.get_provider(session.provider_id)
        if (membership is None or not membership.is_active or membership.user_id != session.user_id
                or membership.role not in STAFF_ACCOUNT_ROLES or provider is None or not provider.is_active):
            return None
        return membership.role, None

    def _security_of(self, session: StaffSession):
        """(repository, key) of the lock-out row of the session's account."""
        if session.account_type == "patient":
            return PatientSecurityRepository(self.repository.session), session.patient_account_id
        return self.security, session.user_id

    def _lifetime_problem(self, session: StaffSession, now: datetime) -> str | None:
        if now >= _utc(session.expires_at):
            return "expired"
        if now - _utc(session.last_activity_at) > timedelta(minutes=session.idle_timeout_minutes):
            return "idle_timeout"
        return None

    def _password_changed_since(self, session: StaffSession) -> bool:
        if self.security is None or not getattr(self.settings, "account_security_enabled", False):
            return False
        repository, key = self._security_of(session)
        row = repository.get(key)
        changed = _utc(row.password_changed_at) if row is not None else None
        return changed is not None and changed > _utc(session.created_at)

    def _locked(self, session: StaffSession, now: datetime) -> bool:
        if self.security is None or not getattr(self.settings, "account_security_enabled", False):
            return False
        repository, key = self._security_of(session)
        return bool(repository.is_locked(key, now))

    def _end(self, session: StaffSession, reason: str, now: datetime, *, action: str | None = None, outcome: str = "success") -> bool:
        """End ONE session (if still open) and audit it with the session's own identity. The caller commits."""
        if reason not in REVOKE_REASONS:
            raise ValueError("unknown revoke reason")
        ended = self.repository.revoke(StaffSession.id == session.id, now=now, reason=reason) == 1
        if ended:
            self._audit_session(session, action or f"auth.sessions_revoked.{reason}", outcome)
        return ended

    # ------------------------------------------------------------------ login
    @_atomic
    def issue(self, *, role: str, transport: str, user_id: int | None = None, membership_id: int | None = None,
              provider_id: int | None = None, account_type: str = "staff", patient_account_id: int | None = None,
              platform_admin_id: int | None = None) -> IssuedSession:
        """A new session for a successful login (the password and the membership were verified by the caller)."""
        self.require_enabled()
        if transport not in (TRANSPORT_COOKIE, TRANSPORT_BODY):
            raise ValueError("unknown transport")
        if transport == TRANSPORT_BODY and not self.settings.staff_mobile_refresh_enabled:
            raise _error(422, "MOBILE_SESSIONS_DISABLED", "Sign-in for the mobile app is not enabled on this server.")
        now = self._now()
        idle, lifetime = self.limits_for(role)
        refresh = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32) if transport == TRANSPORT_COOKIE else None
        session = StaffSession(
            account_type=account_type, patient_account_id=patient_account_id, user_id=user_id, membership_id=membership_id,
            provider_id=provider_id, transport=transport,
            csrf_hash=self.hash_csrf_token(csrf) if csrf else None, idle_timeout_minutes=idle,
            created_at=now, last_activity_at=now, last_refreshed_at=None, expires_at=now + timedelta(minutes=lifetime),
        )
        self.repository.add(session)
        self.repository.flush()
        token = StaffRefreshToken(
            session_id=session.id, token_hash=self.hash_refresh_token(refresh), issued_at=now,
            expires_at=self._token_expiry(session, now),
        )
        self.repository.add(token)
        self._audit_session(session, "platform.login" if account_type == "platform_admin" else "auth.login", "success")
        self.repository.commit()
        return IssuedSession(session_id=session.id, transport=transport, refresh_token=refresh, csrf_token=csrf,
                             refresh_expires_at=token.expires_at, session_expires_at=session.expires_at)

    # ---------------------------------------------------------------- refresh
    @_atomic
    def refresh(self, *, refresh_token: str, transport: str, csrf_token: str | None = None) -> RefreshedSession:
        """Exchange a refresh token for a new one (rotation). The old token can never be used again."""
        self.require_enabled()
        if not isinstance(refresh_token, str) or not _TOKEN_FORMAT.match(refresh_token):
            raise _invalid_refresh()
        now = self._now()
        token = self.repository.get_token_by_hash(self.hash_refresh_token(refresh_token))
        if token is None:
            raise _invalid_refresh()
        session = self.repository.get_session(token.session_id)
        if session is None:
            raise _invalid_refresh()

        # 1. a token is accepted only the way it was issued (a browser cookie token in a body, or the reverse, means it leaked)
        if session.transport != transport:
            if self._end(session, "transport_mismatch", now, outcome="denied"):
                self.repository.commit()
            raise _invalid_refresh()

        # 2. CSRF (browser): checked before anything changes, so a forged cross-site request can neither refresh nor log out
        if transport == TRANSPORT_COOKIE:
            if not csrf_token or session.csrf_hash is None or not hmac.compare_digest(self.hash_csrf_token(csrf_token), session.csrf_hash):
                raise _error(403, "CSRF_FAILED", "The request could not be verified.")

        # 3. already ended
        if session.revoked_at is not None or token.revoked_at is not None:
            raise _invalid_refresh()

        # 4. a used token: a concurrent refresh (409, no token) or a replay (the session ends)
        if token.used_at is not None:
            self._replayed(session, token, now)

        # 5. lifetime: absolute, idle, and the token's own bound
        problem = self._lifetime_problem(session, now) or ("idle_timeout" if now >= _utc(token.expires_at) else None)
        if problem is not None:
            self._end(session, problem, now)
            self.repository.commit()
            raise _invalid_refresh()

        # 6. the account (and for staff the membership and the provider) must still be active; a newer password ends older sessions
        identity = self._identity(session)
        if identity is None:
            self._end(session, "account_inactive", now)
            self.repository.commit()
            raise _invalid_refresh()
        role, platform_admin_id = identity
        if self._password_changed_since(session):
            self._end(session, "password_change", now)
            self.repository.commit()
            raise _invalid_refresh()
        if self._locked(session, now):
            raise _invalid_refresh()  # a locked account cannot renew; the session is kept for when the lock ends

        # 7. rotation: ONE conditional update decides which concurrent request wins the token
        if not self.repository.consume_token(token_id=token.id, now=now):
            self.repository.rollback()
            raise _error(409, "REFRESH_CONCURRENT", "Another request refreshed this session at the same time. Use the newest token.")
        new_value = secrets.token_urlsafe(32)
        replacement = StaffRefreshToken(
            session_id=session.id, token_hash=self.hash_refresh_token(new_value), issued_at=now,
            expires_at=self._token_expiry(session, now),
        )
        self.repository.add(replacement)
        self.repository.flush()
        self.repository.set_replaced_by(token_id=token.id, replacement_id=replacement.id)
        if not self.repository.mark_refreshed(session_id=session.id, now=now):
            self.repository.rollback()  # the session ended while we were rotating (for example a logout): no new token
            raise _invalid_refresh()
        self.repository.commit()
        return RefreshedSession(
            session_id=session.id, transport=transport, user_id=session.user_id, membership_id=session.membership_id,
            provider_id=session.provider_id, role=role, account_type=session.account_type,
            patient_id=session.patient_account_id, platform_admin_id=platform_admin_id, refresh_token=new_value,
            refresh_expires_at=replacement.expires_at, session_expires_at=_utc(session.expires_at),
        )

    def _replayed(self, session: StaffSession, token: StaffRefreshToken, now: datetime) -> None:
        grace = timedelta(seconds=int(self.settings.staff_refresh_reuse_grace_seconds))
        if grace and token.replaced_by_id is not None and now - _utc(token.used_at) <= grace:
            replacement = self.repository.get_token(token.replaced_by_id)
            if replacement is not None and replacement.used_at is None and replacement.revoked_at is None:
                raise _error(409, "REFRESH_CONCURRENT", "Another request refreshed this session at the same time. Use the newest token.")
        self._end(session, "refresh_reuse", now, action="auth.refresh_reuse", outcome="denied")
        self.repository.commit()
        raise _invalid_refresh()

    # -------------------------------------------------------- every request
    @_atomic
    def check_request(self, *, session_id: UUID | None, user_id: UUID, membership_id: UUID, provider_id: UUID) -> None:
        """Called for every staff request (after the token, the account and the membership were verified)."""
        if not self.enabled:
            return
        if session_id is None:
            raise _error(401, "INVALID_STAFF_SESSION", "The staff session is no longer valid.", bearer=True)
        session = self.repository.get_session(session_id)
        if session is None or (session.user_id, session.membership_id, session.provider_id) != (user_id, membership_id, provider_id):
            raise _error(401, "INVALID_STAFF_SESSION", "The staff session is no longer valid.", bearer=True)
        if session.revoked_at is not None:
            raise _session_ended()
        now = self._now()
        problem = self._lifetime_problem(session, now) or ("password_change" if self._password_changed_since(session) else None)
        if problem is not None:
            self._end(session, problem, now)
            self.repository.commit()
            raise _session_ended()
        if now - _utc(session.last_activity_at) >= TOUCH_INTERVAL:
            if self.repository.touch(session_id=session.id, now=now, older_than=now - TOUCH_INTERVAL):
                self.repository.commit()

    @_atomic
    def check_account(self, *, session_id: int | None, account_type: str, user_id: int | None = None,
                      patient_account_id: int | None = None) -> None:
        """The same check for a Platform Admin or patient request."""
        if not self.enabled:
            return
        session = self.repository.get_session(session_id) if session_id is not None else None
        if session is None or (session.account_type, session.user_id, session.patient_account_id) != (account_type, user_id, patient_account_id):
            raise _error(401, "INVALID_SESSION", "The session is no longer valid.", bearer=True)
        if session.revoked_at is not None:
            raise _session_ended()
        now = self._now()
        problem = self._lifetime_problem(session, now) or ("password_change" if self._password_changed_since(session) else None)
        if problem is not None:
            self._end(session, problem, now)
            self.repository.commit()
            raise _session_ended()
        if now - _utc(session.last_activity_at) >= TOUCH_INTERVAL:
            if self.repository.touch(session_id=session.id, now=now, older_than=now - TOUCH_INTERVAL):
                self.repository.commit()

    @_atomic
    def logout_account(self, *, session_id: int | None) -> int:
        """End one Platform Admin or patient session (the one the verified request names)."""
        self.require_enabled()
        session = self.repository.get_session(session_id) if session_id is not None else None
        if session is None:
            return 0
        ended = self._end(session, "logout", self._now(), action="auth.logout")
        self.repository.commit()
        return int(ended)

    @_atomic
    def revoke_patient(self, patient_id: int, reason: str, *, commit: bool = True) -> int:
        """End every open session of a patient account. Does nothing while sessions are off."""
        if not self.enabled:
            return 0
        if reason not in REVOKE_REASONS:
            raise ValueError("unknown revoke reason")
        count = self.repository.revoke(StaffSession.patient_account_id == patient_id, now=self._now(), reason=reason)
        if commit:
            self.repository.commit()
        return count

    # ---------------------------------------------------------- revocation
    @_atomic
    def logout(self, staff: StaffContext) -> bool:
        self.require_enabled()
        if staff.session_id is None:
            return False
        now = self._now()
        ended = self.repository.revoke(StaffSession.id == staff.session_id, StaffSession.user_id == staff.user_id, now=now,
                                       reason="logout") == 1
        self._audit(provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id, action="auth.logout",
                    outcome="success", resource_id=str(staff.session_id))
        self.repository.commit()
        return ended

    @_atomic
    def logout_all(self, staff: StaffContext) -> int:
        """Every session of this ACCOUNT (all its memberships), the current one included."""
        self.require_enabled()
        count = self.revoke_user(staff.user_id, "logout_all", actor=staff, commit=False, action="auth.logout_all", always_audit=True)
        self.repository.commit()
        return count

    def revoke_user(self, user_id: UUID, reason: str, *, actor: StaffContext | None = None, commit: bool = True,
                    action: str | None = None, always_audit: bool = False) -> int:
        """End every open session of an account. Used by password change and password reset. Does nothing while disabled."""
        if not self.enabled:
            return 0
        if reason not in REVOKE_REASONS:
            raise ValueError("unknown revoke reason")
        count = self.repository.revoke(StaffSession.user_id == user_id, now=self._now(), reason=reason)
        if actor is not None and (count or always_audit):
            self._audit(provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id,
                        action=action or f"auth.sessions_revoked.{reason}", outcome="success", resource_type="user_account",
                        resource_id=str(user_id))
        if commit:
            self.repository.commit()
        return count

    def revoke_membership(self, *, provider_id: UUID, membership_id: UUID, reason: str, actor: StaffContext | None = None,
                          commit: bool = True, action: str | None = None, always_audit: bool = False) -> int:
        """End every open session of one membership of one provider. Used by deactivation and by the admin revoke."""
        if not self.enabled:
            return 0
        if reason not in REVOKE_REASONS:
            raise ValueError("unknown revoke reason")
        count = self.repository.revoke(StaffSession.provider_id == provider_id, StaffSession.membership_id == membership_id,
                                       now=self._now(), reason=reason)
        if actor is not None and (count or always_audit):
            self._audit(provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id,
                        action=action or f"auth.sessions_revoked.{reason}", outcome="success", resource_type="staff_membership",
                        resource_id=str(membership_id))
        if commit:
            self.repository.commit()
        return count

    def revoke_provider(self, provider_id: UUID, reason: str, *, commit: bool = True) -> int:
        """End every open session at one provider (the provider was deactivated by a Platform Admin; audited in platform_audit_logs)."""
        if not self.enabled:
            return 0
        if reason not in REVOKE_REASONS:
            raise ValueError("unknown revoke reason")
        count = self.repository.revoke(StaffSession.provider_id == provider_id, now=self._now(), reason=reason)
        if commit:
            self.repository.commit()
        return count

    @_atomic
    def admin_revoke(self, actor: StaffContext, membership_id: UUID) -> int:
        """A Provider Admin ends the sessions of a staff member OF THE SAME PROVIDER (another provider's id is not found)."""
        self.require_enabled()
        target = self.repository.get_membership(provider_id=actor.provider_id, membership_id=membership_id)
        if target is None:
            raise _error(404, "STAFF_NOT_FOUND", "No staff member of this provider matches this id.")
        if target.id == actor.membership_id or target.user_id == actor.user_id:
            raise _error(409, "CANNOT_CHANGE_OWN_ACCESS", "Use sign out of all sessions for your own account.")
        if target.role not in _ADMIN_MANAGEABLE_ROLES:
            self._audit(provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id,
                        action="staff.sessions.revoke", outcome="denied", resource_type="staff_membership", resource_id=str(target.id))
            self.repository.commit()
            raise _error(403, "ROLE_NOT_MANAGEABLE", "This role can only be managed by a Platform Admin.")
        count = self.revoke_membership(provider_id=actor.provider_id, membership_id=target.id, reason="admin_revoke", actor=actor,
                                       commit=False, action="staff.sessions.revoke", always_audit=True)
        self.repository.commit()
        return count

    # ------------------------------------------------------------------ read
    def list_own(self, staff: StaffContext) -> list[StaffSession]:
        """Open sessions of this account at this provider; a session already past its idle limit is not shown (it is ended when used)."""
        self.require_enabled()
        now = self._now()
        return [row for row in self.repository.list_open(user_id=staff.user_id, provider_id=staff.provider_id, now=now)
                if self._lifetime_problem(row, now) is None]
