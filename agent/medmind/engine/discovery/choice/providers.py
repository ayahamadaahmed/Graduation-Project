"""
Global AI Search, Stage 3E: choosing a doctor, a service and a branch INSIDE the provider the patient chose.

Install as  agent\\medmind\\global_provider_choice.py  (new file).

  * Inside a chosen clinic, hospital or medical center a doctor search shows the provider's doctors as a numbered list (catalog only:
    no appointment is claimed). The patient picks one by number, ordinal or name ("التاني", "رقم ٢", "د. أحمد", "the second one").
  * The doctor's verified services decide the service: the one the patient chose (a 3D service pick, or the service the search
    named) is never overridden; otherwise a consultation (a teleconsultation for an online visit) is taken automatically ONLY when it
    is the one compatible service; anything else is a numbered list.
  * A branch is confirmed automatically ONLY when exactly one branch joins the chosen doctor and service in the catalog; otherwise
    the branches are a numbered list.
  * A laboratory has no doctor: its test (3D) and one of its active branches (list_global_provider_branches). No appointment time is
    claimed for a laboratory.
  * Every doctor, service and branch is an entry of the verified catalog of THAT provider, joined by a verified doctor-branch-service
    offering (ProviderSelection refuses anything else). A choice is read only against the numbered list the server printed last.

Pure functions; no I/O. Session state only: nothing is booked, reserved or written. Stage 3F (choosing a time) and 3G (the booking
handoff) are separate.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any, Literal
from medmind.entity_ids import entity_id

from medmind.engine.discovery.session.context import (
    ChoiceEntry,
    ChoiceOffering,
    DisplayedChoices,
    ProviderSelection,
)
from medmind.engine.discovery.replies.natural_text import area_name, opener, tidy
from medmind.engine.discovery.choice.identity import FILLERS, LAST_WORDS, NUMBER_PREFIX, NUMBER_WORDS, ORDINALS, normalize, number_reference

DOCTOR_PLACES = frozenset({"clinic", "hospital", "medical_center"})
MAX_DOCTORS = 20
MAX_BRANCHES = 20
MAX_SERVICES = 20

# words that only say what kind of entry is meant ("الدكتور التاني", "فرع المعادي", "the second branch"), and doctors' titles
_KIND_WORDS = frozenset(normalize(w) for w in (
    "دكتور", "الدكتور", "دكتورة", "الدكتورة", "دكاترة", "د", "دكتوره", "الدكتوره", "dr", "doctor", "doc",
    "فرع", "الفرع", "branch", "خدمة", "الخدمة", "خدمه", "الخدمه", "service", "كشف", "الكشف",
))


class ChoiceCatalogError(RuntimeError):
    """A catalog row that is not of the chosen provider, or is incomplete: nothing is shown or stored (fail closed)."""


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


# ================================================================================================ the search a selection belongs to
def doctor_basis(criteria: Any, chosen_service: Any = None) -> str:
    """The doctor search a list and a selection belong to: another specialty, doctor name, service, or another service picked by the
    patient is another search (the day, the time and the visit mode are not: they are chosen after the doctor)."""
    picked = ""
    if chosen_service is not None and getattr(criteria, "provider_id", None) is not None and (
        chosen_service.provider_id == criteria.provider_id
    ):
        picked = str(chosen_service.service_id)
    parts = (
        normalize(getattr(criteria, "specialty", None) or ""), normalize(getattr(criteria, "doctor_name", None) or ""),
        normalize(getattr(criteria, "service_query", None) or ""), picked,
    )
    return ("doctor|" + "|".join(p.replace("|", " ") for p in parts))[:600]


def _same_doctor_search(stored: str, now: str, selection: Any) -> bool:
    """The same search, or only the specialty said again in other words that name the chosen doctor's own specialty
    ("جلدية" then "Dermatology")."""
    if stored == now:
        return True
    old, new = stored.split("|"), now.split("|")
    if len(old) != 5 or len(new) != 5 or old[2:] != new[2:] or not new[1] or selection.doctor_id is None:
        return False
    doctor = next((d for d in selection.doctors if d.item_id == selection.doctor_id), None)
    names = [normalize(n) for n in (doctor.detail_ar, doctor.detail_en) if n] if doctor else []
    return any(new[1] in n or n in new[1] for n in names)


def lab_basis(service_ids: Iterable[Any]) -> str:
    return ("lab|" + ",".join(sorted(str(entity_id(s)) for s in service_ids)))[:600]


def chosen_entry_is(context: Any, kinds: Iterable[str]) -> bool:
    entry = getattr(context, "selected_provider", None)
    provider_id = getattr(getattr(context, "criteria", None), "provider_id", None)
    return entry is not None and provider_id is not None and entry.provider_id == provider_id and entry.org_type in set(kinds)


def doctor_choice_applies(context: Any) -> bool:
    """Stage 3E is in charge of a doctor search: a doctor booking inside a chosen clinic, hospital or medical center, with something to
    search doctors by."""
    criteria = context.criteria
    return (
        criteria.booking_type == "doctor"
        and chosen_entry_is(context, DOCTOR_PLACES)
        and bool(criteria.specialty or criteria.doctor_name or criteria.service_query)
    )


def selection_is_current(context: Any) -> bool:
    """The stored selection belongs to the chosen provider and to the search being made now."""
    selection = getattr(context, "provider_selection", None)
    if selection is None or selection.provider_id != getattr(context.criteria, "provider_id", None):
        return False
    if selection.booking_type == "doctor":
        return doctor_choice_applies(context) and _same_doctor_search(
            selection.basis, doctor_basis(context.criteria, getattr(context, "chosen_service", None)), selection,
        )
    return chosen_entry_is(context, ("diagnostic_lab",))


def complete_selection(context: Any) -> ProviderSelection | None:
    """The selection the next doctor search is scoped to (doctor, branch and service chosen), or None."""
    selection = getattr(context, "provider_selection", None)
    if selection is not None and selection.booking_type == "doctor" and selection.complete and selection_is_current(context):
        return selection
    return None


def choices_are_current(context: Any) -> bool:
    shown = getattr(context, "displayed_choices", None)
    selection = getattr(context, "provider_selection", None)
    return (
        shown is not None and selection is not None and getattr(context, "last_list", None) == "choices"
        and selection_is_current(context) and shown.provider_id == selection.provider_id and shown.basis == selection.basis
    )


# ================================================================================================ the verified catalog
def doctor_catalog(doctors: Sequence[Mapping[str, Any]], *, provider_id: Any, basis: str) -> tuple[ProviderSelection, bool]:
    """
    (an empty selection holding the verified catalog, whether more doctors exist than are kept) from the grouped doctor records of a
    provider-scoped doctor search (provider, doctor, specialty, branches, services and their exact offerings). A record of another
    provider, or without its ids or names, fails closed.
    """
    pid = entity_id(provider_id)
    doctor_entries: dict[str, ChoiceEntry] = {}
    services: dict[str, ChoiceEntry] = {}
    branches: dict[str, ChoiceEntry] = {}
    offerings: list[ChoiceOffering] = []
    incomplete = False
    for record in doctors:
        try:
            if entity_id(record.get("provider_id")) != pid:
                raise ChoiceCatalogError("A doctor of another provider.")
            did = entity_id(record["doctor_id"])
            name_ar, name_en = _clean(record.get("doctor_name_ar")), _clean(record.get("doctor_name_en"))
            if not (name_ar or name_en):
                raise ChoiceCatalogError("A doctor without a name.")
            if did not in doctor_entries:
                if len(doctor_entries) >= MAX_DOCTORS:
                    incomplete = True
                    continue
                doctor_entries[did] = ChoiceEntry(
                    kind="doctor", item_id=did, name_ar=(name_ar or name_en)[:400], name_en=(name_en or name_ar)[:400],
                    detail_ar=_clean(record.get("specialty_name_ar"))[:200] or None,
                    detail_en=_clean(record.get("specialty_name_en"))[:200] or None,
                    first_time=time.fromisoformat(record["first_opening"]["time"]) if record.get("first_opening") else None,
                )
            branch_names = {str(b.get("branch_id")).lower(): b for b in record.get("branches") or [] if isinstance(b, Mapping)}
            service_rows = {str(s.get("service_id")).lower(): s for s in record.get("services") or [] if isinstance(s, Mapping)}
            for offering in record.get("offerings") or []:
                if entity_id(offering.get("provider_id", pid)) != pid or entity_id(offering["doctor_id"]) != did:
                    raise ChoiceCatalogError("An offering of another provider or doctor.")
                bid, sid = entity_id(offering["branch_id"]), entity_id(offering["service_id"])
                branch = branch_names.get(str(bid).lower(), offering)
                service = service_rows.get(str(sid).lower(), offering)
                if bid not in branches:
                    b_en = _clean(branch.get("branch_name_en"))
                    b_ar = _clean(branch.get("branch_name_ar")) or b_en
                    if not b_en:
                        raise ChoiceCatalogError("A branch without a name.")
                    governorate = _clean(branch.get("branch_governorate"))[:200] or None
                    branches[bid] = ChoiceEntry(kind="branch", item_id=bid, name_ar=b_ar[:400], name_en=b_en[:400],
                                                detail_ar=area_name(governorate, "ar"), detail_en=area_name(governorate, "en"))   # C-1 (d)
                if sid not in services:
                    s_en, s_ar = _clean(service.get("service_name_en")), _clean(service.get("service_name_ar"))
                    if not (s_en or s_ar):
                        raise ChoiceCatalogError("A service without a name.")
                    services[sid] = ChoiceEntry(kind="service", item_id=sid, name_ar=(s_ar or s_en)[:400], name_en=(s_en or s_ar)[:400],
                                                service_type=(_clean(service.get("service_type"))[:30] or None))
                item = ChoiceOffering(doctor_id=did, branch_id=bid, service_id=sid)
                if item not in offerings:
                    offerings.append(item)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ChoiceCatalogError("Incomplete doctor record.") from exc
    selection = ProviderSelection(
        provider_id=pid, booking_type="doctor", basis=basis, doctors=tuple(doctor_entries.values()),
        services=tuple(services.values())[:60], branches=tuple(branches.values())[:40], offerings=tuple(offerings)[:400],
    )
    return selection, incomplete


def lab_catalog(*, provider_id: Any, services: Sequence[Any], branches: Sequence[Mapping[str, Any]]) -> ProviderSelection:
    """A laboratory's selection: the tests the patient asked for (3D service entries of that lab) at every active branch of it (the
    catalog links a laboratory's services to the laboratory, not to one branch). A branch of another provider fails closed."""
    pid = entity_id(provider_id)
    service_entries: list[ChoiceEntry] = []
    for item in services:
        if entity_id(item.provider_id) != pid:
            raise ChoiceCatalogError("A service of another provider.")
        service_entries.append(ChoiceEntry(kind="service", item_id=entity_id(item.service_id), name_ar=item.service_name_ar[:400],
                                           name_en=item.service_name_en[:400], service_type=item.service_type))
    branch_entries: list[ChoiceEntry] = []
    for row in branches:
        try:
            if entity_id(row.get("provider_id")) != pid:
                raise ChoiceCatalogError("A branch of another provider.")
            bid = entity_id(row.get("branch_id") or row.get("id"))
            b_en = _clean(row.get("name_en") or row.get("branch_name_en"))
            b_ar = _clean(row.get("name_ar") or row.get("branch_name_ar")) or b_en
        except (TypeError, ValueError, AttributeError) as exc:
            raise ChoiceCatalogError("Incomplete branch record.") from exc
        if not b_en:
            raise ChoiceCatalogError("A branch without a name.")
        if any(e.item_id == bid for e in branch_entries):
            continue
        governorate = _clean(row.get("governorate") or row.get("branch_governorate"))[:200] or None
        branch_entries.append(ChoiceEntry(kind="branch", item_id=bid, name_ar=b_ar[:400], name_en=b_en[:400],
                                          detail_ar=area_name(governorate, "ar"), detail_en=area_name(governorate, "en")))     # C-1 (d)
    branch_entries = branch_entries[:MAX_BRANCHES]
    ids = tuple(e.item_id for e in service_entries)[:5]
    return ProviderSelection(
        provider_id=pid, booking_type="lab", basis=lab_basis(ids), services=tuple(service_entries)[:5],
        branches=tuple(branch_entries),
        offerings=tuple(ChoiceOffering(branch_id=b.item_id, service_id=s.item_id) for b in branch_entries for s in service_entries[:5]),
        service_ids=ids, service_source="patient",
    )


# ================================================================================================ what is compatible
def _entry(entries: Sequence[ChoiceEntry], item_id: Any) -> ChoiceEntry | None:
    return next((e for e in entries if e.item_id == item_id), None)


def doctor_services(selection: ProviderSelection, doctor_id: str) -> list[ChoiceEntry]:
    ids = list(dict.fromkeys(o.service_id for o in selection.offerings if o.doctor_id == doctor_id))
    return [e for e in (_entry(selection.services, sid) for sid in ids) if e is not None]


def compatible_services(selection: ProviderSelection, doctor_id: str, *, criteria: Any, chosen_service: Any) -> tuple[list[ChoiceEntry], bool]:
    """(the chosen doctor's services that fit what the patient asked for, whether the patient asked for a service explicitly)."""
    offered = doctor_services(selection, doctor_id)
    if chosen_service is not None and chosen_service.provider_id == selection.provider_id:
        return [s for s in offered if s.item_id == chosen_service.service_id], True
    if (getattr(criteria, "service_query", None) or "").strip():
        return offered, True                          # the backend matched the service the search named
    # The backend books an online slot only for a "consultation" service (SERVICE_NOT_OFFERED_ONLINE), so that is the
    # ordinary visit of both modes.
    wanted = "consultation"
    return [s for s in offered if s.service_type == wanted], False


def compatible_branches(selection: ProviderSelection) -> list[ChoiceEntry]:
    """The branches that join the chosen doctor (none for a lab) and EVERY chosen service in the catalog."""
    doctor = selection.doctor_id if selection.booking_type == "doctor" else None
    offered = {(o.doctor_id, o.branch_id, o.service_id) for o in selection.offerings}
    ids = list(dict.fromkeys(o.branch_id for o in selection.offerings))
    return [b for b in selection.branches if b.item_id in ids and all((doctor, b.item_id, s) in offered for s in selection.service_ids)]


# ================================================================================================ the texts the patient reads
def label(entry: ChoiceEntry, language: str) -> str:
    return entry.name_ar if language == "ar" else entry.name_en


def branch_label(entry: ChoiceEntry, language: str) -> str:
    name = label(entry, language)
    area = entry.detail_ar if language == "ar" else entry.detail_en
    return f"{name} — {area}" if area and normalize(area) not in normalize(name) else name


def _line(number: int, entry: ChoiceEntry, language: str) -> str:
    if entry.kind == "doctor" and entry.first_time is not None:            # offered because this time was read for the day searched
        from medmind.engine.discovery.replies.doctor import say_time

        clock = say_time(entry.first_time.strftime("%H:%M"), language)
        return f"{number}. {label(entry, language)} — أول ميعاد {clock}" if language == "ar" else f"{number}. {label(entry, language)} — from {clock}"
    if entry.kind == "doctor":
        detail = entry.detail_ar if language == "ar" else entry.detail_en
        return f"{number}. {label(entry, language)}" + (f" — {detail}" if detail else "")
    if entry.kind == "branch":
        return f"{number}. {branch_label(entry, language)}"
    return f"{number}. {label(entry, language)}"


QUESTIONS = {
    ("doctor", "ar", True): "أنهي دكتور يناسب حضرتك؟",
    ("doctor", "ar", False): "نكمل مع الدكتور ده؟",
    ("doctor", "en", True): "Which doctor would you like?",
    ("doctor", "en", False): "Shall we go ahead with this doctor?",
    ("service", "ar", True): "أنهي خدمة تناسب حضرتك؟",
    ("service", "ar", False): "نكمل بالخدمة دي؟",
    ("service", "en", True): "Which service would you like?",
    ("service", "en", False): "Shall we go ahead with this service?",
    ("branch", "ar", True): "أنهي فرع يناسب حضرتك؟",
    ("branch", "ar", False): "نكمل في الفرع ده؟",
    ("branch", "en", True): "Which branch suits you?",
    ("branch", "en", False): "Shall we go ahead with this branch?",
}


def choice_list(kind: str, entries: Sequence[ChoiceEntry], *, selection: ProviderSelection, language: str, heading: str,
                incomplete: bool = False) -> tuple[str, DisplayedChoices]:
    """The numbered list the patient chooses from (1..n, the server's numbers) and the snapshot that remembers it."""
    entries = list(entries)[:20]
    question = QUESTIONS[(kind, language, len(entries) > 1)]
    lines = [heading] + [_line(n, e, language) for n, e in enumerate(entries, start=1)]
    if incomplete:
        lines.append("وفيه دكاترة تانيين كمان هناك؛ اسم الدكتور يكفي عشان ندوّر عليه." if language == "ar"
                     else "There are more doctors there too; a doctor's name is enough to look them up.")
    lines.append(question)
    shown = DisplayedChoices(kind=kind, provider_id=selection.provider_id, basis=selection.basis, entries=tuple(entries),
                             question=question, incomplete=incomplete, language=language if language in ("ar", "en") else None)
    return "\n".join(lines), shown


def doctors_heading(place: str, language: str, day: date | None = None, conditions: str = "") -> str:
    if day is None:
        return f"الدكاترة في {place}:" if language == "ar" else f"The doctors at {place}:"
    from medmind.engine.discovery.replies.doctor import say_date

    when = say_date(day, language) + conditions
    return f"المتاح يوم {when} في {place}:" if language == "ar" else f"Available on {when} at {place}:"


def services_heading(doctor: ChoiceEntry, language: str) -> str:
    return f"المتاح مع {label(doctor, language)}:" if language == "ar" else f"Available with {label(doctor, language)}:"


def missing_service_heading(wanted: str, doctor: ChoiceEntry, language: str) -> str:
    if language == "ar":
        return f"«{wanted}» مش ظاهرة ضمن خدمات {label(doctor, language)} هنا. الخدمات المسجلة مع {label(doctor, language)} هنا:"
    return f"\"{wanted}\" isn't listed among {label(doctor, language)}'s services here. The services listed here are:"


def branches_heading(selection: ProviderSelection, place: str, language: str) -> str:
    services = [label(_entry(selection.services, s), language) for s in selection.service_ids if _entry(selection.services, s)]
    named = ("، ".join(f"«{s}»" for s in services) if language == "ar" else ", ".join(f"\"{s}\"" for s in services))
    if selection.booking_type == "lab":
        return f"فروع {place} لـ {named}:" if language == "ar" else f"Branches of {place} for {named}:"
    doctor = _entry(selection.doctors, selection.doctor_id)
    who = label(doctor, language) if doctor else ""
    return (f"مواعيد {who} في أكتر من فرع:" if language == "ar" else f"{who} is available at these branches:")


def picked_text(entry: ChoiceEntry, language: str) -> str:
    """C-1 (b): the patient's pick, acknowledged once with one of the equivalent words (stable per entry)."""
    word = opener(entry.item_id, language)
    if entry.kind == "branch":
        named = branch_label(entry, language)
    elif entry.kind == "service":
        named = f"«{label(entry, language)}»" if language == "ar" else f"\"{label(entry, language)}\""
    else:
        named = label(entry, language)
    return f"{word}، {named}." if language == "ar" else f"{word}, {named}."


def summary_text(selection: ProviderSelection, *, place: str, language: str, recap: bool = True) -> str:
    """A laboratory's tests and branch in one line (C-1 (c): nothing when this reply already named both)."""
    from medmind.engine.discovery.replies.natural_text import place_and_branch

    if not recap:
        return ""
    services = [label(_entry(selection.services, s), language) for s in selection.service_ids]
    named = "، ".join(f"«{s}»" for s in services) if language == "ar" else ", ".join(f"\"{s}\"" for s in services)
    where = place_and_branch(place, branch_label(_entry(selection.branches, selection.branch_id), language), language)
    return f"يبقى {named} في {where}." if language == "ar" else f"So that's {named} at {where}."


def no_branch_text(place: str, language: str) -> str:
    return (f"مش ظاهر فروع نشطة لـ{place} حاليًا، فمش هنقدر نحدد فرع دلوقتي." if language == "ar"
            else f"No active branch of {place} is listed right now, so a branch can't be chosen yet.")


def declined_text(kind: str, language: str) -> str:
    if language == "ar":
        return {"doctor": "تمام، مش هنكمل مع الدكتور ده. ممكن نختار تخصص تاني أو «مكان تاني».",
                "service": "تمام. نختار «خدمة تانية» ولا «دكتور تاني»؟",
                "branch": "تمام. ممكن نختار «دكتور تاني» أو «مكان تاني»."}[kind]
    return {"doctor": "Okay, not this doctor. You can name another specialty or say \"another place\".",
            "service": "Okay. Would you like \"another service\" or \"another doctor\"?",
            "branch": "Okay. We can choose \"another doctor\" or \"another place\"."}[kind]


def out_of_range_text(kind: str, position: int, size: int, language: str) -> str:
    noun_ar = {"doctor": "الدكاترة", "service": "الخدمات", "branch": "الفروع"}[kind]
    noun_en = {"doctor": "doctors", "service": "services", "branch": "branches"}[kind]
    if language == "ar":
        return f"مفيش رقم {position} في قايمة {noun_ar}؛ الأرقام من 1 لـ {size}."
    return f"There's no number {position} in the list of {noun_en}; the numbers go from 1 to {size}."


def ambiguous_text(candidates: Sequence[tuple[int, ChoiceEntry]], language: str) -> str:
    named = [f"{n}. {label(e, language)}" for n, e in candidates]
    if language == "ar":
        return "الاسم ده ينطبق على أكتر من واحد:\n" + "\n".join(named) + "\nأنهي رقم فيهم؟"
    return "That name fits more than one:\n" + "\n".join(named) + "\nWhich number?"


_WHICH = {
    ("doctor", "ar"): "أنهي دكتور فيهم يناسب حضرتك؟", ("doctor", "en"): "Which of these doctors would you like?",
    ("service", "ar"): "أنهي خدمة فيهم تناسب حضرتك؟", ("service", "en"): "Which of these services would you like?",
    ("branch", "ar"): "أنهي فرع فيهم يناسب حضرتك؟", ("branch", "en"): "Which of these branches suits you?",
}


def several_text(kind: str, candidates: Sequence[tuple[int, ChoiceEntry]], language: str, excluded: Sequence[int] = ()) -> str:
    """P1-C: more than one entry of the list fits the answer: only those, numbered as shown, and one question about that kind."""
    lead = ""
    if excluded:
        numbers = ("، " if language == "ar" else ", ").join(str(n) for n in excluded)
        lead = f"تمام، مش رقم {numbers}.\n" if language == "ar" else f"Okay, not number {numbers}.\n"
    if len(candidates) == 1:                        # one left after «مش التاني»: still asked, never assumed
        n, e = candidates[0]
        return lead + (f"تقصد رقم {n}: {label(e, language)}؟" if language == "ar" else f"Do you mean number {n}: {label(e, language)}?")
    return lead + "\n".join([_line(n, e, language) for n, e in candidates] + [_WHICH[(kind, language)]])


def help_text(shown: DisplayedChoices, language: str) -> str:
    """P1-C: «مش عارف», «انت اختار», "any": the same numbered list again, with help; nothing is chosen for the patient."""
    lines = [_line(n, e, language) for n, e in enumerate(shown.entries, start=1)]
    if language == "ar":
        return "\n".join(["ولا يهمك، براحة خالص:", *lines,
                          _WHICH[(shown.kind, language)] + " الرقم أو الاسم يكفي."])
    return "\n".join(["No problem, take your time:", *lines,
                      _WHICH[(shown.kind, language)] + " You can say the number or the name."])


# ================================================================================================ the next step
@dataclass
class Step:
    """What the reply asks next (a list, or the finished choice) and the selection and list to store."""
    selection: ProviderSelection
    reply: str
    shown: DisplayedChoices | None = None
    done: bool = False
    notes: list[str] = field(default_factory=list)


def decide(selection: ProviderSelection, *, criteria: Any, chosen_service: Any, place: str, language: str, incomplete: bool = False,
           ask: str | None = None, first_visits: Mapping[str, str] | None = None) -> Step:
    """A doctor's booking inside the chosen place, from what can be booked on the day searched (``bookable``): one question, or the finished
    choice. What only one thing fits is not asked and not announced: the times name the doctor and the branch, the summary names the rest.
    ``ask``: the patient wants another doctor, service or branch: that list is shown when there is more than one. ``first_visits``: doctor ->
    the one service that is an ordinary first visit (search.doctors.first_visit_service): taken when no service was asked for, and named with
    the times and in the summary, so "متابعة" or another service can still be said."""
    from medmind.engine.discovery.replies.doctor import said_conditions

    if not selection.doctors:
        raise ChoiceCatalogError("No doctor to choose from.")

    def listed(kind: str, entries: Sequence[ChoiceEntry], heading: str, *, more: bool = False) -> Step:
        text, shown = choice_list(kind, entries, selection=selection, language=language, heading=heading, incomplete=more)
        return Step(selection, text, shown)

    if selection.doctor_id is None:
        if len(selection.doctors) > 1:
            return listed("doctor", selection.doctors, doctors_heading(place, language, criteria.target_date, said_conditions(criteria, language)), more=incomplete)
        selection = ProviderSelection.model_validate({**selection.model_dump(), "doctor_id": selection.doctors[0].item_id, "doctor_source": "only_one"})
    doctor = _entry(selection.doctors, selection.doctor_id)
    if not selection.service_ids:
        fitting, explicit = compatible_services(selection, selection.doctor_id, criteria=criteria, chosen_service=chosen_service)
        offered = doctor_services(selection, selection.doctor_id)
        if len(fitting) > 1 and not explicit and ask != "service":
            usual = str((first_visits or {}).get(str(selection.doctor_id)) or "")
            fitting = [s for s in fitting if str(s.item_id) == usual] or fitting
        if len(fitting) != 1 or (ask == "service" and len(offered) > 1):
            heading = services_heading(doctor, language)
            if not fitting and explicit and chosen_service is not None:
                heading = missing_service_heading(chosen_service.service_name_ar if language == "ar" else chosen_service.service_name_en, doctor, language)
            return listed("service", (offered if ask == "service" else fitting or offered)[:MAX_SERVICES], heading)
        selection = ProviderSelection.model_validate({**selection.model_dump(), "service_ids": (fitting[0].item_id,),
                                                      "service_source": "patient" if explicit else "only_one"})
    if selection.branch_id is None:
        fitting = compatible_branches(selection)
        if not fitting:
            return Step(selection, no_branch_text(place, language))
        if len(fitting) > 1:
            return listed("branch", fitting[:MAX_BRANCHES], branches_heading(selection, place, language))
        selection = ProviderSelection.model_validate({**selection.model_dump(), "branch_id": fitting[0].item_id, "branch_source": "only_one"})
    return Step(selection, "", None, done=True)


def patients_picks(selection: ProviderSelection | None) -> ProviderSelection | None:
    """What the PATIENT chose of it (never what was the only one on the day looked at): kept when the day, the time or the visit mode
    changes; the rest is decided again from the new day. None when no doctor was chosen."""
    if selection is None or selection.booking_type != "doctor" or selection.doctor_id is None or selection.doctor_source == "only_one":
        return None
    if selection.branch_source == "patient":
        return selection
    cleared = {"branch_id": None, "branch_source": None}
    if selection.service_source != "patient":
        cleared.update(service_ids=(), service_source=None)
    return ProviderSelection.model_validate({**selection.model_dump(), **cleared})


def with_picks(selection: ProviderSelection, picks: ProviderSelection | None) -> ProviderSelection:
    """The picks set on the catalog of the day searched; one that is not offered that day is left open (and asked)."""
    if picks is None or _entry(selection.doctors, picks.doctor_id) is None:
        return selection
    chosen = {**selection.model_dump(), "doctor_id": picks.doctor_id, "doctor_source": "patient"}
    if picks.service_ids and any(o.doctor_id == picks.doctor_id and o.service_id == picks.service_ids[0] for o in selection.offerings):
        chosen.update(service_ids=picks.service_ids, service_source=picks.service_source)
        if picks.branch_id is not None and any((o.doctor_id, o.branch_id, o.service_id) == (picks.doctor_id, picks.branch_id, picks.service_ids[0])
                                               for o in selection.offerings):
            chosen.update(branch_id=picks.branch_id, branch_source=picks.branch_source)
    return ProviderSelection.model_validate(chosen)


def advance(selection: ProviderSelection, *, place: str, language: str, said: list[str] | None = None, picked: str | None = None) -> Step:
    """A laboratory's choice: its tests are known; the branch is confirmed when it is the only one, else asked."""
    said = list(said or [])
    named_now = {picked} if picked else set()           # C-1 (c): the parts this reply names
    if selection.branch_id is None:
        fitting = compatible_branches(selection)
        if not fitting:
            return Step(selection, tidy("\n".join(said + [no_branch_text(place, language)]), language))
        if len(fitting) > 1:
            text, shown = choice_list("branch", fitting[:MAX_BRANCHES], selection=selection, language=language,
                                      heading=branches_heading(selection, place, language))
            return Step(selection, tidy("\n".join(said + [text]), language), shown)
        selection = ProviderSelection.model_validate({**selection.model_dump(), "branch_id": fitting[0].item_id, "branch_source": "only_one"})
    recap = not {"service", "branch"} <= named_now
    if recap and picked and said:
        said = said[1:]                                                            # the pick's own line: the recap names it
    closing = summary_text(selection, place=place, language=language, recap=recap)
    if recap and closing and not said:
        closing = (f"{opener(selection.branch_id, language)}، " if language == "ar" else f"{opener(selection.branch_id, language)}, ") + (
            closing[len("يبقى "):] if language == "ar" else closing[0].lower() + closing[1:])
    said.append(closing)
    return Step(selection, tidy("\n".join(part for part in said if part), language), None, done=True)


def apply_pick(selection: ProviderSelection, entry: ChoiceEntry) -> ProviderSelection:
    """The entry the patient chose, set on the selection (the later steps cleared); the validator refuses a choice the catalog does
    not join to the earlier ones."""
    if entry.kind == "doctor":
        if _entry(selection.doctors, entry.item_id) is None:
            raise ChoiceCatalogError("Not a doctor of this list.")
        update = {"doctor_id": entry.item_id, "doctor_source": "patient", "service_ids": (), "service_source": None, "branch_id": None, "branch_source": None}
    elif entry.kind == "service":
        if _entry(selection.services, entry.item_id) is None:
            raise ChoiceCatalogError("Not a service of this list.")
        update = {"doctor_source": "patient" if selection.booking_type == "doctor" else None,          # a service of this doctor: the doctor is accepted with it
                  "service_ids": (entry.item_id,), "service_source": "patient", "branch_id": None, "branch_source": None}
    else:
        if _entry(selection.branches, entry.item_id) is None:
            raise ChoiceCatalogError("Not a branch of this list.")
        update = {"branch_id": entry.item_id, "branch_source": "patient",
                  **({"doctor_source": "patient", "service_source": "patient"} if selection.booking_type == "doctor" else {})}
    return ProviderSelection.model_validate({**selection.model_dump(), **update})


# ================================================================================================ reading the patient's choice
@dataclass(frozen=True)
class ChoicePick:
    # P1-C: "several" (more than one entry fits: «الدكتور» alone, «مش التاني»; candidates (n, entry); asked, never guessed) and
    # "help" (unsure / "you choose": the same list again, with help)
    kind: Literal["selected", "out_of_range", "ambiguous", "declined", "several", "help"]
    entry: ChoiceEntry | None = None
    position: int | None = None
    size: int = 0
    candidates: tuple = ()
    excluded: tuple = ()


def _known_choice_words() -> set[str]:
    return set(ORDINALS) | set(NUMBER_WORDS) | set(NUMBER_PREFIX) | {"ال", "واحد", "one"} | {w for p in LAST_WORDS for w in p.split()}


def choose_displayed_choice(text: str, context: Any, last_reply: str | None = None) -> ChoicePick | None:
    """
    The doctor, service or branch the message picks from the numbered 3E list the patient read last ("التاني", "2", "رقم ٢",
    "the second one", "الدكتور التاني", a whole or unique part of a name, "فرع المعادي"), or None (the turn goes on as usual).
    A one-entry list also takes a plain yes ("آه", "ماشي", "Go ahead") or no, when its question is the reply the patient read.
    """
    if not choices_are_current(context):
        return None
    shown = context.displayed_choices
    entries = list(shown.entries)
    wanted = normalize(text)
    words = wanted.split()
    if not words or len(words) > 8:
        return None

    if len(entries) == 1 and last_reply and shown.question and shown.question in last_reply:
        from medmind.engine.discovery.replies.receptionist import offer_answer

        answer = offer_answer(text)
        if answer == "accept":
            return ChoicePick("selected", entries[0], 1, 1)
        if answer == "reject":
            return ChoicePick("declined", entries[0], 1, 1)

    position, _ = number_reference(wanted, len(entries))
    core = [w for w in words if w not in FILLERS]
    if position is not None:
        known = _known_choice_words() | _KIND_WORDS
        if not all(w.isdigit() or w in known for w in core):
            return None
        if not 1 <= position <= len(entries):
            return ChoicePick("out_of_range", None, position, len(entries))
        return ChoicePick("selected", entries[position - 1], position, len(entries))

    said = [w for w in core if w not in _KIND_WORDS]
    if not said:
        return None
    if len(said) == 1 and said[0].isdigit() and len(said[0]) <= 2:          # "دكتور 2", "فرع ٢" (a digit after the kind word)
        position = int(said[0])
        if not 1 <= position <= len(entries):
            return ChoicePick("out_of_range", None, position, len(entries))
        return ChoicePick("selected", entries[position - 1], position, len(entries))

    def tokens(entry: ChoiceEntry) -> set[str]:
        names = {*normalize(entry.name_ar).split(), *normalize(entry.name_en).split()}
        if entry.kind == "branch":
            names |= {*normalize(entry.detail_ar or "").split(), *normalize(entry.detail_en or "").split()}
        return names - _KIND_WORDS

    matches = [(n, e) for n, e in enumerate(entries, start=1) if set(said) <= tokens(e)]
    if len(matches) == 1:
        return ChoicePick("selected", matches[0][1], matches[0][0], len(entries))
    if len(matches) > 1:
        return ChoicePick("ambiguous", None, None, len(entries), tuple(matches))
    return None


_CHANGE = {
    "doctor": {("دكتور", "تاني"), ("دكتوره", "تانيه"), ("دكتور", "غيره"), ("غير", "الدكتور"), ("another", "doctor"),
               ("different", "doctor"), ("other", "doctor")},
    "service": {("خدمه", "تانيه"), ("another", "service"), ("different", "service"), ("other", "service")},
    "branch": {("فرع", "تاني"), ("another", "branch"), ("different", "branch"), ("other", "branch")},
}
_CHANGE_FILLERS = FILLERS | {"عايزين", "عاوزين", "ممكن", "طب", "طيب", "a", "an", "can", "we", "pick", "see", "show", "me", "ده", "دا"}


def change_request(text: str, context: Any) -> str | None:
    """ "دكتور تاني", "فرع تاني", "خدمة تانية", "another doctor": the patient wants another entry of a step already passed (or being
    asked); the kind, or None. Only while a selection of this search exists."""
    if not selection_is_current(context):
        return None
    core = tuple(w for w in normalize(text).split() if w not in _CHANGE_FILLERS)
    for kind, phrases in _CHANGE.items():
        if core in phrases:
            selection = context.provider_selection
            if kind != "branch" and selection.booking_type != "doctor":
                return None                           # a laboratory has no doctor, and its tests are asked as 3D questions
            return kind
    return None


def restart_at(selection: ProviderSelection, kind: str) -> ProviderSelection:
    """The selection with the step ``kind`` (and every later one) cleared, so its list is shown again."""
    if kind == "doctor":
        update = {"doctor_id": None, "doctor_source": None, "service_ids": (), "service_source": None, "branch_id": None, "branch_source": None}
    elif kind == "service" and selection.booking_type == "doctor":
        update = {"service_ids": (), "service_source": None, "branch_id": None, "branch_source": None}
    else:
        update = {"branch_id": None, "branch_source": None}
    return ProviderSelection.model_validate({**selection.model_dump(), **update})


def every_service(selection: ProviderSelection) -> list[ChoiceEntry]:
    """For "خدمة تانية": every service of the chosen doctor (no automatic choice)."""
    return doctor_services(selection, selection.doctor_id) if selection.doctor_id is not None else list(selection.services)


def selection_payload(selection: ProviderSelection | None) -> dict[str, Any] | None:
    """The selection as the response shows it: ids and the catalog names only (no price, time or availability)."""
    if selection is None:
        return None
    doctor = _entry(selection.doctors, selection.doctor_id)
    branch = _entry(selection.branches, selection.branch_id)
    return {
        "provider_id": str(selection.provider_id),
        "booking_type": selection.booking_type,
        "doctor": doctor.model_dump(mode="json") if doctor else None,
        "services": [e.model_dump(mode="json") for e in (_entry(selection.services, s) for s in selection.service_ids) if e],
        "service_source": selection.service_source,
        "branch": branch.model_dump(mode="json") if branch else None,
        "branch_source": selection.branch_source,
        "complete": selection.complete,
    }


def choices_payload(shown: DisplayedChoices | None) -> list[dict[str, Any]]:
    if shown is None:
        return []
    return [{"shown_number": n, **e.model_dump(mode="json")} for n, e in enumerate(shown.entries, start=1)]
