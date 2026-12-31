"""The planner (Component 7): one prompt, one reading of a patient's message, for every place and every operation.

  read_message(...)          asks Qwen, then GPT (medmind.models.requests), and checks the answer in code
  GlobalDiscoveryPlan        what the Global chat uses of it
  medmind.understanding      what one provider's booking agent uses of it (planner.py there), until Component 10 joins the two engines

A plan only says what the message says. It holds no id, and nothing in it is trusted: the server checks names, days and choices again.
"""
from __future__ import annotations

import json

from typing import Any, Literal, TYPE_CHECKING

from medmind import llm_trace
from medmind.consultation_policy import explicit_consultation_mode
from medmind.engine.discovery.planning.grounding import ground_plan
from medmind.models.requests import ModelPair
from medmind.engine.discovery.replies.generator import models_for_replies
from medmind.entity_resolution.normalize import normalize
from medmind.prompts.planner import PLAN_FIELDS, PLAN_SCHEMA, PLANNER_PROMPT

if TYPE_CHECKING:
    from medmind.engine.discovery.session.adapter import (
        GlobalTurnContext,
    )

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


ProviderType = Literal[
    "clinic",
    "hospital",
    "medical_center",
    "diagnostic_lab",
]


# What a patient may ask to have removed from a search ("any location", "public or private, either is fine").
CLEARABLE_FILTERS = (
    "location",
    "sector_type",
    "org_types",
    "service_query",
    "specialty",
    "doctor_name",
    "time_constraint",
)

ClearableFilter = Literal[
    "location",
    "sector_type",
    "org_types",
    "service_query",
    "specialty",
    "doctor_name",
    "time_constraint",
]

# "أي وقت" is no time: it removes the time asked for before.
_ANY_TIME = frozenset(normalize(w) for w in ("أي وقت", "في أي وقت", "أي ميعاد", "أي ساعة", "مش فارق الوقت", "any time", "anytime", "at any time",
                                             "whenever", "ay wa2t", "fe ay wa2t", "ay ma3ad"))

# Does a message continue the active search or start a different one?
SearchScope = Literal["new", "refine"]

# p50: what an information question asks about the places of the conversation (never a search across providers, never a booking)
InfoTopic = Literal[
    "locations", "specialties", "doctors", "services", "lab_tests", "working_hours", "contact", "prices", "insurance",
    "expertise", "preparation", "description", "duration",                # answered from the catalog (turn/information.py)
]
INFO_TOPICS = ("locations", "specialties", "doctors", "services", "lab_tests", "working_hours", "contact", "prices", "insurance", "expertise", "preparation",
               "description", "duration")
# "listed": the places of the last list; "current": the one place being talked about; a named place is in provider_reference
InfoTarget = Literal["listed", "current"]

# Provider types of a doctor search / of a lab search / of "no type condition".
DOCTOR_ORG_TYPES = ["clinic", "hospital", "medical_center"]
LAB_ORG_TYPES = ["diagnostic_lab"]
ALL_ORG_TYPES = ["clinic", "hospital", "medical_center", "diagnostic_lab"]


# A country is not a place to filter on: every branch is in it.
COUNTRY_ONLY = frozenset({
    "egypt",
    "arab republic of egypt",
    "مصر",
    "جمهورية مصر العربية",
    "masr",
})


class GlobalDiscoveryPlan(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    action: Literal[
        "search",
        "clarify",
    ]

    booking_type: Literal[
        "doctor",
        "lab",
    ] | None = None

    specialty: str | None = Field(
        default=None,
        max_length=160,
    )

    doctor_name: str | None = Field(
        default=None,
        max_length=160,
    )

    date_text: str | None = Field(
        default=None,
        max_length=100,
    )

    time_text: str | None = Field(
        default=None,
        max_length=100,
    )

    # The patient explicitly refuses other days (True), explicitly accepts them (False), or did not say (None).
    date_only: bool | None = None

    consultation_mode: Literal[
        "in_person",
        "online",
    ] | None = None

    lab_tests: list[str] = Field(
        default_factory=list,
        max_length=20,
    )

    org_types: list[ProviderType] = Field(
        default_factory=list,
        max_length=4,
    )

    service_query: str | None = Field(
        default=None,
        max_length=160,
    )

    location: str | None = Field(
        default=None,
        max_length=120,
    )

    sector_type: Literal[
        "public",
        "private",
    ] | None = None

    # "new": a different search (nothing from the active one applies); "refine": it continues the active one; None: not stated.
    search_scope: SearchScope | None = None

    # Stage 3C: the patient's OWN words pointing at one place of the list shown before ("التاني", "رقم 2", "مستشفى القاهرة التخصصي");
    # never an id. The server checks the words are in the message and resolves them against the session's list.
    provider_reference: str | None = Field(
        default=None,
        max_length=100,
    )

    # p50: an information question about the places of the conversation (see INFORMATION QUESTIONS in the prompt); the server
    # answers it from the public catalog and never books, chooses or searches because of it.
    info_topic: InfoTopic | None = None
    info_target: InfoTarget | None = None

    # D1: the patient asks to cancel or move an appointment already booked (the server still verifies the phone and confirms)
    manage: Literal["cancel", "reschedule", "view"] | None = None

    @field_validator("manage", mode="before")
    @classmethod
    def clean_manage(cls, value):
        value = value.strip().lower() if isinstance(value, str) else None
        return value if value in ("cancel", "reschedule", "view") else None

    @field_validator("info_topic", "info_target", mode="before")
    @classmethod
    def clean_info(cls, value):
        """Anything other than a known value (any case) means no information question: never a guess."""
        if not isinstance(value, str):
            return None
        value = value.strip().lower()
        return value if value in INFO_TOPICS + ("listed", "current") else None

    @model_validator(mode="before")
    @classmethod
    def any_time_is_not_a_time(cls, data):
        if isinstance(data, dict) and isinstance(data.get("time_text"), str) and normalize(data["time_text"]) in _ANY_TIME:
            cleared = data.get("clear_filters") if isinstance(data.get("clear_filters"), list) else []
            return {**data, "time_text": None, "clear_filters": [*cleared, "time"]}
        return data

    @model_validator(mode="before")
    @classmethod
    def the_platform_is_not_a_place(cls, data):
        """Stabilization increment 2: "MedMind" (or "the app") as a location is this platform: no place, a new search."""
        from medmind.engine.discovery.planning.intent import is_platform

        if isinstance(data, dict) and is_platform(data.get("location")):
            data = {**data, "location": None}
            if data.get("action") == "search":
                data["search_scope"] = "new"
        return data

    @model_validator(mode="before")
    @classmethod
    def info_question_is_not_a_search(cls, data):
        """
        p50: an information question needs no provider type. A model that marked one as a search without a type, or as a question
        with types, answered a valid question in a shape the search rules refuse: the types are dropped (nothing is searched for an
        information question). A plan without info_topic is never changed here.
        """
        topic = data.get("info_topic") if isinstance(data, dict) else None
        if not isinstance(topic, str) or topic.strip().lower() not in INFO_TOPICS:
            return data
        if data.get("action") == "search" and not data.get("org_types"):
            return {**data, "action": "clarify"}
        if data.get("action") == "clarify" and data.get("org_types"):
            return {**data, "org_types": []}
        return data

    @field_validator("provider_reference", mode="before")
    @classmethod
    def clean_provider_reference(cls, value):
        if not isinstance(value, str) or not value.strip():
            return None
        return " ".join(value.split())[:100]

    @field_validator("search_scope", mode="before")
    @classmethod
    def clean_search_scope(cls, value):
        if not isinstance(value, str):
            return None

        value = value.strip().lower()

        return value if value in ("new", "refine") else None

    # Filters the patient asks to remove in this message.
    clear_filters: list[ClearableFilter] = Field(
        default_factory=list,
        max_length=7,
    )

    @field_validator("clear_filters", mode="before")
    @classmethod
    def clean_clear_filters(cls, value):
        """Known filter names, once each. Anything else is ignored: it can never clear anything."""
        if not isinstance(value, (list, tuple)):
            return []

        names: list[str] = []

        for item in value:
            if isinstance(item, str):
                item = item.strip().lower()
                item = "time_constraint" if item in ("time", "time_text") else item

                if item in CLEARABLE_FILTERS and item not in names:
                    names.append(item)

        return names

    @field_validator("sector_type", mode="before")
    @classmethod
    def clean_sector_type(cls, value):
        """Anything other than public / private (any case) means no sector filter."""
        if not isinstance(value, str):
            return None

        value = value.strip().lower()

        return value if value in ("public", "private") else None

    @field_validator("location", mode="before")
    @classmethod
    def clean_location(cls, value):
        """
        A usable place is 2 to 100 characters and not just the country.

        Anything else means no location filter, never a guess.
        """
        if not isinstance(value, str):
            return None

        value = " ".join(value.split())

        if (
            len(value) < 2
            or len(value) > 100
            or value.lower().rstrip(".") in COUNTRY_ONLY
        ):
            return None

        return value

    @model_validator(mode="after")
    def validate_plan(self):
        if (
            self.action == "search"
            and not self.org_types
        ):
            raise ValueError(
                "Search requires provider types."
            )

        if len(set(self.org_types)) != len(self.org_types):
            raise ValueError(
                "Duplicate provider types."
            )

        if (
            self.action == "clarify"
            and self.org_types
        ):
            raise ValueError(
                "Clarification cannot select providers."
            )

        return self


# Folder 07B (GA4): the same meaning written in another harmless form is read, never refused. Strict validation still decides
# everything else; an unknown value means "not stated" (as for sector_type, manage and info_topic), never a guess.
_LIST_FIELDS = ("lab_tests", "org_types", "clear_filters")
_TEXT_FIELDS = ("specialty", "doctor_name", "date_text", "time_text", "service_query", "location", "provider_reference", "patient_name", "phone",
                "national_id", "appointment_reference")
_MODE_WORDS = {"in_person": ("in_person", "in-person", "in person", "inperson", "clinic", "in_clinic", "at_clinic", "visit", "offline",
                             "physical", "face_to_face", "onsite", "on_site"),
               "online": ("online", "video", "virtual", "remote", "telemedicine", "teleconsultation", "tele")}
_ORG_WORDS = {"clinic": ("clinic", "clinics", "medical_clinic"), "hospital": ("hospital", "hospitals"),
              "medical_center": ("medical_center", "medical_centre", "medical_centers", "center", "centre"),
              "diagnostic_lab": ("diagnostic_lab", "lab", "labs", "laboratory", "laboratories", "diagnostic_laboratory")}
_BOOKING_WORDS = {"doctor": ("doctor", "consultation", "doctor_visit", "doctor_appointment", "physician"),
                  "lab": ("lab", "laboratory", "lab_test", "lab_tests", "test", "tests")}


def _word(value: Any) -> str:
    return "_".join(str(value).strip().lower().replace("-", " ").split()) if isinstance(value, str) else ""


def _one_of(value: Any, table: dict[str, tuple[str, ...]]) -> str | None:
    word = _word(value)
    return next((name for name, words in table.items() if word in words), None)


def normalize_plan_shape(data: Any, fields: Any = None) -> tuple[Any, list[str]]:
    """(the plan data in the schema's own form, what was normalized). Only harmless forms of the SAME meaning are accepted: null or one
    string for a list, "true"/"false" for a flag, a number for a text, a known synonym of a visit mode, place type or booking type.
    Keys the schema does not know are dropped (only their COUNT is logged): no field of the server acts on them. ``action`` stays
    strict: a plan that does not say what to do is still invalid."""
    if not isinstance(data, dict):
        return data, []
    data, done = dict(data), []
    unknown = sorted(set(data) - PLAN_FIELDS - set(fields or GlobalDiscoveryPlan.model_fields))
    for name in PLAN_FIELDS - set(fields or GlobalDiscoveryPlan.model_fields):      # read, but not used by this caller
        data.pop(name, None)
    for name in unknown:
        data.pop(name)
    if unknown:
        done.append(f"unknown_keys:{len(unknown)}")     # a count only: a key the model invented can hold any text
    for name in _LIST_FIELDS:
        value = data.get(name)
        if value is None and name in data:
            data[name] = []
            done.append(f"{name}:null")
        elif isinstance(value, str):
            data[name] = [value] if value.strip() else []
            done.append(f"{name}:text")
    if isinstance(data.get("org_types"), list):
        kept = [t for t in (_one_of(v, _ORG_WORDS) for v in data["org_types"]) if t]
        if kept != data["org_types"]:
            data["org_types"] = list(dict.fromkeys(kept))
            done.append("org_types:words")
    for name in _TEXT_FIELDS:
        value = data.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            data[name] = str(value)
            done.append(f"{name}:number")
        elif isinstance(value, str) and value.strip().casefold() in ("", "null", "none", "n/a"):
            data[name] = None
            done.append(f"{name}:empty")
    if "date_only" in data and not isinstance(data["date_only"], bool) and data["date_only"] is not None:
        data["date_only"] = {"true": True, "false": False}.get(_word(data["date_only"]))
        done.append("date_only:text")
    if data.get("consultation_mode") is not None and data["consultation_mode"] not in ("in_person", "online"):
        said = data["consultation_mode"]
        # the model's own synonyms first, then the shared reader of the patient's words ("في العيادة" copied into the field)
        data["consultation_mode"] = _one_of(said, _MODE_WORDS) or (explicit_consultation_mode(said) if isinstance(said, str) else None)
        done.append("consultation_mode:words")
    if data.get("booking_type") is not None and data["booking_type"] not in ("doctor", "lab"):
        mapped = _one_of(data["booking_type"], _BOOKING_WORDS)
        if mapped is not None:                                  # an unknown booking type stays invalid: it changes what is searched
            data["booking_type"] = mapped
            done.append("booking_type:words")
    return data, done


def repair_plan_data(data: Any, context: Any) -> Any:
    """
    A follow-up such as "any location" or "private only" carries no
    provider type: the search that is already active has one.

    Only with an active search in the conversation, and only when the
    model asked to search without a type, the type is taken from that
    search (provider search: its types; doctor: clinic, hospital,
    medical center; lab: laboratory). Without an active search, or
    with nothing to inherit, the data is returned unchanged and the
    plan validation decides, as before.
    """

    if (
        not isinstance(data, dict)
        or data.get("action") != "search"
        or data.get("org_types")
    ):
        return data

    # Folder 07B (GA4): the prompt's own rule, applied by code. A doctor booking searches clinics, hospitals and medical centers, a lab
    # booking laboratories, unless the patient narrows it; "في العيادة" says how the visit happens, not where (the prompt tells the
    # model so), and must not turn a doctor search into an invalid plan. A search with no booking type still needs its types.
    own = {"doctor": DOCTOR_ORG_TYPES, "lab": LAB_ORG_TYPES}.get(data.get("booking_type"))

    if context is None:
        if own:
            return {**data, "org_types": list(own)}
        # Component 7: the model leaves out what was not said. Who or which test is wanted says what kind of booking it is; a day or a
        # place alone, with nothing being searched, is not a search yet: the patient is asked what is needed.
        if data.get("lab_tests"):
            return {**data, "booking_type": "lab", "org_types": list(LAB_ORG_TYPES)}
        if data.get("specialty") or data.get("doctor_name") or data.get("service_query"):
            return {**data, "booking_type": "doctor", "org_types": list(DOCTOR_ORG_TYPES)}
        return {**data, "action": "clarify"}

    criteria = context.criteria
    kind = criteria.get("booking_type")

    if own and (data.get("search_scope") == "new" or kind in ("doctor", "lab") and kind != data.get("booking_type")):
        # A new search, or a switch between a doctor and a laboratory, that says what it is: its own types, never the old search's.
        return {**data, "org_types": list(own)}

    if data.get("search_scope") == "new":
        # A different search has nothing to inherit: what to look for has to be said.
        return {**data, "action": "clarify"}

    cleared = data.get("clear_filters")
    cleared = cleared if isinstance(cleared, list) else []

    if kind == "discovery":
        inherited = (
            list(ALL_ORG_TYPES)
            if "org_types" in cleared
            else list(criteria.get("org_types") or [])
        )

    elif kind == "doctor":
        inherited = list(DOCTOR_ORG_TYPES)

    elif kind == "lab":
        inherited = list(LAB_ORG_TYPES)

    else:
        inherited = []

    if not inherited:
        return {**data, "org_types": list(own)} if own else data

    return {**data, "org_types": inherited}


def keep_stated_place(plan: "GlobalDiscoveryPlan", message: str) -> "GlobalDiscoveryPlan":
    """
    GA-6: a search the model planned without the ONE place the patient clearly named (a known governorate or district, no removing
    word) keeps that place, as written. A plan with a place, a place being cleared, or any other action is returned unchanged.
    """
    from medmind.entity_resolution.places import stated_place

    if plan.action != "search" or plan.location or "location" in (plan.clear_filters or []):
        return plan
    place = stated_place(message)
    if place is None:
        return plan
    return plan.model_copy(update={"location": place})


def planner_models(qwen: Any, gpt: Any) -> ModelPair:
    """Qwen first, GPT as the fallback, both on the one prompt. GPT must answer in the exact shape (strict JSON schema); it writes every
    field, so it needs more room than Qwen, which leaves out what was not said."""
    return ModelPair(primary=qwen, fallback=gpt, max_tokens=400, schema=PLAN_SCHEMA)


class GlobalPlanningError(RuntimeError):
    pass


_KNOWN_CONDITIONS = ("booking_type", "specialty", "service_query", "doctor_name", "lab_tests", "target_date", "date_only", "location", "sector_type",
                     "consultation_mode", "org_types")


def active_booking(context: GlobalTurnContext | None) -> dict[str, Any] | None:
    """The conditions of the search in progress, as the prompt's "active_booking"; None when nothing is being searched."""
    if context is None or context.criteria.get("booking_type") not in ("doctor", "lab", "discovery"):
        return None
    found = {}
    for name in _KNOWN_CONDITIONS:
        value = context.criteria.get(name)
        if value is None or value == [] or value is False:                  # date_only False is the default: not sent
            continue
        found[name] = value[:160] if isinstance(value, str) else [str(item)[:80] for item in value[:10]] if name in ("lab_tests", "org_types") else value
    return found


class GlobalDiscoveryPlanner:
    """
    Primary: the application's Qwen connection.
    Fallback (optional): the GPT chat model created at start-up.

    Does not create a separate model client.
    Does not execute MCP tools; planning has no side effects.
    """

    def __init__(
        self,
        qwen_planner: Any,
        fallback_model: Any = None,
    ) -> None:
        self.qwen = qwen_planner
        self.fallback_model = fallback_model
        self.models = planner_models(qwen_planner, fallback_model)
        # The same Qwen and GPT write the patient-facing reply (global_reply_generator.py): own circuit, timeouts and logs.
        self.reply_models = models_for_replies(
            qwen_planner,
            fallback_model,
            ModelPair,
        )

    async def plan(
        self,
        message: str,
        *,
        context: GlobalTurnContext | None = None,
    ) -> GlobalDiscoveryPlan:
        """
        Extract structured booking information.

        Supports single-turn and multi-turn requests.
        Uses exactly one Qwen completion request.
        """

        message = message.strip()

        if not message or len(message) > 4000:
            raise ValueError(
                "Invalid patient message."
            )

        user_content = message

        searching = active_booking(context)
        if searching is not None:
            user_content = json.dumps(
                {
                    "current_message": message,
                    "active_booking": searching,
                    "last_assistant_reply": (context.last_assistant_reply or "")[:200],
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )

        # ====================================================
        # ONE QWEN CALL
        # ====================================================

        def parse(text: str) -> GlobalDiscoveryPlan:
            data, normalized = normalize_plan_shape(json.loads(text))
            data, grounded = ground_plan(data, message, getattr(context, "criteria", None))
            normalized += grounded
            if normalized:
                llm_trace.record("global_planner", status="normalized", reason=";".join(normalized)[:200])
            return keep_stated_place(
                GlobalDiscoveryPlan.model_validate(
                    repair_plan_data(data, context)
                ),
                message,
            )

        try:
            return await self.models.complete(
                PLANNER_PROMPT,
                user_content,
                parse,
            )

        except Exception as exc:
            raise GlobalPlanningError(
                "Global discovery planning failed."
            ) from exc
