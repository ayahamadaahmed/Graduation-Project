from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)
from medmind.resolvers.time import (
    TimeConstraint,
    parse_time_constraint,
    usual_hours,
)

from medmind.entity_ids import EntityId
from medmind.resolvers.date import means_soonest, resolve_date
from datetime import date

from medmind.state.conversation import (
    ConversationMemory,
)

from medmind.engine.discovery.session.context import (
    GlobalDiscoveryContext,
)


class GlobalSearchPatch(BaseModel):
    """
    Validated updates extracted by the AI.

    Only explicitly supplied fields are applied.
    Missing fields preserve their previous values.
    """

    model_config = ConfigDict(
        extra="forbid",
    )

    specialty: str | None = Field(
        default=None,
        max_length=160,
    )

    service_query: str | None = Field(
        default=None,
        max_length=160,
    )

    lab_tests: tuple[str, ...] = Field(
        default=(),
        max_length=20,
    )

    soonest: bool = False

    doctor_name: str | None = Field(
        default=None,
        max_length=160,
    )

    # Folder 21 Gate 1: set by the server only (see GlobalSearchCriteria.doctor_id)
    doctor_id: EntityId | None = None

    target_date: date | None = None

    not_before: time | None = None
    time_constraint: TimeConstraint | None = None

    location: str | None = Field(
        default=None,
        max_length=160,
    )

    sector_type: Literal[
        "public",
        "private",
    ] | None = None

    consultation_mode: Literal[
        "in_person",
        "online",
    ] | None = None

    date_only: bool | None = None

    # Provider types of a provider search. Never None: clearing the type means "all types" (see global_discovery_turn.py).
    org_types: tuple[
        Literal[
            "clinic",
            "hospital",
            "medical_center",
            "diagnostic_lab",
        ],
        ...,
    ] | None = Field(
        default=None,
        max_length=4,
    )


@dataclass(frozen=True)
class GlobalTurnContext:
    """
    Minimal context needed by the AI.

    Avoids sending the full conversation
    history on every request.
    """

    message: str
    criteria: dict[str, Any]
    revision: int
    last_assistant_reply: str | None


class GlobalTurnAdapter:

    def __init__(
        self,
        *,
        memory: ConversationMemory,
    ) -> None:

        self.memory = memory

    @staticmethod
    def _validate_session(
        *,
        trusted_session_id: str,
        context: GlobalDiscoveryContext,
    ) -> None:

        if context.session_id != trusted_session_id:
            raise PermissionError(
                "Conversation session mismatch."
            )

    async def prepare_turn(
        self,
        *,
        trusted_session_id: str,
        context: GlobalDiscoveryContext,
        message: str,
    ) -> GlobalTurnContext:
        """
        Build compact AI context using existing
        conversation history and booking state.

        trusted_session_id must be resolved by
        a trusted API session mechanism.
        """

        self._validate_session(
            trusted_session_id=trusted_session_id,
            context=context,
        )

        message = message.strip()

        if not message or len(message) > 4000:
            raise ValueError(
                "Invalid user message."
            )

        recent = await self.memory.get_recent(
            trusted_session_id
        )

        last_assistant_reply = next(
            (
                item.content
                for item in reversed(recent)
                if item.role == "assistant"
            ),
            None,
        )

        return GlobalTurnContext(
            message=message,
            criteria=context.criteria.model_dump(
                mode="json",
            ),
            revision=context.revision,
            last_assistant_reply=last_assistant_reply,
        )

    def apply_update(
        self,
        *,
        context: GlobalDiscoveryContext,
        patch: GlobalSearchPatch,
    ) -> GlobalDiscoveryContext:
        """
        Apply validated AI updates.

        Uses a copy to avoid changing the
        current state before persistence.

        GlobalDiscoveryContext automatically
        invalidates offered slots when
        search criteria change.
        """

        updated = context.model_copy(
            deep=True,
        )

        changes = patch.model_dump(
            exclude_unset=True,
        )

        if changes:
            updated.update_criteria(
                **changes,
            )

        return updated

    async def remember_exchange(
        self,
        *,
        trusted_session_id: str,
        context: GlobalDiscoveryContext,
        user_message: str,
        assistant_reply: str,
    ) -> None:
        """
        Record a completed exchange using
        the existing ConversationMemory.

        Call only after the validated booking
        state has been successfully committed.
        """

        self._validate_session(
            trusted_session_id=trusted_session_id,
            context=context,
        )

        await self.memory.add_user_message(
            session_id=trusted_session_id,
            content=user_message,
        )

        await self.memory.add_assistant_message(
            session_id=trusted_session_id,
            content=assistant_reply,
        )

    def apply_date_text(
        self,
        *,
        context: GlobalDiscoveryContext,
        date_text: str | None,
        today: date,
    ) -> GlobalDiscoveryContext:
        """
        Resolve date using the existing MedMind resolver.

        Preserve existing state when no date is provided.
        Reject unsupported or past dates.
        """

        if date_text is None:
            return context.model_copy(deep=True)

        soonest = means_soonest(date_text, asked=True)
        resolved = today if soonest else resolve_date(
            date_text,
            today=today,
            previous=context.criteria.target_date,       # "the Sunday after it"
        )

        if resolved is None:
            raise ValueError(
                "Date could not be resolved. "
                "Ask the patient to clarify."
            )

        if resolved < today:
            raise ValueError(
                "Cannot search booking slots in the past."
            )

        return self.apply_update(
            context=context,
            patch=GlobalSearchPatch(target_date=resolved, soonest=soonest),
        )

    def apply_time_text(
        self,
        *,
        context: GlobalDiscoveryContext,
        time_text: str | None,
    ) -> GlobalDiscoveryContext:
        """
        Resolve a structured time expression using
        the existing MedMind Time Resolver.

        Preserve previous state if no time is supplied.
        Invalidate stale slots when time changes.
        """

        if time_text is None or not time_text.strip():
            return context.model_copy(deep=True)

        constraint = usual_hours(
            parse_time_constraint(
                time_text
            )
        )

        if constraint is None:
            raise ValueError(
                "Could not resolve time preference."
            )

        return self.apply_update(
            context=context,
            patch=GlobalSearchPatch(
                time_constraint=constraint,

                # Clear the legacy time filter to
                # avoid conflicting constraints.
                not_before=None,
            ),
        )