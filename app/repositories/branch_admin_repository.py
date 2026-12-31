"""Storage for Provider Admin branch management (P3-05). Every query is scoped by provider_id: a branch of another provider is simply
not found. Nothing here commits; the service owns the transaction (a change and its audit row are saved together)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.branch import Branch


class BranchAdminRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def get(self, *, provider_id: int, branch_id: int) -> Branch | None:
        return self.session.scalar(select(Branch).where(Branch.id == branch_id, Branch.provider_id == provider_id))

    def get_by_code(self, *, provider_id: int, code: str) -> Branch | None:
        return self.session.scalar(select(Branch).where(Branch.provider_id == provider_id, func.upper(Branch.code) == code.upper()))

    def add(self, branch: Branch) -> Branch:
        self.session.add(branch)
        self.session.flush()
        return branch

    def list(self, *, provider_id: int, is_active: bool | None, limit: int, offset: int) -> tuple[list[Branch], int]:
        conditions = [Branch.provider_id == provider_id]
        if is_active is not None:
            conditions.append(Branch.is_active == is_active)
        total = self.session.scalar(select(func.count()).select_from(Branch).where(*conditions)) or 0
        rows = list(self.session.scalars(select(Branch).where(*conditions).order_by(Branch.code, Branch.id).limit(limit).offset(offset)))
        return rows, total

    def count_active(self, *, provider_id: int) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Branch).where(Branch.provider_id == provider_id, Branch.is_active == True)  # noqa: E712
        ) or 0