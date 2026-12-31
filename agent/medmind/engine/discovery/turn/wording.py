"""
The final reply's words: the template reply, the availability notice, the reply model around a fixed list, the
confirmations said before the reply.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any
from medmind.engine.discovery.replies.doctor import selection_list
from medmind.engine.discovery.replies.generator import generate_reply, with_availability_notice
from medmind.engine.discovery.turn.api import GlobalChatRequest, GlobalChatResponse
from medmind.engine.discovery.turn.ports import TurnRequest

logger = logging.getLogger(__name__)


def build_reply(
    message: str,
    action: str,
    provider_count: int,
    pending_filters: tuple[str, ...],
    language: str | None = None,
) -> str:

    # p30: the conversation's language when the caller knows it, otherwise the script of the message
    arabic = language == "ar" if language in ("ar", "en") else bool(
        re.search(r"[\u0600-\u06FF]", message)
    )

    if action == "clarify":
        return (
            "البحث عن دكتور، مستشفى، "
            "عيادة، ولا معمل تحاليل؟"
            if arabic else
            "Are you looking for a doctor, "
            "hospital, clinic, or laboratory?"
        )

    if provider_count == 0:
        return (
            "ملقيتش مؤسسات منشورة من النوع المطلوب."
            if arabic else
            "No published providers were found."
        )

    if pending_filters:
        return (
            "لقيت مؤسسات ممكن نبدأ منها، "
            "لكن لسه ما تأكدناش إنها بتقدم "
            "الخدمة أو موجودة في المكان المطلوب."
            if arabic else
            "I found possible providers, but "
            "their services and locations "
            "have not been verified against your request."
        )

    return (
        "دي بعض المؤسسات الصحية المنشورة. "
        "لسه محتاجين نتحقق من الخدمات والمواعيد."
        if arabic else
        "Here are some published healthcare providers. "
        "Services and availability still need verification."
    )


def apply_availability_disclosure(
    *,
    reply: str,
    availability_status: str,
    has_slots: bool,
    language: str,
) -> str:

    arabic = language == "ar"

    if availability_status == "failed":
        return (
            "معلش، مش قادر أتأكد من المواعيد "
            "دلوقتي بسبب مشكلة في خدمة البحث. "
            "ممكن نجرب تاني؟"
            if arabic
            else (
                "I couldn't verify appointment "
                "availability right now. "
                "Would you like to try again?"
            )
        )

    if availability_status == "partial":

        if has_slots:
            warning = (
                "بس فيه بعض الجداول اللي "
                "ماقدرناش نتحقق منها حاليًا."
                if arabic
                else (
                    "Some appointment schedules "
                    "could not be checked."
                )
            )

            return f"{reply} {warning}"

        return (
            "ملقيتش مواعيد مؤكدة في النتائج "
            "اللي قدرنا نفحصها، لكن فيه جداول "
            "تانية ماقدرناش نتحقق منها دلوقتي."
            if arabic
            else (
                "No matching slots were found in "
                "the results we could check, "
                "but some schedules remain unverified."
            )
        )

    return reply


def selected_slot_summary(context) -> dict[str, Any] | None:
    """The slot the patient selected in this session, from the stored (trusted) options."""

    selected = getattr(context, "selected_option_id", None)

    if selected is None:
        return None

    option = next(
        (
            item
            for item in context.offered_options
            if item.option_id == selected
        ),
        None,
    )

    if option is None:
        return None

    return {
        "slot_id": str(option.slot_id),
        "time": option.slot_time.strftime("%H:%M"),
        "date": option.slot_date.isoformat(),
        "visit_purpose": context.visit_purpose,
    }


async def verbalize_chat_response(
    *,
    request: TurnRequest,
    service,
    payload: GlobalChatRequest,
    response: GlobalChatResponse,
    history: list[dict[str, str]],
) -> GlobalChatResponse:
    """
    Replace the deterministic reply with one written by the model
    from the verified results of this turn.

    Only the text changes: the action, providers, doctors, slots and
    every filter stay exactly as the deterministic code decided. When
    the model fails, is slow or is not grounded, the deterministic
    reply is returned (reply_source "template").
    """

    models = getattr(
        getattr(service, "planner", None),
        "reply_models",
        None,
    )

    if models is None:
        return response

    # Stage 3C: a choice or a clarification about the list is the server's own fixed text (names and numbers from the stored list)
    if getattr(request.state, "global_reply_fixed", False):
        return response

    criteria = None
    selection = None
    session_language = None

    store = getattr(
        request.app.state,
        "medmind_global_state_store",
        None,
    )

    if store is not None:

        try:
            context, _ = await store.get_global_context(
                session_id=payload.session_id,
            )

        except Exception:
            context = None

        if context is not None:
            criteria = context.criteria.model_dump(
                mode="json",
            )
            selection = selected_slot_summary(context)
            session_language = context.conversation_language

    outcome: dict[str, str] = {}
    reply_started = time.perf_counter()

    notes = dict(getattr(request.state, "global_turn", None) or {})
    if session_language in ("ar", "en"):
        notes["language"] = session_language

    generated = await generate_reply(
        models=models,
        message=payload.message,
        history=history,
        response=response.model_dump(),
        criteria=criteria,
        selection=selection,
        notes=notes,
        outcome=outcome,
    )

    reply_ms = round((time.perf_counter() - reply_started) * 1000, 1)
    timings = (
        {**response.timings, "reply_ms": reply_ms, "reply_rejections": float(outcome.get("rejections", "0") or 0),
         "reply_repairs": float(outcome.get("repairs", "0") or 0)}
        if response.timings else {}
    )

    if generated is None:
        return response.model_copy(
            update={"reply_fallback_reason": outcome.get("reason", ""), "timings": timings}
        )

    # Stage 3B: which providers the reply shows is recorded below, once the server's numbered list (p33) is attached or not.

    # p33: server-controlled numbering. When this search found providers the patient can choose, the server appends its numbered
    # list (verified names, type and sector, and the first opening of a doctor search) to the model's text. If the model numbered
    # anything itself, named a provider that is not in the list, or typed a provider name by hand, the numbers could not be trusted:
    # the deterministic reply (which carries the same numbered list) is used instead.
    list_lines, list_ids = (
        selection_list(
            language=session_language or ("ar" if re.search(r"[\u0600-\u06FF]", generated.text) else "en"),
            response=response.model_dump(mode="json"),
            target_date=(criteria or {}).get("target_date"),
        )
        if response.action == "search" else ([], [])
    )

    if list_ids:
        from medmind.engine.discovery.choice.identity import list_number

        if (
            any(list_number(line) is not None for line in generated.text.split("\n"))
            or any(pid not in list_ids for pid, _ in generated.places)
            or generated.untracked_name
            # p33b: places the model names in its own text must come in the list's order, so "التاني" means one place only
            or [pid for pid, _ in generated.places] != [pid for pid in list_ids if pid in {p for p, _ in generated.places}]
        ):
            logger.warning("global_reply_numbering_fallback")
            return response.model_copy(
                update={"reply_fallback_reason": "rejected: the numbered list could not be attached", "timings": timings}
            )

    # Availability that could not be checked completely is disclosed by the code, whatever the model wrote (after the list, p33).
    final_text = with_availability_notice(
        generated.text + ("\n" + "\n".join(list_lines) if list_ids else ""),
        response.availability_status,
        bool(response.slots),
    )

    # Stage 3B: which providers the reply shows, in order (identities from the server's token table); p33: when the server's
    # numbered list was attached, that list IS what the patient chooses from (number n = list_ids[n - 1]).
    request.state.global_reply_places = (
        ([(pid, number) for number, pid in enumerate(list_ids, start=1)], False)
        if list_ids else
        (list(generated.places), bool(generated.untracked_name))
    )

    memory = getattr(
        request.app.state,
        "medmind_global_memory",
        None,
    )

    if memory is not None:

        try:
            await memory.replace_last_assistant_message(
                session_id=payload.session_id,
                expected=response.reply,
                content=final_text,
            )

        except Exception:
            logger.exception(
                "global_conversation_history_replace_failed"
            )

    return response.model_copy(
        update={
            "reply": final_text,
            "reply_source": "llm",
            "reply_refs": generated.refs,
            "timings": timings,
        }
    )


def same_day_places(dumped: dict) -> int:
    """p103: how many places the server's list shows when EVERY one has the asked day (0 otherwise). Only such a list is worded: its
    lead «… يوم {DATE}» is then true of each place; a list with later days keeps the server's own words (each line says its own day,
    and no worded lead could be checked against them)."""
    from medmind.engine.discovery.replies.doctor import selection_ids

    listed = set(selection_ids(dumped))
    scopes = {(row.get("nearest") or {}).get("scope") for row in dumped.get("provider_summaries") or []
              if isinstance(row, dict) and str(row.get("provider_id")) in listed}
    return len(listed) if listed and scopes == {"requested_date"} else 0


def framing_names(context, language: str) -> dict[str, str]:
    """C-2: the names of this step as tokens (the model never sees a name): the place (with and without its kind), the chosen doctor
    and specialty, the chosen services, the chosen branch (with and without its area) and the day of the times shown."""
    from medmind.engine.discovery.replies.doctor import _entry_named, display_name, say_date
    from medmind.engine.discovery.choice.providers import _entry, branch_label, label

    names: dict[str, str] = {}
    entry = getattr(context, "selected_provider", None)
    if entry is not None:
        names["{PLACE}"] = _entry_named(entry, language)
        names["{PLACE_NAME}"] = display_name(entry.model_dump(mode="json"), language)
    selection = getattr(context, "provider_selection", None)
    if selection is not None:
        doctor = _entry(selection.doctors, selection.doctor_id) if selection.doctor_id else None
        if doctor is not None:
            names["{DOCTOR}"] = label(doctor, language)
            names["{SPECIALTY}"] = (doctor.detail_ar if language == "ar" else doctor.detail_en) or ""
        for n, service_id in enumerate(selection.service_ids, start=1):
            chosen = _entry(selection.services, service_id)
            if chosen is not None:
                names["{SERVICE}" if n == 1 else f"{{SERVICE{n}}}"] = label(chosen, language)
        branch = _entry(selection.branches, selection.branch_id) if selection.branch_id else None
        if branch is not None:
            names["{BRANCH}"] = branch_label(branch, language)
            names["{BRANCH_NAME}"] = label(branch, language)
    slots = getattr(context, "displayed_slots", None)
    if slots is not None and getattr(context, "last_list", None) == "slots":
        names["{DATE}"] = say_date(slots.slot_date, language)
    return {token: name for token, name in names.items() if name}


async def frame_choice_step(*, request: TurnRequest, service, payload, response: GlobalChatResponse, history) -> GlobalChatResponse:
    """C-2: a fixed choice step (doctors, services, branches or the day's times) re-worded around the server's list by the reply model;
    the list, its ids and the stored choice are never touched. Kept as it is when: framing is off, no reply model, the model already
    wrote the reply, the reply is not one list with a question after it, a one-entry list (its plain "yes"), a name that could not be
    turned into a token, or any check failed."""
    from medmind.engine.discovery.replies.framing import frame, framing_enabled, split_fixed, tokenize

    models = getattr(getattr(service, "planner", None), "reply_models", None)
    if models is None or not framing_enabled() or response.reply_source != "template" or split_fixed(response.reply) is None:
        return response
    store = getattr(request.app.state, "medmind_global_state_store", None)
    try:
        context, _ = await store.get_global_context(session_id=payload.session_id) if store is not None else (None, None)
    except Exception:
        context = None
    if context is None:
        return response
    slots_now = getattr(request.state, "global_slots_shown", None) is not None or bool(response.slot_choices)
    if response.action == "search" and not slots_now and context.criteria.provider_id is None and context.criteria.target_date:
        places_listed = same_day_places(response.model_dump(mode="json"))
    else:
        places_listed = 0
    if places_listed > 1:
        # p103: THIS turn's place list (it is remembered after this step, so last_list is still the previous one); the model's own
        # reply was refused, so the server's list stays and only its first line and question are worded
        step = "places"
    elif context.last_list == "slots" and slots_now:
        step = "times"                                          # p103: also «ميعاد تاني» (the same times again)
    elif context.last_list == "choices" and context.displayed_choices is not None and len(context.displayed_choices.entries) > 1:
        step = f"{context.displayed_choices.kind}_list"
    else:
        return response
    language = context.conversation_language if context.conversation_language in ("ar", "en") else (
        "ar" if re.search(r"[\u0600-\u06FF]", response.reply) else "en")
    names = framing_names(context, language)
    left_name = getattr(request.state, "global_provider_left_name", None)
    if left_name:
        names["{LEFT_PLACE}"] = left_name                              # p103: the place left with «مكان تاني»
    if step == "places":
        from medmind.engine.discovery.replies.doctor import say_date

        names["{DATE}"] = say_date(context.criteria.target_date, language)
        if language == "ar" and context.criteria.specialty and not re.search(r"[A-Za-z]", context.criteria.specialty):
            names["{SPECIALTY}"] = context.criteria.specialty              # the searched specialty, as the server knows it
    parts = split_fixed(response.reply)
    lead = tokenize("\n".join(parts.lead), names)
    if re.search(r"«(?!\{[A-Z_]+\d*\}»)[^»]+»|\"(?!\{[A-Z_]+\d*\}\")[^\"]+\"", lead) or (language == "ar" and re.search(r"[A-Za-z]{2,}", re.sub(r"\{[A-Z_]+\d*\}", " ", lead))):
        return response                                                # a name that is not a token: never given to the model
    outcome: dict = {}
    framed = await frame(models, text=response.reply, names=names, language=language, step=step, message=payload.message,
                         history=history, outcome=outcome)
    if not framed:
        # p103: why the server's text stayed, in this module's fixed words (never the model's text)
        reason = "framing " + step + ": " + outcome.get("reason", "skipped")
        earlier = response.reply_fallback_reason
        return response.model_copy(update={"reply_fallback_reason": f"{earlier}; {reason}" if earlier else reason})
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await memory.replace_last_assistant_message(session_id=payload.session_id, expected=response.reply, content=framed)
        except Exception:
            logger.exception("global_conversation_history_replace_failed")
    return response.model_copy(update={"reply": framed, "reply_source": "llm"})


async def confirm_provider_pick(*, request: TurnRequest, payload: GlobalChatRequest, response: GlobalChatResponse, entry) -> GlobalChatResponse:
    """Stage 3C: put the confirmation of the chosen provider (or, entry None, of leaving it) before the reply; the remembered
    conversation keeps the same text."""
    from medmind.engine.discovery.replies.doctor import display_name, selection_confirmation, selection_left

    language = getattr(request.state, "global_pick_language", None) or ("ar" if re.search(r"[\u0600-\u06FF]", response.reply) else "en")
    from medmind.engine.discovery.replies.natural_text import tidy

    left_name = getattr(request.state, "global_provider_left_name", None)        # p103: «مكان تاني»: the place left, by name
    if entry is not None and display_name(entry.model_dump(mode="json"), language) in response.reply:
        return response.model_copy(update={"selected_provider": entry.model_dump(mode="json")})           # the reply names the place itself
    text = tidy((selection_confirmation(entry, language) if entry is not None else selection_left(language, other_than=left_name))
                + "\n" + response.reply, language)                               # C-1: one acknowledgement, one «حضرتك»

    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await memory.replace_last_assistant_message(session_id=payload.session_id, expected=response.reply, content=text)
        except Exception:
            logger.exception("global_conversation_history_replace_failed")

    return response.model_copy(update={"reply": text, "selected_provider": entry.model_dump(mode="json") if entry is not None else None})


async def prefix_reply(*, request: TurnRequest, payload: GlobalChatRequest, response: GlobalChatResponse, text: str) -> GlobalChatResponse:
    """Stage 3E: put the server's confirmation before the reply; the remembered conversation keeps the same text."""
    from medmind.engine.discovery.replies.natural_text import tidy

    combined = tidy(text + "\n" + response.reply, "ar" if re.search(r"[\u0600-\u06FF]", text) else "en")   # C-1
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await memory.replace_last_assistant_message(session_id=payload.session_id, expected=response.reply, content=combined)
        except Exception:
            logger.exception("global_conversation_history_replace_failed")
    selection = getattr(request.state, "global_choice_selection", None)
    return response.model_copy(update={"reply": combined, **({"selection": selection} if selection is not None else {})})
