"""
Stage 3F: the appointment times of the finished doctor-service-branch choice, numbered, and the patient's pick among them.

READ ONLY. The times come only from the session's verified booking options (built from the MCP slot search of THIS turn's
provider-scoped search, see medmind.engine.discovery.search.slot_options); a pick is read only against the list the patient was shown, and storing
it reserves nothing: no appointment is created or held, and the time is checked again before any booking (Stage 3H).
The texts are the server's own (model on or off).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any, Literal

from medmind.engine.discovery.session.context import DisplayedSlot, DisplayedSlots
from medmind.engine.discovery.replies.natural_text import place_and_branch
from medmind.engine.discovery.replies.doctor import say_date, say_time
from medmind.engine.discovery.choice.identity import FILLERS, normalize, number_reference

MAX_SHOWN = 10
# Stage 3G: the question after a picked time; a plain yes to it hands the choice to the provider's booking (see global_handoff)
HANDOFF_QUESTION = {"ar": "نكمل الحجز؟", "en": "Shall we continue with the booking?"}

# the words around a time choice ("الساعة 10", "ميعاد 10:30", "اختار 11 الصبح", "I'll take 10:30")
_TIME_FILLERS = frozenset({"الساعه", "ساعه", "ميعاد", "الميعاد", "موعد", "الموعد", "معاد", "المعاد", "at", "the", "take", "i'll", "ill",
                           "slot", "time", "pick", "choose", "اختار", "هاخد", "خليه", "خليها"})
_SLOT_WORDS = frozenset({"ميعاد", "الميعاد", "موعد", "الموعد", "معاد", "المعاد", "slot", "time", "one"})
_CHANGE = {("ميعاد", "تاني"), ("موعد", "تاني"), ("وقت", "تاني"), ("ساعه", "تانيه"), ("معاد", "تاني"), ("another", "time"),
           ("different", "time"), ("other", "time"), ("another", "slot"), ("other", "times")}
_CHANGE_FILLERS = FILLERS | {"عايزين", "عاوزين", "ممكن", "طب", "طيب", "لا", "لأ", "a", "an", "can", "we", "pick", "see", "show", "me",
                             "please", "no", "i", "want"}


@dataclass(frozen=True)
class SlotPick:
    # P1-C: "several" (more than one shown time fits the answer: asked, never guessed; ``excluded``: the numbers the patient
    # negated) and "help" (unsure / "you choose": the same times again, with help)
    kind: Literal["selected", "out_of_range", "not_listed", "ambiguous", "again", "several", "help", "none_in_part", "more"]
    entry: DisplayedSlot | None = None
    position: int | None = None
    size: int = 0
    candidates: tuple[DisplayedSlot, ...] = ()
    excluded: tuple[int, ...] = ()


def slots_for_selection(context: Any, selection: Any) -> list[Any]:
    """The session's verified booking options of the finished choice (that doctor, branch and service) on the searched day, by time."""
    if selection is None or selection.booking_type != "doctor" or selection.doctor_id is None or selection.branch_id is None:
        return []
    services = set(selection.service_ids)
    day = context.criteria.target_date
    options = [
        o for o in context.offered_options
        if o.provider_id == selection.provider_id and o.doctor_id == selection.doctor_id and o.branch_id == selection.branch_id
        and services & set(o.service_ids) and o.slot_date == day and o.booking_type == "doctor"
    ]
    unique: dict[Any, Any] = {}
    for option in sorted(options, key=lambda o: (o.slot_time, str(o.slot_id))):
        unique.setdefault(option.slot_id, option)
    return list(unique.values())


def lab_slot_options(context: Any, selection: Any, rows: list[dict]) -> list[Any]:
    """
    Stage 3F-lab: the verified lab times (GlobalDiscoveryService.lab_slots: that laboratory, branch and day only) as this session's
    booking options for the finished lab choice (its tests, its branch; no doctor). The search's earliest time and time window are
    applied here; an unclear AM / PM gives no option (the patient is asked as for doctors).
    """
    from datetime import date as _date, time as _time
    from uuid import uuid4
    from medmind.entity_ids import entity_id

    from medmind.engine.discovery.session.context import BookingOption

    criteria = context.criteria
    constraint = criteria.time_constraint
    if constraint is not None and constraint.ambiguous:
        return []
    options = []
    for row in rows:
        start = _time.fromisoformat(row["start_time"])
        if criteria.not_before is not None and start < criteria.not_before:
            continue
        if constraint is not None and not any(window.matches(start) for window in constraint.alternatives):
            continue
        if (entity_id(row["provider_id"]), entity_id(row["branch_id"])) != (selection.provider_id, selection.branch_id):
            raise ValueError("A laboratory time of another provider or branch.")
        options.append(BookingOption(
            option_id=uuid4(), booking_type="lab", provider_id=selection.provider_id, branch_id=selection.branch_id, doctor_id=None,
            service_ids=tuple(selection.service_ids), slot_id=entity_id(row["slot_id"]), slot_date=_date.fromisoformat(row["slot_date"]),
            slot_time=start, slot_end_time=_time.fromisoformat(row["end_time"]), consultation_mode="in_person",
        ))
    return sorted(options, key=lambda o: (o.slot_time, str(o.slot_id)))


def lab_slot_list_text(snapshot: DisplayedSlots, *, place: str, branch: str, tests: str, language: str, more: bool,
                       named_above: bool = False) -> str:
    """'مواعيد <lab> — <branch> يوم <date> لـ «<test>»:\n1. 9 الصبح\n…\nأنهي ميعاد يناسب حضرتك؟'
    p111: ``named_above`` (the line just above names the tests and the branch): the heading says only the day."""
    day, where = say_date(snapshot.slot_date, language), place_and_branch(place, branch, language)
    if named_above:
        head = f"المواعيد يوم {day}:" if language == "ar" else f"The times on {day}:"
    else:
        head = f"مواعيد {where} يوم {day} لـ {tests}:" if language == "ar" else f"Times at {where} on {day} for {tests}:"
    return _numbered(head, snapshot, language, more)


def _numbered(head: str, snapshot: DisplayedSlots, language: str, more: bool) -> str:
    lines = [f"{e.position}. {_clock(e.slot_time, language)}" for e in snapshot.entries]
    if len(lines) == 1:
        return "\n".join([head, *lines, "يناسب حضرتك؟" if language == "ar" else "Does it suit you?"])
    if more:
        lines.append("وفيه مواعيد تانية في نفس اليوم، وممكن نعرضها بكلمة «الباقي»." if language == "ar" else "There are more times that day: just say \"more\".")
    return "\n".join([head, *lines, "أنهي ميعاد يناسب حضرتك؟" if language == "ar" else "Which time suits you?"])


def lab_not_a_test_text(entry: DisplayedSlot, *, place: str, tests: str, language: str) -> str:
    """p105: a consultation at a laboratory is not a test: it is not booked from here."""
    if language == "ar":
        return f"{tests} مش تحليل بيتحجز من هنا، وممكن يتحجز مع {place} مباشرة."
    return f"{tests} is not a lab test that can be booked from here; please book it with {place} directly."


def build_displayed_slots(options: list[Any], *, context: Any, selection: Any, at_most: int = MAX_SHOWN) -> tuple[DisplayedSlots, bool]:
    """The numbered list (the first ``at_most`` times) and whether more times exist than are shown."""
    shown = options[:at_most]
    service_id = next(s for s in selection.service_ids if all(s in o.service_ids for o in shown))
    snapshot = DisplayedSlots(
        entries=tuple(
            DisplayedSlot(position=n, option_id=o.option_id, slot_id=o.slot_id, slot_date=o.slot_date, slot_time=o.slot_time,
                          slot_end_time=o.slot_end_time, consultation_mode=o.consultation_mode)
            for n, o in enumerate(shown, start=1)
        ),
        for_revision=context.revision, provider_id=selection.provider_id, doctor_id=selection.doctor_id,
        branch_id=selection.branch_id, service_id=service_id, slot_date=shown[0].slot_date,
    )
    return snapshot, len(options) > len(shown)


def next_times(context: Any, selection: Any) -> DisplayedSlots | None:
    """The list with the times not shown yet added to it, so an earlier number or time still means what it did. None: all of them were shown."""
    options = slots_for_selection(context, selection) if selection.booking_type == "doctor" else sorted(context.offered_options, key=lambda o: (o.slot_time, str(o.slot_id)))
    longer, _ = build_displayed_slots(options, context=context, selection=selection, at_most=len(options))
    return longer if len(longer.entries) > len(context.displayed_slots.entries) else None


def hour_wanted(context: Any) -> time | None:
    """The hour the patient already chose for this day: the time picked before the doctor, branch or place changed, else the exact hour asked for."""
    if context.kept_time is not None and context.kept_day == context.criteria.target_date:
        return context.kept_time
    constraint = context.criteria.time_constraint
    if constraint is not None and constraint.kind == "exact" and not constraint.ambiguous:
        return constraint.alternatives[0].start
    return None


def entry_at(context: Any, selection: Any, wanted: time | None) -> DisplayedSlot | None:
    """That hour in the list just built from the times read in this turn; the list is made longer when the hour comes later in it."""
    if wanted is None or context.displayed_slots is None:
        return None
    found = next((e for e in context.displayed_slots.entries if e.slot_time == wanted), None)
    if found is None and (longer := next_times(context, selection)) is not None:
        found = next((e for e in longer.entries if e.slot_time == wanted), None)
        if found is not None:
            context.displayed_slots = longer
    return found


def not_at_that_hour(wanted: time, *, who: str, language: str) -> str:
    at = _clock(wanted, language)
    return f"الساعة {at} مش متاحة مع {who}." if language == "ar" else f"{at} isn't free with {who}."


def rest_of_times_text(longer: DisplayedSlots | None, *, shown: int, full: bool, language: str) -> str:
    """``full``: the day may have more times than one search reads, so it is not said that these are all."""
    if longer is not None:
        head = "باقي المواعيد:" if language == "ar" else "The rest of the times:"
        lines = [f"{e.position}. {_clock(e.slot_time, language)}" for e in longer.entries[shown:]]
        return "\n".join([head, *lines, "أنهي ميعاد يناسب حضرتك؟" if language == "ar" else "Which time suits you?"])
    if full:
        return "محتاجين ميعاد من الساعة كام؟" if language == "ar" else "From what time is an appointment needed?"
    return "دي كل المواعيد في اليوم ده. أنهي ميعاد يناسب حضرتك؟" if language == "ar" else "Those are all the times that day. Which time suits you?"


def _clock(value: time, language: str) -> str:
    return say_time(value.strftime("%H:%M"), language)


def slot_list_text(snapshot: DisplayedSlots, *, doctor: str, branch: str, language: str, more: bool, service: str | None = None) -> str:
    """'مواعيد <doctor> يوم <date> في <branch>:\n1. 10 الصبح\n…\nأنهي ميعاد يناسب حضرتك؟' (no branch for an online consultation)"""
    day = say_date(snapshot.slot_date, language)
    if service:                                                        # one of several services of this doctor: said, so it can be changed
        doctor = f"{service} مع {doctor}" if language == "ar" else f"{service} with {doctor}"
    if all(e.consultation_mode == "online" for e in snapshot.entries):
        head = (f"مواعيد {doctor} أونلاين يوم {day}:" if language == "ar" else f"Online times for {doctor} on {day}:" if service
                else f"{doctor}'s online times on {day}:")
    else:
        head = f"مواعيد {doctor} يوم {day} في {branch}:" if language == "ar" else f"Times for {doctor} on {day} at {branch}:" if service else f"{doctor}'s times on {day} at {branch}:"
    return _numbered(head, snapshot, language, more)


def slots_are_current(context: Any) -> bool:
    """The list the patient read last is the slot list of THIS search and of the choice still made."""
    snapshot = getattr(context, "displayed_slots", None)
    selection = getattr(context, "provider_selection", None)
    return bool(
        snapshot is not None and selection is not None and getattr(context, "last_list", None) == "slots"
        and snapshot.for_revision == context.revision and snapshot.provider_id == context.criteria.provider_id
        and snapshot.doctor_id == selection.doctor_id and snapshot.branch_id == selection.branch_id
        and snapshot.service_id in selection.service_ids
        and {e.option_id for e in snapshot.entries} <= {o.option_id for o in context.offered_options}
    )


def _times_said(text: str) -> list[time] | None:
    """The times a message that is ONLY a time says ("10", "10:30", "الساعة 10 الصبح", "10:30 AM"), or None."""
    from medmind.resolvers.time import resolve_time_reply_candidates

    kept = [w for w in text.split() if normalize(w) not in FILLERS and normalize(w) not in _TIME_FILLERS]
    if not kept:
        return None
    candidates = resolve_time_reply_candidates(" ".join(kept))
    if not candidates:
        return None
    return [time.fromisoformat(c) for c in candidates]


def choose_displayed_slot(text: str, context: Any) -> SlotPick | None:
    """
    The time the message picks from the slot list the patient read last: a list number or ordinal ("التاني", "2", "رقم ٢", "the
    second one", "الميعاد التاني", "الأخير"), or a time of the list ("الساعة 10", "10:30", "11 الصبح"); "ميعاد تاني" / "another time"
    shows the list again. Anything else (or no current list) returns None: the turn goes on as usual.
    """
    if not slots_are_current(context):
        return None
    entries = list(context.displayed_slots.entries)
    wanted = normalize(text)
    words = wanted.split()
    if not words or len(words) > 8:
        return None

    if tuple(w for w in words if w not in _CHANGE_FILLERS) in _CHANGE:
        return SlotPick("again", size=len(entries))

    stripped = " ".join(w for w in words if w not in _SLOT_WORDS)
    position, pure = number_reference(stripped, len(entries)) if stripped else (None, False)
    if position is not None and pure:
        core = [w for w in stripped.split() if w not in FILLERS]
        bare = len(core) == 1 and core[0].isdigit()
        if not 1 <= position <= len(entries):
            if not bare:
                return SlotPick("out_of_range", position=position, size=len(entries))
            # "11" after a 4-time list: read as a time below
        else:
            return SlotPick("selected", entries[position - 1], position, len(entries))

    said = _times_said(text)
    if said is None:
        return None
    matches = tuple(e for e in entries if e.slot_time in said)
    if len(matches) == 1:
        return SlotPick("selected", matches[0], matches[0].position, len(entries))
    if len(matches) > 1:
        return SlotPick("ambiguous", size=len(entries), candidates=matches)
    return SlotPick("not_listed", size=len(entries))


def out_of_range_text(position: int, size: int, language: str) -> str:
    return (f"مفيش ميعاد رقم {position} في القايمة. نختار رقم من 1 لـ {size}؟" if language == "ar"
            else f"There is no time number {position} in the list. Shall we pick a number from 1 to {size}?")


def not_listed_text(entries: tuple[DisplayedSlot, ...], language: str) -> str:
    """A time that is not free: said, with the free ones again (at most four, else their first and last)."""
    clocks = [_clock(e.slot_time, language) for e in entries]
    if len(clocks) == 1:
        return (f"الميعاد ده مش متاح. المتاح الساعة {clocks[0]} بس. يناسب حضرتك؟" if language == "ar"
                else f"That time isn't free. Only {clocks[0]} is. Does it suit you?")
    if language == "ar":
        free = "، ".join(clocks) if len(clocks) <= 4 else f"من {clocks[0]} لـ {clocks[-1]}"
        return f"الميعاد ده مش متاح. المتاح: {free}. أنهي ميعاد أنسب؟"
    free = ", ".join(clocks) if len(clocks) <= 4 else f"from {clocks[0]} to {clocks[-1]}"
    return f"That time isn't free. The free ones are {free}. Which one works best?"


def no_time_in_part_text(entries: tuple[DisplayedSlot, ...], language: str) -> str:
    """P1-C: «الصبح» while no shown time is in the morning: said so, nothing chosen."""
    return not_listed_text(entries, language).replace("الميعاد ده مش متاح", "مفيش مواعيد في الوقت ده").replace("That time isn't free", "Nothing is free then")


def ambiguous_text(candidates: tuple[DisplayedSlot, ...], language: str) -> str:
    options = "، ".join(f"رقم {c.position} ({_clock(c.slot_time, 'ar')})" for c in candidates) if language == "ar" else \
        ", ".join(f"number {c.position} ({_clock(c.slot_time, 'en')})" for c in candidates)
    return (f"الساعة دي تنفع لأكتر من ميعاد: {options}. أنهي رقم؟" if language == "ar"
            else f"That time fits more than one: {options}. Which number?")


def several_text(candidates: tuple[DisplayedSlot, ...], language: str, excluded: tuple[int, ...] = ()) -> str:
    """P1-C: more than one shown time fits the answer («الصبح» with three morning times): only those, and one question."""
    lead = ""
    if excluded:
        numbers = "، ".join(str(n) for n in excluded) if language == "ar" else ", ".join(str(n) for n in excluded)
        lead = f"تمام، مش رقم {numbers}. " if language == "ar" else f"Okay, not number {numbers}. "
    if len(candidates) == 1:                        # one left after «مش التاني»: still asked, never assumed
        c = candidates[0]
        return (f"{lead}تقصد ميعاد رقم {c.position} ({_clock(c.slot_time, 'ar')})؟" if language == "ar"
                else f"{lead}Do you mean time number {c.position} ({_clock(c.slot_time, 'en')})?")
    if language == "ar":
        options = "، ".join(f"رقم {c.position} ({_clock(c.slot_time, 'ar')})" for c in candidates)
        return f"{lead}فيه أكتر من ميعاد ينفع: {options}. أنهي ميعاد فيهم يناسب حضرتك؟"
    options = ", ".join(f"number {c.position} ({_clock(c.slot_time, 'en')})" for c in candidates)
    return f"{lead}More than one time fits: {options}. Which of these times suits you?"


def help_text(snapshot: DisplayedSlots, language: str) -> str:
    """P1-C: «مش عارف», «انت اختار», «أي ميعاد», "any": the same numbered times again, with help; nothing is chosen for the patient."""
    day = say_date(snapshot.slot_date, language)
    lines = [f"{e.position}. {_clock(e.slot_time, language)}" for e in snapshot.entries]
    if language == "ar":
        return "\n".join([f"ولا يهمك. المواعيد المتاحة يوم {day}:", *lines, "أنهي ميعاد أنسب؟ ممكن الرقم أو الساعة، أو «أقرب ميعاد»."])
    return "\n".join([f"No problem. These are the free times on {day}:", *lines,
                      "Which of these times suits you? The number or the time is enough, or \"the earliest\"."])


def booking_paused_text(entry: DisplayedSlot, *, answer: str, language: str) -> str:
    """
    P1-C: the answer to «نكمل الحجز؟» was no, not now, or unsure: nothing is booked or held, the picked time stays chosen (only in
    this session), and the booking can be resumed with «نكمل الحجز» or another time picked from the same list.
    """
    clock, day = _clock(entry.slot_time, language), say_date(entry.slot_date, language)
    if language == "ar":
        lead = {"no": "تمام، مش هنحجزه.", "not_now": "تمام، مفيش مشكلة.", "unsure": "ولا يهمك، براحة خالص."}[answer]
        return f"{lead} ونقدر نرجع لميعاد {clock} يوم {day} في أي وقت بكلمة «نكمل الحجز»."
    lead = {"no": "Okay, we won't book it.", "not_now": "No problem.", "unsure": "No problem, take your time."}[answer]
    return f"{lead} To go on with {clock} on {day}, just say \"continue with the booking\"."


def slots_payload(snapshot: DisplayedSlots | None) -> list[dict[str, Any]]:
    if snapshot is None:
        return []
    return [{"number": e.position, "option_id": str(e.option_id), "slot_id": str(e.slot_id), "slot_date": e.slot_date.isoformat(),
             "slot_time": e.slot_time.strftime("%H:%M"), "slot_end_time": e.slot_end_time.strftime("%H:%M") if e.slot_end_time else None}
            for e in snapshot.entries]


def selected_slot_payload(context: Any) -> dict[str, Any] | None:
    """The slot chosen in this session (ids and time only), or None. Never a booking."""
    snapshot = getattr(context, "displayed_slots", None)
    if snapshot is None or context.selected_option_id is None:
        return None
    entry = next((e for e in snapshot.entries if e.option_id == context.selected_option_id), None)
    if entry is None:
        return None
    return {"option_id": str(entry.option_id), "slot_id": str(entry.slot_id), "provider_id": str(snapshot.provider_id),
            "doctor_id": str(snapshot.doctor_id) if snapshot.doctor_id is not None else None,
            "branch_id": str(snapshot.branch_id), "service_id": str(snapshot.service_id),
            "slot_date": entry.slot_date.isoformat(), "slot_time": entry.slot_time.strftime("%H:%M"), "reserved": False}
