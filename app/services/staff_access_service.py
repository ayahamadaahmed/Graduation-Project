from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy.exc import (
    IntegrityError,
    SQLAlchemyError,
)

from app.models.auth import (
    ProviderMembership,
    UserAccount,
)
from app.repositories.auth_repository import (
    AuthRepository,
)
from app.security.passwords import (
    hash_password,
    verify_password,
)
from app.security.role_access import STAFF_ACCOUNT_ROLES
from app.security.password_policy import password_problems

# Used only to spend the same time on unknown or inactive accounts as on real ones (login timing, S8).
_TIMING_HASH: str | None = None


def _timing_hash() -> str:
    global _TIMING_HASH
    if _TIMING_HASH is None:
        _TIMING_HASH = hash_password("timing-equalizer-not-a-real-password")
    return _TIMING_HASH


ALLOWED_STAFF_ROLES = {
    "provider_admin",
    "doctor",
    "receptionist",
    "lab_staff",
}


class StaffAccessService:

    def __init__(
        self,
        repository: AuthRepository,
        security=None,
        settings=None,
        sessions=None,
    ) -> None:

        self.repository = repository
        # Optional (Step 3): staff login sessions (app/services/staff_session_service.py); inactive while STAFF_SESSIONS_ENABLED is false
        self.sessions = sessions
        # Optional (Platform Admin work): the per-account security state (forced password change, lock-out). It is read only when
        # settings.account_security_enabled is true, i.e. after dbo.user_account_security exists.
        self.security = security
        self.settings = settings

    # ========================================================
    # ACCOUNT SECURITY (forced password change, lock-out)
    # ========================================================

    def _security_enabled(self) -> bool:
        return (
            self.security is not None
            and self.settings is not None
            and bool(self.settings.account_security_enabled)
        )

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def _is_locked(self, user_id: UUID) -> bool:
        return self._security_enabled() and self.security.is_locked(user_id, self._now())

    def _register_failure(self, user_id: UUID) -> None:
        if self._security_enabled():
            self.security.register_failure(
                user_id,
                self._now(),
                max_attempts=self.settings.login_max_failed_attempts,
                lock_minutes=self.settings.login_lockout_minutes,
            )
            self.security.commit()

    def _reset_failures(self, user_id: UUID) -> None:
        if self._security_enabled():
            self.security.reset_failures(user_id, self._now())
            self.security.commit()

    def must_change_password(self, user_id: UUID) -> bool:
        """True while the account still uses a temporary password. Always False while account security is switched off."""
        if not self._security_enabled():
            return False
        row = self.security.get(user_id)
        return row is not None and bool(row.must_change_password)

    def verify_staff_session(self, *, claims, user, membership) -> None:
        """Step 3: while STAFF_SESSIONS_ENABLED is true, the token must name an open session of this account and membership."""
        if self.sessions is None:
            from app.core.config import get_settings

            if (self.settings or get_settings()).staff_sessions_enabled:
                # fail closed: sessions are required but this service was built without them
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={"code": "AUTH_UNAVAILABLE", "message": "Authentication is temporarily unavailable."},
                )
            return
        self.sessions.check_request(
            session_id=claims.session_id, user_id=user.id, membership_id=membership.id, provider_id=membership.provider_id,
        )

    def change_password(
        self,
        *,
        user_id: UUID,
        current_password: str,
        new_password: str,
        actor=None,
    ) -> None:
        """Staff changes their own password. Needs the current password; applies the password policy; ends a forced change."""
        user = self.repository.get_active_user_by_id(user_id=user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_STAFF_SESSION", "message": "The staff session is no longer valid."},
            )
        if self._is_locked(user_id) or not verify_password(current_password, user.password_hash):
            self._register_failure(user_id)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "CURRENT_PASSWORD_INCORRECT", "message": "The current password is not correct."},
            )
        minimum = self.settings.min_password_length if self.settings is not None else 12
        problems = password_problems(new_password, email=user.email, min_length=minimum)
        if current_password == new_password:
            problems.append("The new password must differ from the current one.")
        if problems:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "WEAK_PASSWORD", "message": "The new password does not meet the password policy.", "problems": problems},
            )
        user.password_hash = hash_password(new_password)
        if self._security_enabled():
            self.security.set_password_changed(user_id, self._now())
        if self.sessions is not None:
            # Step 3: a new password ends EVERY session of the account, the current one included, in the same transaction
            same = getattr(self.sessions.repository, "session", None) is self.repository.session
            self.sessions.revoke_user(user_id, "password_change", actor=actor, commit=not same)
        self.repository.session.commit()

    # ========================================================
    # MEMBERSHIP VALIDATION
    # ========================================================

    def validate_membership_assignment(
        self,
        *,
        provider_id: UUID,
        role: str,
        doctor_id: UUID | None,
    ) -> None:

        if role not in ALLOWED_STAFF_ROLES:

            raise HTTPException(
                status_code=(
                    status.HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code": "INVALID_STAFF_ROLE",
                    "message": (
                        "The requested staff role "
                        "is not supported."
                    ),
                },
            )

        # ----------------------------------------------------
        # Doctor membership
        # ----------------------------------------------------

        if role == "doctor":

            if doctor_id is None:

                raise HTTPException(
                    status_code=(
                        status
                        .HTTP_422_UNPROCESSABLE_ENTITY
                    ),
                    detail={
                        "code":
                            "DOCTOR_ID_REQUIRED",

                        "message": (
                            "doctor_id is required "
                            "for doctor memberships."
                        ),
                    },
                )

            belongs = (
                self.repository
                .doctor_belongs_to_provider(
                    provider_id=provider_id,
                    doctor_id=doctor_id,
                )
            )

            if not belongs:

                raise HTTPException(
                    status_code=(
                        status.HTTP_404_NOT_FOUND
                    ),
                    detail={
                        "code": (
                            "DOCTOR_NOT_FOUND_FOR_PROVIDER"
                        ),
                        "message": (
                            "The doctor does not "
                            "belong to this provider."
                        ),
                    },
                )

            return

        # ----------------------------------------------------
        # Non-doctor membership
        # ----------------------------------------------------

        if doctor_id is not None:

            raise HTTPException(
                status_code=(
                    status.HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code":
                        "DOCTOR_ID_NOT_ALLOWED",

                    "message": (
                        "doctor_id is only valid "
                        "for doctor memberships."
                    ),
                },
            )

    # ========================================================
    # CREATE STAFF ACCOUNT
    # ========================================================

    def create_staff_account(
        self,
        *,
        provider_id: UUID,
        email: str,
        password: str,
        role: str,
        doctor_id: UUID | None = None,
        commit: bool = True,
    ) -> tuple[
        UserAccount,
        ProviderMembership,
    ]:

        session = self.repository.session

        normalized_email = (
            email.strip().lower()
        )

        if not normalized_email:

            raise HTTPException(
                status_code=(
                    status.HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code": "EMAIL_REQUIRED",
                    "message": (
                        "A staff email is required."
                    ),
                },
            )

        try:

            # ================================================
            # 1. Duplicate account check
            # ================================================

            existing_user = (
                self.repository
                .get_user_by_email(
                    email=normalized_email,
                )
            )

            if existing_user is not None:

                raise HTTPException(
                    status_code=(
                        status.HTTP_409_CONFLICT
                    ),
                    detail={
                        "code":
                            "STAFF_ACCOUNT_EXISTS",

                        "message": (
                            "A staff account with "
                            "this email already exists."
                        ),
                    },
                )

            if self.repository.patient_login_exists(normalized_email):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "EMAIL_NOT_AVAILABLE", "message": "This email address cannot be used."},
                )

            # ================================================
            # 2. Tenant / role / doctor validation
            # ================================================

            self.validate_membership_assignment(
                provider_id=provider_id,
                role=role,
                doctor_id=doctor_id,
            )

            # ================================================
            # 3. Password hashing
            # ================================================

            try:

                password_hash = (
                    hash_password(
                        password
                    )
                )

            except (
                ValueError,
                TypeError,
            ) as exc:

                raise HTTPException(
                    status_code=(
                        status
                        .HTTP_422_UNPROCESSABLE_ENTITY
                    ),
                    detail={
                        "code":
                            "INVALID_PASSWORD",

                        "message": (
                            "The supplied password "
                            "is not valid."
                        ),
                    },
                ) from exc

            # ================================================
            # 4. Create global account
            # ================================================

            user = UserAccount(
                email=normalized_email,
                password_hash=password_hash,
                is_active=True,
            )

            self.repository.add_user(
                user
            )

            # ================================================
            # 5. Create provider membership
            # ================================================

            membership = ProviderMembership(
                user_id=user.id,
                provider_id=provider_id,
                role=role,
                doctor_id=doctor_id,
                is_active=True,
            )

            self.repository.add_membership(
                membership
            )

            # ================================================
            # 6. ONE atomic commit
            # ================================================

            # commit=False: the caller owns the transaction (the Platform Admin service saves the account, the membership, the
            # forced-password-change flag and the audit row together).
            if commit:
                session.commit()

                session.refresh(
                    user
                )

                session.refresh(
                    membership
                )
            else:
                session.flush()

            return (
                user,
                membership,
            )

        except HTTPException:

            session.rollback()
            raise

        except IntegrityError as exc:

            session.rollback()

            raise HTTPException(
                status_code=(
                    status.HTTP_409_CONFLICT
                ),
                detail={
                    "code":
                        "STAFF_ACCOUNT_CONFLICT",

                    "message": (
                        "The staff account could "
                        "not be created because "
                        "of conflicting data."
                    ),
                },
            ) from exc

        except SQLAlchemyError:

            session.rollback()
            raise

        except Exception:

            session.rollback()
            raise

    def authenticate_staff(
        self,
        *,
        provider_id: UUID | None,
        email: str,
        password: str,
    ) -> tuple[
        UserAccount,
        ProviderMembership,
    ]:

        normalized_email = (
            email.strip().lower()
        )

        # ========================================================
        # 1. Resolve global staff identity
        # ========================================================

        user = (
            self.repository
            .get_user_by_email(
                email=normalized_email,
            )
        )

        # A locked account answers exactly like a wrong password (no information, same time).
        locked = user is not None and self._is_locked(user.id)

        # Keep authentication failures generic. Unknown and inactive accounts, and an unknown tenant selector, spend the
        # same password-hash time as a real attempt.
        if (
            user is None
            or not user.is_active
            or provider_id is None
            or locked
        ):
            verify_password(
                password,
                (
                    user.password_hash
                    if user is not None
                    else _timing_hash()
                ),
            )
            raise HTTPException(
                status_code=(
                    status.HTTP_401_UNAUTHORIZED
                ),
                detail={
                    "code":
                        "INVALID_CREDENTIALS",
                    "message": (
                        "Invalid email or password."
                    ),
                },
                headers={
                    "WWW-Authenticate":
                        "Bearer",
                },
            )

        # ========================================================
        # 2. Verify password
        # ========================================================

        if not verify_password(
            password,
            user.password_hash,
        ):

            self._register_failure(user.id)

            raise HTTPException(
                status_code=(
                    status.HTTP_401_UNAUTHORIZED
                ),
                detail={
                    "code":
                        "INVALID_CREDENTIALS",
                    "message": (
                        "Invalid email or password."
                    ),
                },
                headers={
                    "WWW-Authenticate":
                        "Bearer",
                },
            )

        # a correct password ends a run of failures
        self._reset_failures(user.id)

        # ========================================================
        # 3. Resolve provider authorization
        # ========================================================

        membership = (
            self.repository
            .get_active_membership(
                user_id=user.id,
                provider_id=provider_id,
            )
        )

        if membership is None or membership.role not in STAFF_ACCOUNT_ROLES:
            # SEC-1 (DB-FINAL-4 on your server, 18 Nov): the same generic answer as a wrong password. A different answer would tell a
            # caller that the e-mail is a staff account and that the password is right (for any tenant key, even an unknown one, and for
            # a deactivated membership), without issuing a token.
            raise HTTPException(
                status_code=(
                    status.HTTP_401_UNAUTHORIZED
                ),
                detail={
                    "code":
                        "INVALID_CREDENTIALS",
                    "message": (
                        "Invalid email or password."
                    ),
                },
                headers={
                    "WWW-Authenticate":
                        "Bearer",
                },
            )

        return (
            user,
            membership,
        )    

    def resolve_current_staff(
        self,
        *,
        provider_id: UUID,
        user_id: UUID,
        membership_id: UUID,
        token_provider_id: UUID,
    ) -> tuple[
        UserAccount,
        ProviderMembership,
    ]:

        # ========================================================
        # 1. Token tenant must match requested tenant
        # ========================================================

        if token_provider_id != provider_id:

            raise HTTPException(
                status_code=(
                    status.HTTP_403_FORBIDDEN
                ),
                detail={
                    "code":
                        "STAFF_TENANT_MISMATCH",

                    "message": (
                        "The access token does not "
                        "belong to this provider."
                    ),
                },
            )

        # ========================================================
        # 2. Staff account must still be active
        # ========================================================

        user = (
            self.repository
            .get_active_user_by_id(
                user_id=user_id,
            )
        )

        if user is None:

            raise HTTPException(
                status_code=(
                    status.HTTP_401_UNAUTHORIZED
                ),
                detail={
                    "code":
                        "INVALID_STAFF_SESSION",

                    "message": (
                        "The staff session is no "
                        "longer valid."
                    ),
                },
                headers={
                    "WWW-Authenticate":
                        "Bearer",
                },
            )

        # ========================================================
        # 3. Membership must still be active and exact
        # ========================================================

        membership = (
            self.repository
            .get_active_membership_by_identity(
                membership_id=membership_id,
                user_id=user_id,
                provider_id=provider_id,
            )
        )

        if membership is None or membership.role not in STAFF_ACCOUNT_ROLES:

            raise HTTPException(
                status_code=(
                    status.HTTP_401_UNAUTHORIZED
                ),
                detail={
                    "code":
                        "INVALID_STAFF_SESSION",

                    "message": (
                        "The staff session is no "
                        "longer valid."
                    ),
                },
                headers={
                    "WWW-Authenticate":
                        "Bearer",
                },
            )

        return (
            user,
            membership,
        )
