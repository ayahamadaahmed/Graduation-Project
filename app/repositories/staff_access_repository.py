"""Storage of staff permission and branch grants (P2-18). Nothing here commits; the service owns the transaction. Grants are never
deleted: revoking sets revoked_at, so the history stays."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.auth import ProviderMembership
from app.models.branch import Branch
from app.security.role_access import capabilities, role_permissions
from app.models.staff_access import StaffBranchAccess, StaffPermission


class StaffAccessRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    # --------------------------------------------------------------- reading
    def active_permissions(self, *, provider_id: UUID, membership_id: UUID) -> frozenset[str]:
        """What the member's ROLE allows (accounts.role_permissions). There are no individual grants."""
        self.session.expire_all()
        membership = self.session.scalar(select(ProviderMembership).where(
            ProviderMembership.id == membership_id, ProviderMembership.provider_id == provider_id,
            ProviderMembership.is_active == True))  # noqa: E712
        if membership is None:
            return frozenset()
        return capabilities(membership.role, role_permissions(self.session, membership.role))

    def active_branch_ids(self, *, provider_id: UUID, membership_id: UUID) -> frozenset[UUID]:
        """Granted branches that are still ACTIVE branches of the provider (a deactivated branch grants nothing)."""
        self.session.expire_all()
        return frozenset(self.session.scalars(
            select(StaffBranchAccess.branch_id)
            .join(Branch, Branch.id == StaffBranchAccess.branch_id)
            .where(StaffBranchAccess.provider_id == provider_id, StaffBranchAccess.membership_id == membership_id,
                   StaffBranchAccess.revoked_at.is_(None), Branch.provider_id == provider_id, Branch.is_active == True)))  # noqa: E712

    def branches_by_ids(self, *, provider_id: UUID, ids: list[UUID]) -> list[Branch]:
        return list(self.session.scalars(select(Branch).where(Branch.provider_id == provider_id, Branch.id.in_(ids))))

    # --------------------------------------------------------------- writing
    def replace_permissions(self, *, provider_id: UUID, membership_id: UUID, codes: set[str], by_user_id: UUID, now: datetime) -> tuple[set[str], set[str]]:
        """Make the active set equal ``codes``. Returns (granted, revoked) so the audit can say what changed."""
        rows = list(self.session.scalars(select(StaffPermission).where(
            StaffPermission.provider_id == provider_id, StaffPermission.membership_id == membership_id, StaffPermission.revoked_at.is_(None))))
        current = {r.permission_code for r in rows}
        for row in rows:
            if row.permission_code not in codes:
                row.revoked_at = now
        self.session.flush()
        for code in sorted(codes - current):
            self.session.add(StaffPermission(provider_id=provider_id, membership_id=membership_id, permission_code=code,
                                             granted_by_user_id=by_user_id, granted_at=now))
        self.session.flush()
        return codes - current, current - codes

    def replace_branches(self, *, provider_id: UUID, membership_id: UUID, branch_ids: set[UUID], by_user_id: UUID, now: datetime) -> tuple[set[UUID], set[UUID]]:
        rows = list(self.session.scalars(select(StaffBranchAccess).where(
            StaffBranchAccess.provider_id == provider_id, StaffBranchAccess.membership_id == membership_id, StaffBranchAccess.revoked_at.is_(None))))
        current = {r.branch_id for r in rows}
        for row in rows:
            if row.branch_id not in branch_ids:
                row.revoked_at = now
        self.session.flush()
        for branch_id in sorted(branch_ids - current, key=str):
            self.session.add(StaffBranchAccess(provider_id=provider_id, membership_id=membership_id, branch_id=branch_id,
                                               granted_by_user_id=by_user_id, granted_at=now))
        self.session.flush()
        return branch_ids - current, current - branch_ids