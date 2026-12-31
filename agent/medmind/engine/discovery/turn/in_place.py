"""A doctor's booking inside the chosen place, once the day and the visit mode are known: the next question, or the times.

Every step reads the search of THIS turn (search/bookable.py): a doctor, a service or a branch is offered only when it has a verified free
time on that day, and a pick made a minute ago is checked again because the day is read again. Nothing here books or holds a time.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

from medmind.engine.discovery.choice.providers import (ChoiceCatalogError, _entry, branch_label, decide, doctor_basis, doctor_catalog, label,
                                                       with_picks)
from medmind.engine.discovery.choice.slots import (build_displayed_slots, entry_at, hour_wanted, not_at_that_hour, slot_list_text,
                                                     slots_for_selection)
from medmind.engine.discovery.replies.reception import another, no_times, short_name
from medmind.engine.discovery.search.doctors import first_visit_service
from medmind.engine.discovery.search.slot_options import build_provisional_booking_options
from medmind.engine.discovery.session.context import DisplayedDay, DisplayedDays
from medmind.engine.discovery.turn.common import chosen_provider_name
from medmind.engine.discovery.turn.outcomes import TurnRefused

logger = logging.getLogger(__name__)

MAX_DAYS = 3


@dataclass
class Answer:
    reply: str
    pending: list[str] = field(default_factory=list)
    choices: bool = False                    # the reply shows the numbered doctors, services or branches
    slots: Any = None                        # the numbered times it shows (DisplayedSlots)
    picked: Any = None                       # the hour the patient had chosen already, free here too (DisplayedSlot)
    elsewhere: bool = False                  # it ends by offering another place


def _catalog(doctors: list[dict], context: Any):
    try:
        return doctor_catalog(doctors, provider_id=context.criteria.provider_id, basis=doctor_basis(context.criteria, context.chosen_service))
    except ChoiceCatalogError as exc:                                 # a record of another provider, or without its ids or names: nothing is shown
        logger.error("global_choice_catalog_refused reason=%s", type(exc).__name__)
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc


def answer(*, result: Any, context: Any, picks: Any, language: str, ask: str | None = None, only_here: bool = False) -> Answer:
    """``picks``: what the patient chose before (choice.providers.patients_picks). ``ask``: "doctor", "service" or "branch" when the patient
    wants another one. ``context`` is changed in place and saved by the caller. ``only_here``: one provider's own line."""
    place = chosen_provider_name(context, language) or ""
    context.displayed_choices = context.displayed_slots = context.displayed_days = context.displayed_services = None
    if not result.doctors:
        return _other_days(result, context, picks, language, place, only_here)
    catalog, more = _catalog(result.doctors, context)
    step = decide(with_picks(catalog, picks), criteria=context.criteria, chosen_service=context.chosen_service, place=place, language=language,
                  incomplete=more or "doctor_results_incomplete" in result.pending_filters, ask=ask,
                  first_visits={str(d["doctor_id"]): first_visit_service(d["services"]) for d in result.doctors})
    context.provider_selection = step.selection
    if step.shown is not None:
        context.displayed_choices, context.last_list = step.shown, "choices"
        logger.info("global_choice_step booking=doctor next=%s offered=%d", step.shown.kind, len(step.shown.entries))
        return Answer(step.reply, [f"{step.shown.kind}_choice", "booking_not_available"], choices=True)
    if not step.done:
        return Answer(step.reply, ["booking_not_available"])
    if ask is not None:                                               # another one was wanted, and that day there is only this one
        entry = {"doctor": _entry(step.selection.doctors, step.selection.doctor_id), "service": _entry(step.selection.services, step.selection.service_ids[0]),
                 "branch": _entry(step.selection.branches, step.selection.branch_id)}[ask]
        named = branch_label(entry, language) if ask == "branch" else label(entry, language)
        without = {"branch_id": None, "branch_source": None}          # another one is wanted: this one is not carried to the next day
        if ask in ("doctor", "service"):
            without.update(service_ids=(), service_source=None)
        if ask == "doctor":
            without.update(doctor_id=None, doctor_source=None)
        context.provider_selection = type(step.selection).model_validate({**step.selection.model_dump(), **without})
        context.last_list = None
        return Answer(another(ask, named=named, day=context.criteria.target_date, language=language), ["another_day"])
    return _times(result, context, step.selection, language)


def _times(result: Any, context: Any, selection: Any, language: str) -> Answer:
    chosen = (selection.doctor_id, selection.branch_id, selection.service_ids[0])
    slots = [s for s in result.slots if (str(s["doctor_id"]), str(s["branch_id"]), str(s["service_id"])) == tuple(str(c) for c in chosen)]
    try:
        context.replace_options(build_provisional_booking_options(criteria=context.criteria, doctors=list(result.doctors), slots=slots),
                                for_revision=context.revision)
    except (ValueError, KeyError, TypeError) as exc:
        logger.exception("global_ai_booking_options_validation_failed")
        raise TurnRefused(status_code=503, detail="Booking options could not be validated.") from exc
    options = slots_for_selection(context, selection)
    if not options:                                                   # the service chosen is not the one whose times were read: never guessed
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.")
    listed, more = build_displayed_slots(options, context=context, selection=selection)
    context.displayed_slots, context.last_list = listed, "slots"
    logger.info("global_slots_listed count=%d more=%s", len(listed.entries), more)
    several = len({s for o in selection.offerings if o.doctor_id == selection.doctor_id for s in [o.service_id]}) > 1
    service = label(_entry(selection.services, selection.service_ids[0]), language) if several or selection.service_source == "patient" else None
    reply = slot_list_text(listed, doctor=label(_entry(selection.doctors, selection.doctor_id), language), service=service,
                           branch=label(_entry(selection.branches, selection.branch_id), language), language=language, more=more)
    wanted = hour_wanted(context)
    picked = entry_at(context, selection, wanted)
    if picked is None and wanted is not None and context.kept_time == wanted:           # chosen before, and not free with this doctor or branch
        doctor = short_name(label(_entry(selection.doctors, selection.doctor_id), language))
        reply = not_at_that_hour(wanted, who=doctor, language=language) + "\n" + reply
        context.kept_time = context.kept_day = None
    return Answer(reply, ["slot_choice", "booking_not_available"], slots=context.displayed_slots, picked=picked)


def _other_days(result: Any, context: Any, picks: Any, language: str, place: str, only_here: bool) -> Answer:
    """Nobody (or not the doctor chosen or named) has a time that day: the nearest days that do, numbered; one of them changes the day."""
    criteria, days = context.criteria, result.alternative_days[:MAX_DAYS]
    if picks is not None and result.later_doctors:
        context.provider_selection = with_picks(_catalog(result.later_doctors, context)[0], picks)      # the doctor stays chosen for the new day
    elif picks is None:
        context.provider_selection = None
    context.last_list = None
    same_day = bool(days) and days[0]["date"] == criteria.target_date.isoformat()
    if days:
        context.displayed_days = DisplayedDays(for_revision=context.revision, provider_id=criteria.provider_id, same_day=same_day, entries=tuple(
            DisplayedDay(position=n, day=date.fromisoformat(d["date"]), first_time=time.fromisoformat(d["time"])) for n, d in enumerate(days, start=1)))
        context.last_list = "days"
    searched, all_read = searched_days(result)
    reply = no_times(day=criteria.target_date, language=language, days=days, doctor=asked_doctor(result, criteria, picks, language), place=place,
                     days_searched=0 if only_here else searched, all_read=all_read, in_these_hours=criteria.time_constraint is not None,
                     only_this_day=criteria.date_only, what=asked_for(criteria, language))
    logger.info("global_no_times_that_day other_days=%d searched=%d", len(days), searched)
    if days:
        return Answer(reply, ["day_choice"])
    elsewhere = all_read and searched > 0 and not only_here and not criteria.date_only
    return Answer(reply, ["another_place"] if elsewhere else ["another_day"] if all_read else ["search_again"], elsewhere=elsewhere)


def searched_days(result: Any) -> tuple[int, bool]:
    """(how many later days were read without finding anything, whether every schedule was read)."""
    nearest = [row["nearest"] for row in result.provider_summaries]
    all_read = result.availability_status == "complete" and all(n["scope"] != "not_verified" for n in nearest)
    return max((int(n.get("days_searched") or 0) for n in nearest), default=0), all_read


def asked_doctor(result: Any, criteria: Any, picks: Any, language: str) -> str | None:
    """The doctor the patient chose (with the chosen service and branch) or named, by the catalog's name; None when a specialty was asked for."""
    if picks is not None:                             # with the service or branch chosen: another one of the same doctor may be free that day
        named, arabic = label(_entry(picks.doctors, picks.doctor_id), language), language == "ar"
        if picks.service_source == "patient" and picks.service_ids and len(picks.services) > 1:
            service = label(_entry(picks.services, picks.service_ids[0]), language)
            named += f" لـ «{service}»" if arabic else f" for \"{service}\""
        if picks.branch_source == "patient" and picks.branch_id is not None:
            branch = label(_entry(picks.branches, picks.branch_id), language)
            named += f" في {branch}" if arabic else f" at {branch}"
        return named
    if criteria.doctor_name and result.only_match:
        return result.only_match.get("doctor_name_ar" if language == "ar" else "doctor_name_en") or result.only_match.get("doctor_name_en")
    return None


def nobody_that_day(result: Any, criteria: Any, language: str) -> str:
    """The same over every place, before one is chosen: a doctor or a specialty that is found, with no verified time on the day asked for."""
    from medmind.engine.discovery.replies.doctor import display_name, provider_first_reply

    found = [row for row in result.provider_summaries if row["nearest"]["scope"] in ("requested_date", "later_date")]     # the day itself: other hours
    searched, all_read = searched_days(result)
    if len(found) > 1:
        return provider_first_reply(language=language, summaries=found, target_date=criteria.target_date, availability_incomplete=not all_read,
                                    other_hours=found[0]["nearest"]["scope"] == "requested_date")
    return no_times(day=criteria.target_date, language=language, doctor=asked_doctor(result, criteria, None, language),
                    days=[{"date": str(row["nearest"]["date"]), "time": row["nearest"]["time"]} for row in found],
                    at=display_name(found[0], language) if found else None, days_searched=searched, all_read=all_read,
                    in_these_hours=criteria.time_constraint is not None, only_this_day=criteria.date_only, what=asked_for(criteria, language))


def asked_for(criteria: Any, language: str) -> str | None:
    """The specialty or service the patient asked for, as said, when it is written in the conversation's language."""
    said = criteria.service_query or criteria.specialty
    if not said or criteria.doctor_name or (language == "ar") != bool(re.search("[\u0621-\u064A]", said)):
        return None
    return f"«{said}»" if language == "ar" and criteria.service_query else said


def as_the_nearest(reply: str, language: str) -> str:
    """"أقرب مواعيد ... يوم ...": the patient asked for the nearest, not for that day."""
    if language == "ar":
        return "أقرب " + reply if reply.startswith(("مواعيد ", "المتاح يوم")) else reply
    return reply if reply.startswith(("Unfortunately", "Sorry")) else "The nearest: " + reply


def nearest_day(result: Any) -> date | None:
    """The first later day with a free time, when the search for "the nearest" found none today."""
    if result.doctors or result.providers:
        return None
    if result.alternative_days:
        return date.fromisoformat(result.alternative_days[0]["date"])
    return date.fromisoformat(result.later_providers[0]["first_opening"]["date"]) if result.later_providers else None


def the_only_place(result: Any, context: Any) -> Any:
    """The one place that can be booked on the day searched, as the session's record of a place; None with several, with none, when a schedule could
    not be read, or when a place is chosen already."""
    from medmind.engine.discovery.session.context import DisplayedProvider

    if context.criteria.provider_id is not None or result.availability_status not in ("complete", "not_checked"):
        return None
    if "doctor_results_incomplete" in result.pending_filters or "service_results_incomplete" in result.pending_filters:
        return None
    if context.criteria.booking_type == "lab":
        rows = result.providers
        if len(rows) != 1 or not (context.criteria.lab_tests or context.criteria.service_query):
            return None
        row = {"provider_id": rows[0]["id"], "provider_name": rows[0]["name"], "provider_name_ar": rows[0].get("name_ar"), "org_type": rows[0].get("org_type"),
               "sector_type": rows[0].get("sector_type")}
    else:
        if not result.doctors or result.availability_status != "complete" or len({str(d["provider_id"]) for d in result.doctors}) != 1:
            return None
        found = [s for s in result.provider_summaries if str(s["provider_id"]) == str(result.doctors[0]["provider_id"])]
        if len(found) != 1:
            return None
        row = found[0]
    return DisplayedProvider(position=1, provider_id=row["provider_id"], provider_name=row["provider_name"], provider_name_ar=row.get("provider_name_ar") or None,
                             org_type=row.get("org_type") or None, sector_type=row.get("sector_type") if row.get("sector_type") in ("public", "private") else None)


_CONDITIONS = ("specialty", "doctor_name", "service_query", "lab_tests", "date_text", "time_text", "consultation_mode", "location", "sector_type", "clear_filters")


def leaves_the_only_place(plan: Any, context: Any) -> bool:
    """The place was chosen because nothing else could be booked, and this message changes what is looked for: every place counts again. A doctor the
    patient picked there keeps it."""
    from medmind.engine.discovery.choice.providers import patients_picks

    return bool(context.only_place and any(getattr(plan, name, None) for name in _CONDITIONS) and patients_picks(context.provider_selection) is None)


def with_another_service(context: Any, message: str) -> Any:
    """A copy of the context with another service of the same doctor chosen, when the message (while the times are shown) only names it; else None."""
    from medmind.engine.discovery.choice.providers import apply_pick, doctor_services
    from medmind.engine.discovery.replies.services import name_matches, term_words
    from medmind.engine.discovery.session.answers import frame_free, words_of

    selection = context.provider_selection
    if selection is None or selection.booking_type != "doctor" or not selection.complete:
        return None
    wanted = term_words(" ".join(w for w in frame_free(words_of(message)) if w not in ("لا", "مش", "no", "not", "خليها", "بدل")))
    if not wanted:
        return None
    fits = [s for s in doctor_services(selection, selection.doctor_id) if name_matches({"service_name_ar": s.name_ar, "service_name_en": s.name_en}, wanted)]
    if len(fits) != 1 or fits[0].item_id == selection.service_ids[0]:
        return None
    changed = context.model_copy(deep=True)
    changed.provider_selection = apply_pick(selection, fits[0])
    changed.displayed_slots = changed.selected_option_id = changed.last_list = None
    logger.info("global_service_changed kind=named")
    return changed


def as_it_was_shown(pick: Any, context: Any) -> dict[str, Any]:
    """The place was shown with a time of another day, or with other hours of the day asked for: choosing it accepts them (as plan values)."""
    entry, criteria, shown = pick.entry, context.criteria, context.displayed_providers
    if pick.kind != "selected" or entry is None or shown is None or shown.target_date != criteria.target_date or entry.available_date is None:
        return {}
    if entry.availability == "later_date" and entry.available_date != criteria.target_date:
        return {"date_text": entry.available_date.isoformat()}
    constraint = criteria.time_constraint
    if constraint is not None and entry.available_time is not None and not any(window.matches(entry.available_time) for window in constraint.alternatives):
        return {"clear_filters": ["time_constraint"]}
    return {}


def labs_that_day(result: Any, *, day: date, tests: str | None, language: str, in_these_hours: bool = False, only_this_day: bool = False) -> str:
    """The laboratories with a free time on the day asked for, numbered with it; with none, the ones of the nearest later day."""
    from medmind.engine.discovery.replies.doctor import CATALOG_LISTED as MAX_LISTED, _named, more_places_ar, say_date, say_time

    arabic, all_read = language == "ar", result.availability_status == "complete"
    rows = result.providers or result.later_providers
    if not rows:
        return no_times(day=day, language=language, days=[], days_searched=result.days_searched, all_read=all_read, in_these_hours=in_these_hours,
                        only_this_day=only_this_day)
    if not result.providers and len(rows) == 1:
        return no_times(day=day, language=language, days=[rows[0]["first_opening"]], at=_named(rows[0], language).split(" (")[0], in_these_hours=in_these_hours)
    lines = [f"{n}. {_named(row, language)} — " + (f"أول ميعاد الساعة {say_time(row['first_opening']['time'], language)}" if arabic
                                                   else f"first appointment at {say_time(row['first_opening']['time'], language)}")
             for n, row in enumerate(rows[:MAX_LISTED], start=1)]
    named = (f" لـ «{tests}»" if arabic else f" for \"{tests}\"") if tests else ""
    if result.providers:
        head = f"المتاح يوم {say_date(day, language)}{named}:" if arabic else f"Available on {say_date(day, language)}{named}:"
    else:
        nearest = say_date(rows[0]["first_opening"]["date"], language)
        head = (f"للأسف مفيش مواعيد متاحة{named} يوم {say_date(day, language)}. أقرب المواعيد يوم {nearest}:" if arabic
                else f"Unfortunately there are no appointments{named} on {say_date(day, language)}. The nearest ones are on {nearest}:")
    extra = len(rows) - MAX_LISTED
    if extra > 0:
        lines.append(more_places_ar(extra, "same_day" if result.providers else "unlisted") if arabic else f"{extra} more not listed here.")
    if not all_read:
        lines.append("وفيه معامل مقدرتش أراجع مواعيدها دلوقتي." if arabic else "Some laboratories could not be checked just now.")
    if len(rows) == 1:
        lines.append("نكمل هناك؟" if arabic else "Shall we continue there?")
    else:
        lines.append("أنهي معمل يناسب حضرتك؟" if arabic else "Which laboratory suits you?")
    return "\n".join([head, *lines])
