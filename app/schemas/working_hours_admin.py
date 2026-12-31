"""Shape of the Provider Admin change of existing working hours (P3-09). The doctor, the branch and the day cannot change (create new
hours instead); unknown fields are refused. Creating hours keeps using the existing WorkingHourCreate shape."""
from datetime import time

from pydantic import BaseModel, ConfigDict, Field, model_validator


class WorkingHourUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time | None = None
    end_time: time | None = None
    slot_duration_minutes: int | None = Field(default=None, ge=5, le=240)

    @model_validator(mode="after")
    def validate_update(self) -> "WorkingHourUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        for key in self.model_fields_set:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be set to null")
        return self

    def changes(self) -> dict:
        return {key: getattr(self, key) for key in self.model_fields_set}