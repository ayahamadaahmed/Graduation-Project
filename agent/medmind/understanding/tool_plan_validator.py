from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .capabilities import (
    READ_ONLY_SIDE_QUESTION_CAPABILITIES,
)
from medmind.entity_resolution.normalize import normalize

from .expected_input import invented_identifier
from .tool_planner import ToolPlan
from .operation_change import read_operation_change

@dataclass(frozen=True)
class ToolPlanValidationResult:
    valid: bool
    reason: str = ""


_normalize_text = normalize            # the one text normalization (entity_resolution.normalize)


def _value_mentioned_in_message(
    *,
    message: str,
    value: Any,
) -> bool:

    if value is None:
        return False

    normalized_message = (
        _normalize_text(
            message
        )
    )

    normalized_value = (
        _normalize_text(
            value
        )
    )

    if not normalized_value:
        return False

    # Exact phrase appears in the message.
    if normalized_value in normalized_message:
        return True

    # Allow natural shortened forms.
    #
    # Example:
    # context value = "الساعة ستة"
    # user says     = "خليها ستة"
    #
    # "ستة" is enough to prove that the value
    # came from the current message.
    ignored_tokens = {
        "الساعه",
        "الساعة",
        "يوم",
        "الدكتور",
        "دكتور",
        "الدكتوره",
        "دكتوره",
    }

    value_tokens = [
        token
        for token
        in normalized_value.split()
        if token
        not in ignored_tokens
    ]

    message_tokens = set(
        normalized_message.split()
    )

    return (
        bool(value_tokens)
        and all(
            token in message_tokens
            for token in value_tokens
        )
    )


def _leading_confirmation_signal(
    message: str,
) -> str | None:

    normalized = _normalize_text(
        message
    )

    if not normalized:
        return None

    first_token = (
        normalized
        .split()[0]
        .strip(
            ".,!?؟،:;"
        )
    )

    yes_values = {
        "ايوه",
        "ايوة",
        "نعم",
        "yes",
        "aywa",
    }

    no_values = {
        "لا",
        "لاء",
        "no",
        "la2",
    }

    if first_token in yes_values:
        return "yes"

    if first_token in no_values:
        return "no"

    return None

_OFFERED_AT = {"awaiting_doctor": ("doctor_name", "offered_doctors"), "awaiting_service": ("service_name", "offered_services"),
               "awaiting_specialty": ("specialty_name", "offered_specialties")}


def _ungrounded_choice(message: str, arguments: dict[str, Any], context: dict[str, Any]) -> str | None:
    """The argument a model filled with a name that is neither one of the options just shown nor in the patient's own message: an
    invented doctor, service or specialty. (A name the patient typed is checked against the database by the workflow.)"""
    pair = _OFFERED_AT.get(str(context.get("stage") or ""))
    offered = [str(o) for o in context.get(pair[1]) or [] if o] if pair else []
    value = arguments.get(pair[0]) if pair else None
    if not offered or not value:
        return None
    if normalize(value) in {normalize(o) for o in offered} or _value_mentioned_in_message(message=message, value=value):
        return None
    return pair[0]


class ToolPlanValidator:

    """
    Validate semantic consistency of a planner result.

    This validator is different from schema validation.

    Schema validation checks:
    - valid JSON
    - valid ToolPlan
    - allowed capability
    - allowed arguments

    This validator checks whether the result makes sense
    with the current conversation state.
    """

    @staticmethod
    def validate(
        *,
        message: str,
        result: ToolPlan,
        context: dict[str, Any] | None = None,
    ) -> ToolPlanValidationResult:

        context = context or {}

        # ----------------------------------------------------
        # Ambiguous results are valid planner outcomes.
        # The workflow/orchestrator decides what to do next.
        # ----------------------------------------------------

        if result.status == "ambiguous":
            return ToolPlanValidationResult(
                valid=True,
            )

        # ----------------------------------------------------
        # Selected result must contain a capability.
        # Normally caught earlier, but keep this guard here.
        # ----------------------------------------------------

        invented = invented_identifier(
            result.arguments or {},
            message,
        )

        if invented is not None:
            return ToolPlanValidationResult(
                valid=False,
                reason=f"{invented}_not_in_message",
            )

        if not result.capability:
            return ToolPlanValidationResult(
                valid=False,
                reason="selected_without_capability",
            )
        invented_choice = _ungrounded_choice(message, result.arguments or {}, context)
        if invented_choice is not None:
            return ToolPlanValidationResult(valid=False, reason=f"{invented_choice}_not_offered")

        active_capability = context.get(
            "active_capability"
        )

        stage = context.get(
            "stage"
        )

        # requested: what the message asks for; negated: what it says NOT to do ("don't cancel, move it")
        explicit_operations, negated_operations = read_operation_change(message, active_capability)

        # a model must not start the very operation the patient just said no to (staying in the flow in progress is
        # still allowed: there "don't cancel" is the answer to its confirmation question)
        if result.capability in negated_operations and result.capability != active_capability:
            return ToolPlanValidationResult(
                valid=False,
                reason="negated_operation",
            )

        allowed_explicit_operation_switch = (
            result.capability
            in explicit_operations
        )

        is_contextual_stage = (
            isinstance(stage, str)
            and stage.startswith("awaiting_")
        )

        if (
            active_capability
            and is_contextual_stage
            and result.capability != active_capability
            and result.capability
            not in READ_ONLY_SIDE_QUESTION_CAPABILITIES
            and not allowed_explicit_operation_switch
        ):
            return ToolPlanValidationResult(
                valid=False,
                reason="contextual_capability_mismatch",
            )

        # ----------------------------------------------------
        # Confirmation / correction semantic guards
        # ----------------------------------------------------

        pending_confirmation = bool(
            context.get(
                "pending_confirmation"
            )
        )

        collected_arguments = (
            context.get(
                "collected_arguments"
            )
            or {}
        )

        result_arguments = (
            result.arguments
            or {}
        )

        if pending_confirmation:

            for (
                argument_name,
                argument_value,
            ) in result_arguments.items():

                if (
                    argument_name
                    not in collected_arguments
                ):
                    continue

                previous_value = (
                    collected_arguments[
                        argument_name
                    ]
                )

                if (
                    _normalize_text(
                        argument_value
                    )
                    != _normalize_text(
                        previous_value
                    )
                ):
                    continue

                if (
                    _value_mentioned_in_message(
                        message=message,
                        value=argument_value,
                    )
                ):
                    continue

                return ToolPlanValidationResult(
                    valid=False,
                    reason=(
                        "copied_context_argument"
                    ),
                )

        if (
            pending_confirmation
            and result_arguments
            and result.confirmation
            != "unknown"
        ):
            return ToolPlanValidationResult(
                valid=False,
                reason=(
                    "replacement_with_confirmation"
                ),
            )

        correction_argument_map = {
            "patient_name": {
                "patient_name",
            },
            "phone": {
                "phone",
            },
            "doctor": {
                "doctor_name",
            },
            "schedule": {
                "date_text",
                "time_text",
            },
            "time": {
                "time_text",
            },
            "national_id": {
                "national_id",
            },
        }

        correction_target = (
            result.correction_target
        )

        if correction_target:

            target_arguments = (
                correction_argument_map.get(
                    correction_target,
                    set(),
                )
            )

            has_replacement = any(
                argument_name
                in result_arguments
                and result_arguments[
                    argument_name
                ]
                not in {
                    None,
                    "",
                }
                for argument_name
                in target_arguments
            )

            if has_replacement:

                return ToolPlanValidationResult(
                    valid=False,
                    reason=(
                        "correction_target_has_replacement"
                    ),
                )

        if (
            pending_confirmation
            and result.confirmation
            in {
                "yes",
                "no",
            }
        ):

            message_signal = (
                _leading_confirmation_signal(
                    message
                )
            )

            if (
                message_signal
                and message_signal
                != result.confirmation
            ):
                return ToolPlanValidationResult(
                    valid=False,
                    reason=(
                        "confirmation_contradicts_message"
                    ),
                )        

        return ToolPlanValidationResult(
            valid=True,
        )