from datetime import datetime

from sqlalchemy import inspect
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Unicode,
    UniqueConstraint,
    event,
    func,
    select,
    text,
)
from sqlalchemy.ext.hybrid import Comparator, hybrid_property
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.db.base import Base

_NOW = "TODATETIMEOFFSET(SYSUTCDATETIME(), '+00:00')"


class Role(Base):
    """accounts.roles (read only here)."""

    __tablename__ = "roles"
    __table_args__ = {"schema": "accounts"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rolename: Mapped[str] = mapped_column(Unicode(40), nullable=False)


def role_code(rolename: str) -> str:
    """'Provider Admin' -> 'provider_admin', the code the application uses."""
    return rolename.strip().lower().replace(" ", "_")


def role_id_for(code: str):
    return select(Role.id).where(func.lower(Role.rolename) == code.replace("_", " ")).scalar_subquery()


class _RoleComparator(Comparator):
    """Lets queries keep writing ``ProviderMembership.role == "doctor"``."""

    def __init__(self, model) -> None:
        self.model = model
        super().__init__(model.role_id)

    def __eq__(self, code):
        return self.model.role_id == role_id_for(code)

    def __ne__(self, code):
        return self.model.role_id != role_id_for(code)

    def in_(self, codes):
        names = [code.replace("_", " ") for code in codes]
        return self.model.role_id.in_(select(Role.id).where(func.lower(Role.rolename).in_(names)))


class UserAccount(Base):
    """A staff login (accounts.staff_accounts). Clinic access is defined through ProviderMembership."""

    __tablename__ = "staff_accounts"

    __table_args__ = (
        UniqueConstraint("email", name="uq_user_accounts_email"),
        {"schema": "accounts", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # Store normalized lowercase email.
    email: Mapped[str] = mapped_column(String(254), nullable=False)

    # Never store plaintext passwords.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("1"))

    full_name_ar: Mapped[str | None] = mapped_column(Unicode(150), nullable=True)
    full_name_en: Mapped[str | None] = mapped_column(Unicode(150), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text(_NOW))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text(_NOW), onupdate=func.sysutcdatetime()
    )


class ProviderMembership(Base):
    """Authorizes a staff account inside one provider / tenant (accounts.staff_permissions: one row per account and provider)."""

    __tablename__ = "staff_permissions"

    __table_args__ = (
        UniqueConstraint("user_id", "provider_id", name="uq_provider_memberships_user_provider"),
        {"schema": "accounts", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.staff_accounts.id"), nullable=False)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=False)
    role_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.roles.id"), nullable=False)

    # Required only when the role is Doctor (the database trigger enforces it).
    doctor_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.doctors.id"), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text(_NOW))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text(_NOW), onupdate=func.sysutcdatetime()
    )

    _new_role = None  # the role code to store at the next save; not a column

    @hybrid_property
    def role(self) -> str | None:
        if self._new_role is not None:
            return self._new_role
        return None if self.role_name is None else role_code(self.role_name)

    @role.inplace.setter
    def _set_role(self, code: str) -> None:
        self._new_role = code
        self.role_id = None  # resolved from accounts.roles when the row is saved

    @role.inplace.comparator
    @classmethod
    def _role_comparator(cls) -> _RoleComparator:
        return _RoleComparator(cls)


ProviderMembership.role_name = column_property(
    select(Role.rolename).where(Role.id == ProviderMembership.role_id).correlate_except(Role).scalar_subquery()
)


@event.listens_for(UserAccount, "before_update")
def _fixed_login_email(mapper, connection, account) -> None:
    if inspect(account).attrs.email.history.has_changes():
        raise ValueError("The login email of a staff account cannot be changed.")


@event.listens_for(ProviderMembership, "before_insert")
@event.listens_for(ProviderMembership, "before_update")
def _resolve_role(mapper, connection, membership) -> None:
    if membership._new_role is None:
        return
    role_id = connection.execute(select(role_id_for(membership._new_role))).scalar()
    if role_id is None:
        raise ValueError(f"unknown role: {membership._new_role}")
    membership.role_id = role_id


@event.listens_for(ProviderMembership, "refresh")
def _forget_new_role(membership, context, attrs) -> None:
    membership._new_role = None
