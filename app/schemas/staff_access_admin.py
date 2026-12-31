"""Shapes of the Provider Admin routes that grant permissions and branches to staff (P2-18)."""
from app.core.ids import EntityId

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PermissionsRequest(_Strict):
    # the complete list the staff member should hold afterwards (an empty list revokes everything)
    permissions: list[str] = Field(max_length=30)


class BranchesRequest(_Strict):
    # the complete list of branches the staff member should see afterwards (an empty list means no branch: sees nothing)
    branch_ids: list[EntityId] = Field(max_length=100)


class StaffAccessRead(BaseModel):
    membership_id: EntityId
    role: str
    permissions: list[str]
    branch_ids: list[EntityId]