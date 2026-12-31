"""
Small helpers the turn's steps share: the history, the names and labels of a choice, offers, and closing lines.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from typing import Any
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.replies.reception import no_times
from medmind.engine.discovery.turn.ports import TurnRequest

logger = logging.getLogger(__name__)


async def recent_history(
    memory,
    session_id: str,
) -> list[dict[str, str]]:
    """The turns before this one, as the reply writer needs them (never raises)."""

    if memory is None:
        return []

    try:
        recent = await memory.get_recent(session_id)

    except Exception:
        return []

    return [
        {"role": item.role, "content": item.content}
        for item in recent
    ]


def reset_provider_choice(context) -> None:
    """Stage 3E: another provider (or none) is chosen: the doctors, services and branches chosen inside the old one are dropped."""
    context.provider_selection = None
    context.displayed_choices = None
    context.chosen_service = None
    if getattr(context, "displayed_slots", None) is not None:      # Stage 3F
        context.displayed_slots, context.selected_option_id = None, None
    if getattr(context, "last_list", None) in ("choices", "services", "slots"):
        context.last_list = None


def chosen_provider_name(context, language: str) -> str | None:
    """Stage 3C: the official name of the provider the search is scoped to (for the no-doctor answer), None without a choice."""
    from medmind.engine.discovery.replies.doctor import display_name

    entry = getattr(context, "selected_provider", None)
    if entry is None or context.criteria.provider_id is None:
        return None
    return display_name(entry.model_dump(mode="json"), language) or None


def choice_language_text(message: str, request: TurnRequest, stored_context) -> str:
    """Stage 3C: the words of a provider choice that decide the language (place names of the list and Franco choice words left out).
    P1-D: text preparation only; conversation_language decides."""
    from medmind.engine.discovery.choice.identity import language_text

    snapshot = getattr(stored_context, "displayed_providers", None)
    text = language_text(message, list(snapshot.entries) if snapshot is not None else [])
    request.state.global_language_text = text
    return text


# ============================================================================================ Stage 3D final: the offer of a reply
def last_assistant_reply(request: TurnRequest) -> str | None:
    """The reply the patient read last (this session's history, read before the turn)."""
    for item in reversed(getattr(request.state, "global_history", None) or []):
        if item.get("role") == "assistant":
            return str(item.get("content") or "")
    return None


def remember_offer(context, made: dict | None):
    """Store the offer a reply makes on the context that is saved with it (the chosen provider, this revision); None: no offer."""
    from medmind.entity_ids import entity_id
    from medmind.engine.discovery.session.context import PendingOffer

    if not made or context.selected_provider is None or context.criteria.provider_id is None:
        context.pending_offer = None
        return None
    context.pending_offer = PendingOffer(
        kind=made["kind"], provider_id=context.criteria.provider_id, for_revision=context.revision, question=made["question"][:300],
        term=(str(made["term"])[:100] if made.get("term") else None),
        alternatives=tuple(entity_id(pid) for pid in (made.get("alternatives") or ())[:5]),
    )
    return context.pending_offer


def offer_payload(offer) -> dict[str, Any] | None:
    if offer is None:
        return None
    return {"kind": offer.kind, "term": offer.term, "alternatives": [str(pid) for pid in offer.alternatives]}


# ============================================================================================ Stage 3E: doctor, service and branch
async def lab_times_closing(*, request, service, context, selection, reply: str, language: str) -> str:
    """
    Stage 3F-lab: a finished laboratory choice (its tests and branch). With the day known, that branch's real free times that day
    (search_global_lab_slots, verified: that lab, branch and day only) become this session's options and a numbered list in the
    server's words; none that day says so; without a day the day is asked. Nothing is invented, reserved or written. ``context`` is
    changed in place (saved by the caller); the list shown is put on request.state for the response.
    """
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.choice.slots import (
        build_displayed_slots, entry_at, hour_wanted, lab_slot_list_text, lab_slot_options, not_at_that_hour,
    )
    from medmind.engine.discovery.handoff.links import lab_bookable_tests
    from medmind.engine.discovery.replies.natural_text import place_and_branch
    from medmind.engine.discovery.replies.reception import booking_off, lab_slot_question
    from medmind.engine.discovery.turn.ports import handoff_bridge

    if selection is None or selection.booking_type != "lab" or not selection.complete:
        return reply
    head = reply
    day = context.criteria.target_date
    if day is None:
        return "\n".join(filter(None, (head, "أنهي يوم يناسب حضرتك؟" if language == "ar" else "Which day suits you?")))
    branch = choice_label(selection, "branch", language)
    try:
        rows = await service.lab_slots(provider_id=selection.provider_id, branch_id=selection.branch_id, slot_date=day)
        options = lab_slot_options(context, selection, rows)
        if options:
            context.replace_options(options, for_revision=context.revision)
    except Exception as exc:  # noqa: BLE001 - no time is ever claimed when they could not be read
        logger.warning("global_lab_slots_unavailable reason=%s", type(exc).__name__)
        if request is not None:
            request.state.global_waiting_for = "search_again"
        unknown = ("معلش، مقدرتش أراجع مواعيد المعمل دلوقتي. نجرب تاني بعد شوية؟" if language == "ar"
                   else "Sorry, I could not check the laboratory's times right now. Shall we try again in a moment?")
        return "\n".join(filter(None, (head, unknown)))
    if not options:
        logger.info("global_lab_slots_listed count=0")
        return await lab_other_days(request=request, service=service, context=context, provider_id=str(selection.provider_id), branch_ids=[str(selection.branch_id)],
                                    place=branch, language=language)
    listed, more = build_displayed_slots(options, context=context, selection=selection)
    context.displayed_slots = listed
    context.last_list = "slots"
    tests = lab_tests_text(selection, language)
    place = display_name(context.selected_provider.model_dump(mode="json"), language) if context.selected_provider else ""
    wanted = hour_wanted(context)
    picked = entry_at(context, selection, wanted)
    listed = context.displayed_slots
    if picked is not None and request is not None and lab_bookable_tests(selection):          # the hour chosen before is free here too: only the yes is asked
        context.selected_option_id, context.kept_time, context.kept_day = picked.option_id, picked.slot_time, picked.slot_date
        logger.info("global_time_kept")
        at = place_and_branch(place, branch, language, area=False)
        if not handoff_bridge().handoff_booking_enabled():
            return booking_off(time_=picked.slot_time, day=picked.slot_date, place=at, language=language, lab=True)
        request.state.global_booking_asked = True
        return lab_slot_question(time_=picked.slot_time, place=at, language=language)
    if wanted is not None and context.kept_time == wanted:
        head = "\n".join(filter(None, (head, not_at_that_hour(wanted, who=branch, language=language))))
        context.kept_time = context.kept_day = None
    if request is not None:
        request.state.global_slots_shown = listed
    logger.info("global_lab_slots_listed count=%d more=%s", len(listed.entries), more)
    # p111: the recap line just above already names the tests and the branch: the heading then says only the day
    last = head.strip().split("\n")[-1] if head.strip() else ""
    named_above = bool(last) and place_and_branch(place, branch, language) in last
    return (head + "\n" if head else "") + lab_slot_list_text(listed, place=place, branch=branch, tests=tests, language=language, more=more,
                                            named_above=named_above)


async def lab_other_days(*, request, service, context, provider_id: str, branch_ids: list[str], place: str, language: str) -> str:
    """The laboratory (or its chosen branch) has no free time on the day asked for: the nearest days that do, numbered as for a doctor."""
    from datetime import date

    from medmind.engine.discovery.session.context import DisplayedDay, DisplayedDays

    criteria = context.criteria
    days, searched, all_read = [], 0, True
    if not criteria.date_only:
        found, searched, all_read = await service.lab_next_days([(provider_id, b) for b in branch_ids], criteria=criteria)
        days = [{"date": d.day.isoformat(), "time": min(d.first.values()).strftime("%H:%M")} for d in found]
    context.displayed_slots, context.displayed_days, context.last_list = None, None, None
    if days:
        context.displayed_days = DisplayedDays(for_revision=context.revision, provider_id=context.criteria.provider_id, entries=tuple(
            DisplayedDay(position=n, day=date.fromisoformat(d["date"]), first_time=d["time"]) for n, d in enumerate(days, start=1)))
        context.last_list = "days"
    if request is not None:
        request.state.global_waiting_for = "day_choice" if days else "another_day" if all_read else "search_again"
    return no_times(day=criteria.target_date, language=language, days=days, place=place, days_searched=searched, all_read=all_read,
                    in_these_hours=criteria.time_constraint is not None, only_this_day=criteria.date_only)


async def lab_choice_step(*, service, context, services, language: str, request=None) -> str | None:
    """
    Stage 3E: once the test of the chosen laboratory is known, the branch: the lab's active branches (list_global_provider_branches);
    one is confirmed, several are a numbered list. The selection and the list are set on ``context`` (saved by the caller). When the
    branches cannot be read the 3D answer stands alone (None); no appointment time is claimed for a laboratory.
    """
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.choice.providers import ChoiceCatalogError, advance, lab_catalog

    entry = context.selected_provider
    if service is None or entry is None or entry.org_type != "diagnostic_lab" or not services or not hasattr(service, "provider_branches"):
        return None
    try:
        rows = await service.provider_branches(provider_id=str(entry.provider_id))
        if context.criteria.target_date is not None and rows:                 # only branches with a free time that day (search.labs)
            place = display_name(entry.model_dump(mode="json"), language)
            pairs = [(str(entry.provider_id), str(row["branch_id"])) for row in rows]
            read = await service.lab_day(pairs, criteria=context.criteria, day=context.criteria.target_date)
            if not read.first:
                context.provider_selection = lab_catalog(provider_id=entry.provider_id, services=list(services), branches=rows)
                context.displayed_choices = None
                if read.unread:
                    if request is not None:
                        request.state.global_waiting_for = "search_again"
                    return no_times(day=context.criteria.target_date, language=language, days=[], all_read=False)
                return await lab_other_days(request=request, service=service, context=context, provider_id=str(entry.provider_id), branch_ids=[b for _, b in pairs], place=place,
                                            language=language)
            rows = [row for row in rows if (str(entry.provider_id), str(row["branch_id"])) in read.first]
        selection = lab_catalog(provider_id=entry.provider_id, services=list(services), branches=rows)
        step = advance(selection, language=language, place=display_name(entry.model_dump(mode="json"), language))
    except (ChoiceCatalogError, ValueError) as exc:
        logger.warning("global_choice_lab_skipped reason=%s", type(exc).__name__)
        return None
    except Exception as exc:  # noqa: BLE001 - the branch list is an extra step; the test answer is already true without it
        logger.warning("global_choice_lab_skipped reason=%s", type(exc).__name__)
        return None
    context.provider_selection = step.selection
    context.displayed_choices = step.shown
    if step.shown is not None:
        context.last_list = "choices"
        context.displayed_services = None
    logger.info("global_choice_step booking=lab next=%s branches=%d", step.shown.kind if step.shown else "done",
                len(step.selection.branches))
    if step.done:                                                      # Stage 3F-lab: the only branch: its times (or the day)
        return await lab_times_closing(request=request, service=service, context=context, selection=step.selection, reply=step.reply,
                                       language=language)
    return step.reply


def choice_language(message: str, pick, context) -> str:
    """The language of a 3E choice: a doctor's or branch's own name (often English in an Arabic conversation) keeps the conversation's.
    P1-D: conversation_language decides (with the picked entry's names)."""
    conversation = getattr(context, "conversation_language", None)
    entry = getattr(pick, "entry", None)
    names = (entry.name_ar, entry.name_en, entry.detail_ar or "") if entry is not None else ()
    return conversation_language(message, conversation, names=names)


def lab_tests_text(selection, language: str) -> str:
    """The chosen tests by their catalog names: «A»، «B» in Arabic, "A", "B" in English (L-3: English had the Arabic quotes)."""
    names = [choice_label(selection.model_copy(update={"service_ids": (s,)}), "service", language) for s in selection.service_ids]
    return "، ".join(f"«{n}»" for n in names) if language == "ar" else ", ".join(f"\"{n}\"" for n in names)


def choice_label(selection, kind: str, language: str) -> str:
    """Stage 3F: the chosen doctor, branch or (first) service of a finished 3E choice, by its catalog name."""
    from medmind.engine.discovery.choice.providers import _entry, branch_label, label

    if kind == "doctor":
        return label(_entry(selection.doctors, selection.doctor_id), language)
    if kind == "branch":
        return branch_label(_entry(selection.branches, selection.branch_id), language)
    return label(_entry(selection.services, selection.service_ids[0]), language)
