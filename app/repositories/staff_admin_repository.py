"""Storage for Provider Admin staff management (P3-07). Every query is scoped by provider_id. Nothing here commits; the service owns
the transaction so an account, its membership, its forced-password-change flag and the audit row are saved together."""
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.auth import ProviderMembership, UserAccount


class StaffAdminRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def get_membership(self, *, provider_id: UUID, membership_id: UUID) -> tuple[ProviderMembership, UserAccount] | None:
        row = self.session.execute(
            select(ProviderMembership, UserAccount)
            .join(UserAccount, UserAccount.id == ProviderMembership.user_id)
            .where(ProviderMembership.id == membership_id, ProviderMembership.provider_id == provider_id)
        ).first()
        return None if row is None else (row[0], row[1])

    def list_staff(
        self, *, provider_id: UUID, role: str | None, is_active: bool | None, limit: int, offset: int
    ) -> tuple[list[tuple[ProviderMembership, UserAccount]], int]:
        conditions = [ProviderMembership.provider_id == provider_id]
        if role is not None:
            conditions.append(ProviderMembership.role == role)
        if is_active is not None:
            conditions.append(ProviderMembership.is_active == is_active)
        base = select(ProviderMembership, UserAccount).join(UserAccount, UserAccount.id == ProviderMembership.user_id).where(*conditions)
        total = self.session.scalar(select(func.count()).select_from(ProviderMembership).where(*conditions)) or 0
        rows = self.session.execute(base.order_by(UserAccount.email).limit(limit).offset(offset)).all()
        return [(m, u) for m, u in rows], total

    def doctor_has_active_account(self, *, provider_id: UUID, doctor_id: UUID) -> bool:
        return bool(
            self.session.scalar(
                select(func.count()).select_from(ProviderMembership).where(
                    ProviderMembership.provider_id == provider_id,
                    ProviderMembership.doctor_id == doctor_id,
                    ProviderMembership.is_active == True,  # noqa: E712
                )
            )
        )