from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_serializer,
)

from typing import Literal

class AIChatRequest(BaseModel):

    session_id: str = Field(
        min_length=1,
        max_length=128,
    )

    message: str = Field(
        min_length=1,
        max_length=4000,
    )

    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ] 

    attachment_ids: list[str] = Field(
        default_factory=list,
        max_length=20,                    # Folder 08 (WP7): a bounded collection
    )

    @field_validator(
        "session_id",
        "message",
    )
    @classmethod
    def strip_text(
        cls,
        value: str,
    ) -> str:

        value = value.strip()

        if not value:
            raise ValueError(
                "Value cannot be empty."
            )

        return value

    @field_validator(
        "attachment_ids",
    )
    @classmethod
    def strip_attachment_ids(
        cls,
        values: list[str],
    ) -> list[str]:

        normalized: list[str] = []

        for value in values:

            value = value.strip()

            if not value:
                raise ValueError(
                    "attachment_ids cannot "
                    "contain empty values."
                )

            if len(value) > 128:          # Folder 08 (WP7)
                raise ValueError(
                    "attachment_ids values "
                    "are too long."
                )

            normalized.append(
                value
            )

        return normalized    


class AIChatResponse(BaseModel):

    session_id: str

    reply: str

    stage: str

    intent: str | None = None

    language: str | None = None

    awaiting_confirmation: bool = False

    appointment_reference: str | None = None

    error_code: str | None = None
    
    nlu_source: str | None = None

    nlu_provider: str | None = None

    operation_id: str | None = None

    operation_type: str | None = None

    operation_status: str | None = None
    
    # -----------------------------
    # NLG observability
    # -----------------------------

    response_type: str | None = None
    route: str | None = None
    nlg_source: str | None = None

    nlg_guard_passed: bool | None = None

    nlg_violations: list[str] = Field(
        default_factory=list,
    )

    nlg_fallback_reason: str | None = None

    # Folder 15 (additive): which agent answered ("booking" | "medical_information"); a medical answer's knowledge sources
    # (document id, title, section), its SUGGESTED next actions (catalog names only; never a booking) and the booking progress it left
    # unchanged. Existing clients can ignore all four.
    agent: str = "booking"
    sources: list[dict] = Field(default_factory=list)
    suggested_actions: list[dict] = Field(default_factory=list)
    booking_progress: dict | None = None

    @model_serializer(mode="wrap")
    def _booking_answers_keep_their_shape(self, handler):
        """A Booking Agent answer serializes exactly as before Folder 15 (the four fields above appear only on a medical answer)."""
        data = handler(self)
        if self.agent == "booking" and isinstance(data, dict):
            for name in ("agent", "sources", "suggested_actions", "booking_progress"):
                data.pop(name, None)
        return data