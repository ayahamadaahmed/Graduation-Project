from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from medmind.engine.discovery.session.context import (
    GlobalSearchCriteria,
)


Language = Literal["ar", "en"]


@dataclass(frozen=True, slots=True)
class SearchPolicyDecision:
    ready: bool
    missing_field: str | None = None
    question: str | None = None


# Configurable discovery requirements.
# These determine search readiness, NOT booking authorization.
SEARCH_TARGET_FIELDS = {
    "doctor": (
        "specialty",
        "service_query",
        "doctor_name",
    ),
    "lab": (
        "service_query",
        "lab_tests",
    ),
}


QUESTIONS = {
    "search_target": {
        "ar": "التخصص أو الخدمة المطلوبة إيه؟",
        "en": "Which specialty or service are you looking for?",
    },
    "lab_tests": {
        "ar": "أنهي تحليل بالظبط؟",
        "en": "Which test exactly?",
    },
    "target_date": {
        "ar": "أنهي يوم يناسب حضرتك؟",
        "en": "Which day suits you?",
    },
    "future_date": {
        "ar": "أنهي يوم جاي يناسب حضرتك؟",
        "en": "Which future date would you prefer?",
    },
    "time_clarification": {
        "ar": "الساعة دي الصبح ولا بالليل؟",
        "en": "Do you mean AM or PM?",
    },
}


def evaluate_search_readiness(
    criteria: GlobalSearchCriteria,
    *,
    today: date,
    language: Language = "ar",
) -> SearchPolicyDecision:
    """
    Decide whether discovery can begin.

    Uses validated structured criteria.
    Does not call an LLM or execute booking tools.

    'today' must be resolved using the
    trusted search/provider timezone.
    """

    required_targets = SEARCH_TARGET_FIELDS[
        criteria.booking_type
    ]

    has_target = any(
        bool(getattr(criteria, field))
        for field in required_targets
    )

    if not has_target:
        missing = (
            "lab_tests"
            if criteria.booking_type == "lab"
            else "search_target"
        )

        return SearchPolicyDecision(
            ready=False,
            missing_field=missing,
            question=QUESTIONS[missing][language],
        )

    # Stage 3D: a laboratory search finds laboratories and their tests; no laboratory time is checked, so it needs no day (a day
    # the patient says is still kept, and a past one is still refused).
    if criteria.target_date is None and criteria.booking_type != "lab":
        return SearchPolicyDecision(
            ready=False,
            missing_field="target_date",
            question=QUESTIONS["target_date"][language],
        )

    if criteria.target_date is not None and criteria.target_date < today:
        return SearchPolicyDecision(
            ready=False,
            missing_field="target_date",
            question=QUESTIONS["future_date"][language],
        )

    if (
        criteria.time_constraint is not None
        and criteria.time_constraint.ambiguous
    ):
        return SearchPolicyDecision(
            ready=False,
            missing_field="time_clarification",
            question=QUESTIONS[
                "time_clarification"
            ][language],
        )    

    return SearchPolicyDecision(
        ready=True,
    )