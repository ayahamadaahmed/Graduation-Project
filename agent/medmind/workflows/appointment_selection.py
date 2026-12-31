"""Choosing one of the patient's own appointments (cancel and reschedule): reading the list, describing it, and understanding the pick.

The list is the Backend's ``list_my_bookings`` for the verified phone: upcoming, active appointments only. A pick is understood with the
shared entity engine (``entity_resolution``): list positions and ordinals through ``number_reference``, names through ``tokens``, so the
words a patient uses mean here what they mean in every other step."""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from medmind.core.tool_executor import MCPToolExecutor
from medmind.entity_resolution import Entity, choose, normalize, tokens
from medmind.resolvers.date import resolve_date
from medmind.resolvers.time import resolve_time_candidates
from medmind.state.models import AppointmentSnapshot

LAB = "lab_test"                                  # the Backend's appointment_kind of a laboratory appointment
_TITLES = frozenset({"د", "دكتور", "دكتوره", "dr", "doctor"})
_YES = frozenset({"ايوه", "ايوه", "اه", "نعم", "تمام", "ماشي", "صح", "yes", "yeah", "yep", "correct"} | {normalize(w) for w in ("ايوة", "أيوه")})
_NO = frozenset({normalize(w) for w in ("لا", "لأ", "كلا", "مش ده", "مش هو", "no", "nope")})
_AR_DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def is_affirmative(text: str | None) -> bool:
    return normalize(text) in _YES


def is_negative(text: str | None) -> bool:
    return normalize(text) in _NO


# ------------------------------------------------------------------------------------------------------------------ reading the list
def _items(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, dict):
        for name in ("appointments", "items", "results", "bookings"):
            if isinstance(result.get(name), list):
                result = result[name]
                break
        else:
            return [result] if result.get("appointment_reference") else []
    return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []


def _first(value: dict[str, Any], *names: str) -> str | None:
    return next((str(value[n]) for n in names if value.get(n)), None)


def to_snapshot(value: dict[str, Any]) -> AppointmentSnapshot | None:
    reference = (_first(value, "appointment_reference", "appointment_code", "booking_code") or "").strip().upper()
    if not reference:
        return None
    lab = value.get("appointment_kind") == LAB
    return AppointmentSnapshot(
        appointment_reference=reference, kind=value.get("appointment_kind"),
        doctor_name=_first(value, "lab_name") if lab else _first(value, "doctor_name", "doctor_name_ar", "doctor_name_en"),
        service_name=_first(value, "service_name", "service_name_ar", "service_name_en"),
        specialty_name=_first(value, "specialty_name", "specialty_name_ar", "specialty_name_en"),
        branch_name=_first(value, "branch_name", "branch_name_ar", "branch_name_en"),
        scheduled_date=_first(value, "scheduled_date", "appointment_date"), start_time=_first(value, "start_time", "appointment_time"),
        end_time=_first(value, "end_time"), status=_first(value, "status"))


async def list_my_bookings(tools: MCPToolExecutor, *, phone: str, credential: str | None, language: str = "ar", limit: int = 20) -> list[dict[str, Any]]:
    """The raw upcoming appointments tied to this verified phone (the Backend already leaves out past and cancelled ones)."""
    result = await tools.call("list_my_bookings", _patient_credential=credential, phone=phone, language="en" if language == "en" else "ar", limit=limit)
    return _items(result)


async def find_my_booking(tools: MCPToolExecutor, *, phone: str, credential: str | None, reference: str, language: str = "ar") -> dict[str, Any] | None:
    """One of this phone's upcoming appointments by reference, or None: any other reference is simply not found."""
    wanted = reference.strip().upper()
    return next((i for i in await list_my_bookings(tools, phone=phone, credential=credential, language=language)
                 if str(i.get("appointment_reference") or "").strip().upper() == wanted and i.get("status") != "cancelled"), None)


async def search_patient_appointments(*, tools: MCPToolExecutor, phone: str, action: str, limit: int = 10, credential: str | None = None,
                                      language: str = "ar") -> list[AppointmentSnapshot]:
    """Appointments to choose from: never a cancelled one, and for a reschedule only a confirmed one."""
    found: list[AppointmentSnapshot] = []
    for item in await list_my_bookings(tools, phone=phone, credential=credential, language=language, limit=max(limit, 20)):
        snapshot = to_snapshot(item)
        status = (snapshot.status or "").strip().lower() if snapshot else ""
        if snapshot is None or status == "cancelled" or (action == "reschedule" and status and status != "confirmed"):
            continue
        found.append(snapshot)
    return found[:limit]


# ------------------------------------------------------------------------------------------------------------------ describing
def day_label(scheduled_date: str | None, *, language: str) -> str:
    raw = (scheduled_date or "").strip()[:10]
    try:
        return (_EN_DAYS if language == "en" else _AR_DAYS)[date.fromisoformat(raw).weekday()]
    except ValueError:
        return raw


def describe_appointment(appointment: AppointmentSnapshot, *, language: str, plain: bool = False) -> str:
    """``plain`` (voice calls): the day and time as they are stored; else the way people say them."""
    from medmind.engine.discovery.replies.doctor import say_date, say_time

    at, on = (appointment.start_time or "")[:5], appointment.scheduled_date
    if not plain:
        at, on = say_time(at, "en" if language == "en" else "ar") or at, say_date(on, "en" if language == "en" else "ar") or on
    lab = appointment.kind == LAB
    if language == "en":
        parts = [f"{'at' if lab else 'with'} {appointment.doctor_name}" if appointment.doctor_name else "", f"for {appointment.service_name}" if appointment.service_name else "",
                 f"on {on}" if appointment.scheduled_date else "", f"at {at}" if at else ""]
        return " ".join(p for p in parts if p)
    parts = [f"{'في' if lab else 'مع'} {appointment.doctor_name}" if appointment.doctor_name else "", f"خدمة {appointment.service_name}" if appointment.service_name else "",
             f"يوم {on}" if appointment.scheduled_date else "", f"الساعة {at}" if at else ""]
    return "، ".join(p for p in parts if p)


def _join(values: list[str], language: str) -> str:
    if len(values) <= 1:
        return "".join(values)
    if language == "en":
        return f"{values[0]} and {values[1]}" if len(values) == 2 else ", ".join(values[:-1]) + f", and {values[-1]}"
    return f"{values[0]}، و{values[1]}" if len(values) == 2 else "، ".join(values[:-1]) + f"، و{values[-1]}"


def build_selection_prompt(appointments: list[AppointmentSnapshot], *, language: str, action: str, plain: bool = False) -> str:
    shown, en, again = appointments[:5], language == "en", action == "reschedule"
    if not shown:
        return ""
    if len(shown) == 1:
        text = describe_appointment(shown[0], language=language, plain=plain)
        if en:
            return f"I found one appointment {text}. Is this the appointment you want to {'reschedule' if again else 'cancel'}?"
        return f"لقيت حجز واحد {text}. هو ده الحجز المطلوب {'تغيير ميعاده' if again else 'إلغاؤه'}؟"
    if any(not (a.scheduled_date or "").strip() for a in shown):
        lines = ". ".join(describe_appointment(a, language=language, plain=plain) for a in shown)
        return f"I found more than one appointment. {lines}. Which appointment do you mean?" if en else f"لقيت أكتر من حجز. {lines}. أنهي حجز تقصد؟"
    grouped: dict[str, dict[str, list[AppointmentSnapshot]]] = {}
    for a in shown:
        grouped.setdefault((a.doctor_name or "").strip(), {}).setdefault(a.scheduled_date.strip()[:10], []).append(a)
    segments = []
    for doctor, days in grouped.items():
        labels = []
        for scheduled, items in days.items():
            label = day_label(scheduled, language=language)
            times = list(dict.fromkeys((i.start_time or "")[:5] for i in items if i.start_time))
            if len(items) > 1 and times:
                label = f"{label} at {_join(times, language)}" if en else f"{label} الساعة {_join(times, language)}"
            labels.append(label)
        text = _join(labels, language)
        segments.append((f"with {doctor}: {text}" if en else f"مع {doctor}: {text}") if doctor else text)
    summary = _join(segments, language)
    if en:
        return f"You have appointments {summary}. Which appointment would you like to {'reschedule' if again else 'cancel'}?"
    return f"عندك حجوزات {summary}. {'أنهي حجز يتغير ميعاده؟' if again else 'أنهي حجز يتلغي؟'}"


# ------------------------------------------------------------------------------------------------------------------ understanding the pick
def _name(value: str | None) -> str:
    return " ".join(w for w in tokens(value) if w not in _TITLES)


def name_matches(wanted: str | None, offered: str | None) -> bool:
    a, b = _name(wanted), _name(offered)
    return bool(a and b and (a == b or a in b or b in a))


def pick_appointment(text: str | None, appointments: list[AppointmentSnapshot], *, tenant_id: str | None = None) -> int | None:
    """The index of the appointment the patient points at ("الأول", "2", "the second", "the one with Dr X"), else None. Never a guess: the
    shared entity engine (``choose``) reads the position or the names, and an ambiguous or approximate pick is a question, not a choice."""
    if not normalize(text) or not appointments:
        return None
    if len(appointments) == 1 and is_affirmative(text):
        return 0
    shown = [Entity(kind="appointment", id=str(i), names=tuple(n for n in (a.doctor_name, a.service_name, a.specialty_name, a.branch_name) if n),
                    tenant_id=tenant_id) for i, a in enumerate(appointments)]
    chosen = choose(text or "", shown, tenant_id=tenant_id).selectable
    return int(chosen.id) if chosen is not None else None


def narrow(appointments: Iterable[AppointmentSnapshot], *, doctor: str | None = None, specialty: str | None = None, service: str | None = None,
           date_text: str | None = None, time_text: str | None = None) -> list[AppointmentSnapshot]:
    """The appointments that fit every detail the patient gave (names always; a day and a time only when given)."""
    rows = list(appointments)
    for wanted, field in ((doctor, "doctor_name"), (specialty, "specialty_name"), (service, "service_name")):
        if wanted:
            rows = [r for r in rows if name_matches(wanted, getattr(r, field))]
    day = resolve_date(date_text) if date_text else None
    if day is not None:
        rows = [r for r in rows if str(r.scheduled_date or "")[:10] == day.isoformat()]
    times = resolve_time_candidates(time_text) if time_text else None
    if times:
        rows = [r for r in rows if str(r.start_time or "")[:5] in times]
    return rows
