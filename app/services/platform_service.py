"""Platform Admin service (P3-01 to P3-04).

What a Platform Admin can do: log in, create/update/publish/suspend/activate/deactivate providers, create and switch the Provider
Admins of a provider, read the platform audit. What a Platform Admin can NEVER do here: read or change patients, appointments,
laboratory or clinical data, book, impersonate staff, change a tenant key or a slug, or delete anything.

Every change and its audit row are saved in ONE transaction: if the audit row cannot be written the change is rolled back.
Audit ``details`` hold field names and non-personal values only (never an e-mail address, a password, a hash or patient data).
"""
import functools
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.models.platform import PlatformAdmin, PlatformAuditLog
from app.models.provider import Provider
from app.repositories.auth_repository import AuthRepository
from app.repositories.platform_repository import AccountSecurityRepository, PlatformRepository
from app.security import account_email
from app.security.password_policy import generate_temporary_password, password_problems
from app.security.passwords import hash_password, verify_password
from app.security.platform_auth import PlatformPrincipal, create_platform_token, decode_platform_token
from app.security.tokens import SecurityConfigurationError, TokenError
from app.services.staff_access_service import StaffAccessService, _timing_hash

logger = logging.getLogger("uvicorn.error")

# Provider lifecycle. `is_active` is the operational switch (staff login, tenant lookup, booking). `verification_status` is public
# visibility (the public catalog lists only 'verified'; V catalog_repository). CONFIRMED 2026-11-03 (your read-only inspection): the
# CHECK on providers.verification_status allows exactly rejected, pending and verified, so "not published yet" = 'pending' is valid.
STATUS_PUBLISHED = "verified"
STATUS_NOT_PUBLISHED = "pending"

_FORBIDDEN_DETAIL_KEYS = ("password", "email", "hash", "token", "secret", "phone", "national", "name_ar", "address")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra})


def safe_details(values: dict | None) -> str | None:
    """Audit details: short JSON of non-personal values. A key that looks personal or secret is a programming error."""
    if not values:
        return None
    clean = {}
    for key, value in values.items():
        lowered = key.lower()
        if any(part in lowered for part in _FORBIDDEN_DETAIL_KEYS):
            raise ValueError(f"audit detail key {key!r} is not allowed")
        if value is None or isinstance(value, (bool, int)):
            clean[key] = value
        else:
            clean[key] = str(value)[:120]
    text = json.dumps(clean, ensure_ascii=True, sort_keys=True)
    return text[:1000]


def _atomic(method):
    """Any failure before the final commit (including a failed audit write) rolls the whole change back."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.repository.rollback()
            raise

    return wrapper


@dataclass(frozen=True)
class LoginResult:
    token: str
    expires_in_seconds: int


@dataclass(frozen=True)
class ProviderView:
    provider: Provider
    active_branches: int
    active_provider_admins: int


@dataclass(frozen=True)
class CreatedProviderAdmin:
    provider_id: UUID
    user_id: UUID
    membership_id: UUID
    email: str
    temporary_password: str


class PlatformService:
    def __init__(
        self,
        *,
        repository: PlatformRepository,
        security: AccountSecurityRepository,
        auth: AuthRepository,
        staff_access: StaffAccessService,
        settings: Settings,
        clock=None,
        sessions=None,
    ) -> None:
        self.repository = repository
        self.security = security
        self.auth = auth
        self.staff_access = staff_access
        self.settings = settings
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # Step 3 (optional): staff login sessions. Deactivating a provider or a Provider Admin ends their sessions at once, in the
        # same transaction (their requests are refused anyway, because every request re-reads them; this also closes the rows)
        self.sessions = sessions

    # ----------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return self._clock()

    def _audit(
        self,
        *,
        actor: PlatformPrincipal | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        outcome: str,
        provider_id: UUID | None = None,
        details: dict | None = None,
        actor_user_id: UUID | None = None,
    ) -> None:
        self.repository.add_audit(
            PlatformAuditLog(
                actor_user_id=actor.user_id if actor is not None else actor_user_id,
                platform_admin_id=actor.platform_admin_id if actor is not None else None,
                provider_id=provider_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome=outcome,
                details=safe_details(details),
                created_at=self._now(),
            )
        )

    def _commit(self) -> None:
        try:
            self.repository.commit()
        except Exception:
            self.repository.rollback()
            raise

    def _provider_or_404(self, provider_id: UUID) -> Provider:
        provider = self.repository.get_provider(provider_id)
        if provider is None:
            raise _error(404, "PROVIDER_NOT_FOUND", "No provider matches this id.")
        return provider

    def _view(self, provider: Provider) -> ProviderView:
        branches, admins = self.repository.counts_for([provider.id]).get(provider.id, (0, 0))
        return ProviderView(provider, branches, admins)

    @staticmethod
    def _check_timezone(value: str) -> None:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise _error(422, "INVALID_TIMEZONE", "The timezone is not a valid IANA timezone name.") from exc

    @staticmethod
    def _refuse_unsupported(data: dict) -> None:
        if data.get("address"):
            raise _error(422, "UNSUPPORTED_FIELD", "A provider has no address field in this database; use a branch address.")

    # ------------------------------------------------------------------- login
    @_atomic
    def login(self, *, email: str, password: str) -> LoginResult:
        """Same behaviour for an unknown account, an inactive account, a non-platform account, a locked account and a wrong
        password: one generic 401 after one password-hash time. Every outcome is audited."""
        normalized = email.strip().lower()
        now = self._now()
        user = self.auth.get_user_by_email(email=normalized)
        admin = self.repository.get_admin_by_user_id(user.id) if user is not None else None
        locked = user is not None and self.security.is_locked(user.id, now)

        reason = None
        if user is None:
            reason = "unknown_account"
        elif not user.is_active:
            reason = "inactive_account"
        elif admin is None or not admin.is_active:
            reason = "not_a_platform_admin"
        elif locked:
            reason = "locked"

        password_ok = verify_password(password, user.password_hash if user is not None else _timing_hash())
        if reason is None and not password_ok:
            reason = "wrong_password"

        if reason is not None:
            if user is not None and reason in ("wrong_password",):
                self.security.register_failure(
                    user.id, now, max_attempts=self.settings.login_max_failed_attempts, lock_minutes=self.settings.login_lockout_minutes
                )
            self._audit(
                actor=None,
                actor_user_id=user.id if user is not None else None,
                action="platform.login",
                resource_type="platform_session",
                resource_id=None,
                outcome="denied",
                details={"reason": reason},
            )
            self._commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."},
                headers={"WWW-Authenticate": "Bearer"},
            )

        self.security.reset_failures(user.id, now)
        principal = PlatformPrincipal(platform_admin_id=admin.id, user_id=user.id, token_id=uuid4())
        self._audit(actor=principal, action="platform.login", resource_type="platform_session", resource_id=None, outcome="success")
        self._commit()
        session_id = None
        if self.sessions is not None and self.sessions.enabled:
            # no refresh token is handed out here; /auth/sign-in is the route that keeps a session alive
            session_id = self.sessions.issue(user_id=user.id, account_type="platform_admin", role="platform_admin",
                                             platform_admin_id=admin.id, transport="cookie").session_id
        try:
            token = create_platform_token(platform_admin_id=admin.id, user_id=user.id, settings=self.settings, now=now,
                                          session_id=session_id)
        except SecurityConfigurationError as exc:
            logger.error("auth_unavailable reason=platform_secret_misconfigured")
            raise _error(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc
        return LoginResult(token=token, expires_in_seconds=self.settings.platform_token_minutes * 60)

    def authenticate_token(self, token: str) -> PlatformPrincipal:
        """Verify the signature, audience and claims, then re-read the admin and the account (a deactivation works at once)."""
        try:
            claims = decode_platform_token(token, settings=self.settings)
        except TokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PLATFORM_TOKEN", "message": "The platform credential is invalid or expired."},
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except SecurityConfigurationError as exc:
            logger.error("auth_unavailable reason=platform_secret_misconfigured")
            raise _error(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc
        admin = self.repository.get_admin(claims.platform_admin_id)
        user = self.auth.get_active_user_by_id(user_id=claims.user_id)
        if admin is None or not admin.is_active or admin.user_id != claims.user_id or user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PLATFORM_SESSION", "message": "The platform session is no longer valid."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        if self.sessions is not None:
            self.sessions.check_account(session_id=claims.session_id, account_type="platform_admin", user_id=claims.user_id)
        return claims

    @_atomic
    def change_own_password(self, actor: PlatformPrincipal, *, current_password: str, new_password: str) -> None:
        user = self.auth.get_active_user_by_id(user_id=actor.user_id)
        now = self._now()
        if user is None or self.security.is_locked(actor.user_id, now) or not verify_password(current_password, user.password_hash):
            if user is not None:
                self.security.register_failure(user.id, now, max_attempts=self.settings.login_max_failed_attempts,
                                               lock_minutes=self.settings.login_lockout_minutes)
                self._commit()
            raise _error(403, "CURRENT_PASSWORD_INCORRECT", "The current password is not correct.")
        problems = password_problems(new_password, email=user.email, min_length=self.settings.min_password_length)
        if current_password == new_password:
            problems.append("The new password must differ from the current one.")
        if problems:
            raise _error(422, "WEAK_PASSWORD", "The new password does not meet the password policy.", problems=problems)
        user.password_hash = hash_password(new_password)
        self.security.set_password_changed(user.id, now)
        if self.sessions is not None:
            self.sessions.revoke_user(user.id, "password_change", commit=False)
        self._audit(actor=actor, action="platform.password_change", resource_type="platform_session", resource_id=None,
                    outcome="success")
        self._commit()

    @_atomic
    def reset_provider_admin_password(self, actor: PlatformPrincipal, provider_id: int, membership_id: int) -> CreatedProviderAdmin:
        provider = self._provider_or_404(provider_id)
        found = self.repository.get_provider_admin_membership(provider_id=provider.id, membership_id=membership_id)
        if found is None:
            raise _error(404, "PROVIDER_ADMIN_NOT_FOUND", "No Provider Admin matches this id for this provider.")
        membership, user = found
        temporary = generate_temporary_password(max(16, self.settings.min_password_length + 4))
        now = self._now()
        user.password_hash = hash_password(temporary)
        self.security.set_must_change(user.id, True, now)
        self.security.reset_failures(user.id, now)
        if self.sessions is not None:
            self.sessions.revoke_user(user.id, "password_reset", commit=False)
        self._audit(actor=actor, action="provider_admin.credential_reset", resource_type="membership", resource_id=str(membership.id),
                    outcome="success", provider_id=provider.id)
        self._commit()
        return CreatedProviderAdmin(provider.id, user.id, membership.id, user.email, temporary)

    # --------------------------------------------------------------- providers
    @_atomic
    def create_provider(self, actor: PlatformPrincipal, data: dict) -> ProviderView:
        self._refuse_unsupported(data)
        self._check_timezone(data["timezone"])
        now = self._now().replace(tzinfo=None)
        if self.repository.get_provider_by_tenant_key(data["tenant_key"]) is not None:
            self._audit(actor=actor, action="provider.create", resource_type="provider", resource_id=None, outcome="denied",
                        details={"reason": "tenant_key_exists"})
            self._commit()
            raise _error(409, "TENANT_KEY_EXISTS", "A provider with this tenant key already exists.")
        if self.repository.get_provider_by_slug(data["slug"]) is not None:
            self._audit(actor=actor, action="provider.create", resource_type="provider", resource_id=None, outcome="denied",
                        details={"reason": "slug_exists"})
            self._commit()
            raise _error(409, "SLUG_EXISTS", "A provider with this slug already exists.")
        provider = Provider(
            tenant_key=data["tenant_key"],
            name=data["name"],
            name_ar=data.get("name_ar"),
            slug=data["slug"],
            org_type=data["org_type"],
            sector_type=data["sector_type"],
            verification_status=STATUS_NOT_PUBLISHED,
            default_language=data["default_language"],
            timezone=data["timezone"],
            currency_code=data["currency_code"],
            phone=data.get("phone"),
            email=data.get("email"),
            address=data.get("address"),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        try:
            self.repository.add_provider(provider)
            self._audit(
                actor=actor, action="provider.create", resource_type="provider", resource_id=str(provider.id), outcome="success",
                provider_id=provider.id,
                details={"org_type": provider.org_type, "sector_type": provider.sector_type, "verification_status": STATUS_NOT_PUBLISHED},
            )
            self._commit()
        except IntegrityError as exc:
            self.repository.rollback()
            raise _error(409, "PROVIDER_CONFLICT", "The provider could not be created because of conflicting data.") from exc
        return self._view(provider)

    @_atomic
    def update_provider(self, actor: PlatformPrincipal, provider_id: UUID, changes: dict) -> ProviderView:
        provider = self._provider_or_404(provider_id)
        if not changes:
            raise _error(422, "NO_CHANGES", "At least one field is required.")
        self._refuse_unsupported(changes)
        if "timezone" in changes:
            self._check_timezone(changes["timezone"])
        before = {}
        for key, value in changes.items():
            before[key] = getattr(provider, key)
            setattr(provider, key, value)
        provider.updated_at = self._now().replace(tzinfo=None)
        # which fields changed (names only for personal-looking fields; values only for plain classification fields)
        details = {"fields": ",".join(sorted(changes))}
        for key in ("org_type", "sector_type", "default_language", "timezone", "currency_code"):
            if key in changes:
                details[f"{key}_from"] = before[key]
                details[f"{key}_to"] = changes[key]
        self._audit(actor=actor, action="provider.update", resource_type="provider", resource_id=str(provider.id),
                    outcome="success", provider_id=provider.id, details=details)
        self._commit()
        return self._view(provider)

    @_atomic
    def publish_provider(self, actor: PlatformPrincipal, provider_id: UUID) -> ProviderView:
        provider = self._provider_or_404(provider_id)
        view = self._view(provider)
        missing = []
        if not provider.is_active:
            missing.append("provider_is_active")
        if view.active_branches < 1:
            missing.append("one_active_branch")
        if view.active_provider_admins < 1:
            missing.append("one_active_provider_admin")
        if missing:
            self._audit(actor=actor, action="provider.publish", resource_type="provider", resource_id=str(provider.id),
                        outcome="denied", provider_id=provider.id, details={"missing": ",".join(missing)})
            self._commit()
            raise _error(409, "PROVIDER_NOT_READY", "The provider cannot be published yet.", missing=missing)
        provider.verification_status = STATUS_PUBLISHED
        provider.updated_at = self._now().replace(tzinfo=None)
        self._audit(actor=actor, action="provider.publish", resource_type="provider", resource_id=str(provider.id),
                    outcome="success", provider_id=provider.id)
        self._commit()
        return self._view(provider)

    @_atomic
    def suspend_provider(self, actor: PlatformPrincipal, provider_id: UUID) -> ProviderView:
        provider = self._provider_or_404(provider_id)
        provider.verification_status = STATUS_NOT_PUBLISHED
        provider.updated_at = self._now().replace(tzinfo=None)
        self._audit(actor=actor, action="provider.suspend", resource_type="provider", resource_id=str(provider.id),
                    outcome="success", provider_id=provider.id)
        self._commit()
        return self._view(provider)

    @_atomic
    def set_provider_active(self, actor: PlatformPrincipal, provider_id: UUID, active: bool) -> ProviderView:
        provider = self._provider_or_404(provider_id)
        provider.is_active = active
        provider.updated_at = self._now().replace(tzinfo=None)
        self._audit(actor=actor, action="provider.activate" if active else "provider.deactivate", resource_type="provider",
                    resource_id=str(provider.id), outcome="success", provider_id=provider.id)
        if not active and self.sessions is not None:
            self.sessions.revoke_provider(provider.id, "deactivated", commit=False)
        self._commit()
        return self._view(provider)

    def get_provider(self, provider_id: UUID) -> ProviderView:
        return self._view(self._provider_or_404(provider_id))

    def list_providers(self, *, limit: int, offset: int, **filters) -> tuple[list[ProviderView], int]:
        rows, total = self.repository.list_providers(limit=limit, offset=offset, **filters)
        counts = self.repository.counts_for([p.id for p in rows])
        return [ProviderView(p, *counts.get(p.id, (0, 0))) for p in rows], total

    # ---------------------------------------------------------- provider admins
    def create_provider_admin(self, actor: PlatformPrincipal, provider_id: UUID, email: str | None = None,
                              full_name_en: str | None = None, full_name_ar: str | None = None) -> CreatedProviderAdmin:
        provider = self._provider_or_404(provider_id)
        if email is None:
            parts = account_email.name_parts(full_name_en)
            if parts is None:
                raise _error(422, "NAME_REQUIRED_FOR_EMAIL", "Give an email address, or a first and last name in English letters.")
            email = account_email.generate(*parts, self.settings.staff_email_domain,
                                           lambda e: self.auth.get_user_by_email(email=e) is not None)
        normalized = email.strip().lower()
        if not _EMAIL.match(normalized) or len(normalized) > 254:
            raise _error(422, "INVALID_EMAIL", "A valid e-mail address is required.")
        temporary = generate_temporary_password(max(16, self.settings.min_password_length + 4))
        try:
            user, membership = self.staff_access.create_staff_account(
                provider_id=provider.id, email=normalized, password=temporary, role="provider_admin", commit=False
            )
            user.full_name_en, user.full_name_ar = full_name_en, full_name_ar
            self.security.set_must_change(user.id, True, self._now())
            self._audit(
                actor=actor, action="provider_admin.create", resource_type="membership", resource_id=str(membership.id),
                outcome="success", provider_id=provider.id, details={"role": "provider_admin", "forced_change": True},
            )
            self._commit()
        except HTTPException:
            self.repository.rollback()
            self._audit(actor=actor, action="provider_admin.create", resource_type="membership", resource_id=None,
                        outcome="denied", provider_id=provider.id, details={"reason": "rejected"})
            self._commit()
            raise
        except Exception:
            self.repository.rollback()
            raise
        return CreatedProviderAdmin(provider.id, user.id, membership.id, normalized, temporary)

    def list_provider_admins(self, provider_id: UUID):
        self._provider_or_404(provider_id)
        return self.repository.list_provider_admins(provider_id)

    @_atomic
    def set_provider_admin_active(self, actor: PlatformPrincipal, provider_id: UUID, membership_id: UUID, active: bool):
        provider = self._provider_or_404(provider_id)
        found = self.repository.get_provider_admin_membership(provider_id=provider.id, membership_id=membership_id)
        if found is None:
            raise _error(404, "PROVIDER_ADMIN_NOT_FOUND", "No Provider Admin matches this id for this provider.")
        membership, user = found
        if active and not user.is_active:
            raise _error(409, "ACCOUNT_INACTIVE", "The account of this Provider Admin is inactive.")
        if not active and membership.is_active and provider.verification_status == STATUS_PUBLISHED and provider.is_active:
            _, admins = self.repository.counts_for([provider.id]).get(provider.id, (0, 0))
            counts_as_active = user.is_active
            if counts_as_active and admins <= 1:
                self._audit(actor=actor, action="provider_admin.deactivate", resource_type="membership", resource_id=str(membership.id),
                            outcome="denied", provider_id=provider.id, details={"reason": "last_provider_admin"})
                self._commit()
                raise _error(409, "LAST_PROVIDER_ADMIN", "A published provider must keep at least one active Provider Admin.")
        membership.is_active = active
        self._audit(actor=actor, action="provider_admin.activate" if active else "provider_admin.deactivate",
                    resource_type="membership", resource_id=str(membership.id), outcome="success", provider_id=provider.id)
        if not active and self.sessions is not None:
            self.sessions.revoke_membership(provider_id=provider.id, membership_id=membership.id, reason="deactivated", commit=False)
        self._commit()
        return membership, user

    # --------------------------------------------------------------------- audit
    def list_audit(self, **filters):
        return self.repository.list_audit(**filters)

    # ----------------------------------------------------- platform admin accounts
    @_atomic
    def deactivate_platform_admin(self, *, admin_id: UUID, by_user_id: UUID | None) -> None:
        """Offline use (script). The last active platform admin and the acting admin themself can never be deactivated."""
        admin = self.repository.get_admin(admin_id)
        if admin is None:
            raise _error(404, "PLATFORM_ADMIN_NOT_FOUND", "No platform admin matches this id.")
        if by_user_id is not None and admin.user_id == by_user_id:
            raise _error(409, "CANNOT_DEACTIVATE_SELF", "A platform admin cannot deactivate themself.")
        if admin.is_active and self.repository.count_active_admins() <= 1:
            raise _error(409, "LAST_PLATFORM_ADMIN", "The last active platform admin cannot be deactivated.")
        admin.is_active = False
        admin.deactivated_at = self._now()
        self.repository.add_audit(
            PlatformAuditLog(
                actor_user_id=by_user_id, platform_admin_id=None, provider_id=None, action="platform_admin.deactivate",
                resource_type="platform_admin", resource_id=str(admin.id), outcome="success", details=None, created_at=self._now(),
            )
        )
        self._commit()


def create_platform_admin(
    *,
    repository: PlatformRepository,
    security: AccountSecurityRepository,
    auth: AuthRepository,
    email: str,
    password: str,
    settings: Settings,
    created_by_user_id: UUID | None = None,
    now: datetime | None = None,
) -> PlatformAdmin:
    """Create a platform admin account. Used ONLY by the offline script; no HTTP route calls this (Phase 1)."""
    from app.models.auth import UserAccount

    now = now or datetime.now(timezone.utc)
    normalized = email.strip().lower()
    if not _EMAIL.match(normalized) or len(normalized) > 254:
        raise _error(422, "INVALID_EMAIL", "A valid e-mail address is required.")
    problems = password_problems(password, email=normalized, min_length=settings.min_password_length)
    if problems:
        raise _error(422, "WEAK_PASSWORD", "The password does not meet the password policy.", problems=problems)
    if auth.get_user_by_email(email=normalized) is not None:
        raise _error(409, "ACCOUNT_EXISTS", "An account with this e-mail already exists.")
    try:
        user = UserAccount(email=normalized, password_hash=hash_password(password), is_active=True)
        auth.add_user(user)
        admin = repository.add_admin(
            PlatformAdmin(user_id=user.id, is_active=True, created_at=now, created_by_user_id=created_by_user_id)
        )
        security.set_must_change(user.id, False, now)
        repository.add_audit(
            PlatformAuditLog(
                actor_user_id=created_by_user_id, platform_admin_id=None, provider_id=None,
                action="platform_admin.create", resource_type="platform_admin", resource_id=str(admin.id),
                outcome="success", details=None, created_at=now,
            )
        )
        repository.commit()
    except Exception:
        repository.rollback()
        raise
    return admin