"""Replies for Global discovery that name the search constraints (Phase 1, Global AI).

Install as  agent\\medmind\\global_discovery_replies.py.

These are the SAFE FALLBACK replies (used when the reply generator is off or failed; see global_reply_generator.py). They address the
patient without assuming a gender (slash forms such as تحب/ي).

Pure functions: no model, no tool, no state. Everything they say comes from the filters the patient set and from counts that real
searches returned; nothing is invented. A "no results" reply names the constraints that were applied and, when relaxed searches were
run (GlobalDiscoveryResult.relaxed_matches: how many results exist with ONE constraint removed), says which constraint is the
one that excluded them and how to relax it.
"""
from __future__ import annotations

import re

from typing import Any, Iterable, Mapping

# type -> (arabic noun, arabic adjective ending: "ة" for feminine nouns, "" for masculine, english noun)
_TYPES = {
    "clinic": ("عيادة", "ة", "clinic"),
    "hospital": ("مستشفى", "", "hospital"),
    "medical_center": ("مركز طبي", "", "medical center"),
    "diagnostic_lab": ("معمل تحاليل", "", "laboratory"),
}
ALL_TYPES = frozenset(_TYPES)

_SECTOR_AR = {"public": "حكومي", "private": "خاص"}
_SECTOR_EN = {"public": "public", "private": "private"}


def _is_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text or "")


def language_of(message: str) -> str:
    return "ar" if _is_arabic(message) else "en"


# ------------------------------------------------------------------------------------------------ describing a search
def describe_providers(
    language: str,
    *,
    org_types: Iterable[str] = (),
    sector_type: str | None = None,
    location: str | None = None,
    service_query: str | None = None,
) -> str:
    types = [t for t in org_types if t in _TYPES]
    single = types[0] if len(set(types)) == 1 else None

    if language == "ar":
        noun, feminine = ("مؤسسة صحية", "ة") if single is None else (_TYPES[single][0], _TYPES[single][1])
        text = noun
        if sector_type in _SECTOR_AR:
            adjective = _SECTOR_AR[sector_type]
            text += " " + (adjective + "ة" if feminine else adjective)
        if service_query:
            text += f" {'بتقدم' if feminine else 'بيقدم'} «{service_query}»"      # p111: «معمل … بيقدم», «عيادة … بتقدم»
        if location:
            text += f" في {location}"
        return text

    noun = "healthcare provider" if single is None else _TYPES[single][2]
    text = f"{_SECTOR_EN[sector_type]} {noun}" if sector_type in _SECTOR_EN else noun
    if service_query:
        text += f" offering \"{service_query}\""
    if location:
        text += f" in {location}"
    return text


_KIND_AR = {"hospital": "مستشفى", "clinic": "عيادة", "medical_center": "مركز طبي"}
_KIND_EN = {"hospital": "a hospital", "clinic": "a clinic", "medical_center": "a medical center"}


def describe_doctors(
    language: str,
    *,
    specialty: str | None = None,
    doctor_name: str | None = None,
    service_query: str | None = None,
    sector_type: str | None = None,
    location: str | None = None,
    provider_name: str | None = None,
    place_kinds: tuple[str, ...] = (),
) -> str:
    # Stage 3C: inside a chosen provider its official name says where; its sector and area are already part of it
    if provider_name:
        sector_type = location = None
        place_kinds = ()
    # Folder 07B-2: the kinds of place the patient restricted the search to ("a general practitioner at a hospital")
    kinds_ar = [_KIND_AR[k] for k in place_kinds if k in _KIND_AR]
    kinds_en = [_KIND_EN[k] for k in place_kinds if k in _KIND_EN]
    if language == "ar":
        text = "دكتور"
        if specialty:
            text += f" {specialty}"
        if doctor_name:
            text += f" باسم {doctor_name}"
        if service_query:
            text += f" لخدمة «{service_query}»"
        if kinds_ar:
            text += " في " + " أو ".join(kinds_ar)
        if sector_type in _SECTOR_AR:
            text += f" في القطاع ال{_SECTOR_AR[sector_type]}"
        if location:
            text += f" في {location}"
        if provider_name:
            text += f" في {provider_name}"
        return text

    text = f"{specialty} doctor" if specialty else "doctor"
    if doctor_name:
        text += f" named {doctor_name}"
    if service_query:
        text += f" for \"{service_query}\""
    if kinds_en:
        text += " at " + " or ".join(kinds_en)
    if sector_type in _SECTOR_EN:
        text += f" in the {_SECTOR_EN[sector_type]} sector"
    if location:
        text += f" in {location}"
    if provider_name:
        text += f" at {provider_name}"
    return text


# ------------------------------------------------------------------------------------------------ no results
_HINT_AR = {
    "provider": "في أماكن تانية فيه {n}",                       # Stage 3C: the same search without the chosen place
    "location": "في مناطق تانية فيه {n}",
    "sector_type": "وحكومي وخاص مع بعض فيه {n}",
    "service_query": "من غير خدمة محددة فيه {n}",
    "specialty": "في تخصصات تانية فيه {n}",
    "doctor_name": "مع دكاترة تانيين فيه {n}",
}
_HINT_EN = {
    "provider": "at other places there {are} {n}",
    "location": "in other areas there {are} {n}",
    "sector_type": "public and private together there {are} {n}",
    "service_query": "without the service there {are} {n}",
    "specialty": "in other specialties there {are} {n}",
    "doctor_name": "with other doctors there {are} {n}",
}
_SUGGEST_AR = {
    "provider": "الأماكن التانية",
    "location": "المناطق التانية",
    "sector_type": "الحكومي والخاص",
    "service_query": "الدكاترة من غير خدمة محددة",
    "specialty": "التخصصات التانية",
    "doctor_name": "الدكاترة التانيين",
}
_SUGGEST_EN = {
    "provider": "the other places",
    "location": "the other areas",
    "sector_type": "both public and private",
    "service_query": "doctors without a set service",
    "specialty": "the other specialties",
    "doctor_name": "the other doctors",
}
_ORDER = ("provider", "location", "sector_type", "service_query", "specialty", "doctor_name")


def widening(relaxed: Mapping[str, int] | None) -> list[str]:
    """The conditions whose removal finds something, the first one is the one offered."""
    return [k for k in _ORDER if int((relaxed or {}).get(k, 0) or 0) > 0]


def no_results_reply(language: str, described: str, relaxed: Mapping[str, int] | None = None) -> str:
    """``relaxed``: constraint name -> how many results exist when ONLY that constraint is removed (from real searches)."""
    relaxed = {k: int(v) for k, v in (relaxed or {}).items() if k in _ORDER}
    helpful = widening(relaxed)[:1]                      # one offer, answered with a plain yes

    if language == "ar":
        text = f"للأسف مفيش {described} دلوقتي."
        if helpful:
            hints = "، ".join(_HINT_AR[k].format(n=relaxed[k]) for k in helpful)
            suggestions = " أو ".join(_SUGGEST_AR[k] for k in helpful)
            return f"{text} {hints}. نشوف {suggestions}؟"
        if relaxed:
            return f"{text} نشوف حاجة تانية؟"
        return f"{text} نشوف حاجة تانية؟"

    text = f"I couldn't find a {described} right now."
    if helpful:
        hints = "; ".join(
            _HINT_EN[k].format(n=relaxed[k], are="is" if relaxed[k] == 1 else "are") for k in helpful
        )
        suggestions = " or ".join(_SUGGEST_EN[k] for k in helpful)
        return f"{text} {hints[0].upper() + hints[1:]}. Shall we look at {suggestions}?"
    if relaxed:
        return f"{text} Shall we look for something else?"
    return f"{text} Shall we look for something else?"


# ------------------------------------------------------------------------------------------------ found
# noun -> (feminine, dual, plural of 3..10); a sector adjective after it agrees (non-human plurals take the feminine singular)
_COUNTED_AR = (
    ("مؤسسة صحية", True, "مؤسستين صحيتين", "مؤسسات صحية"),
    ("معمل تحاليل", False, "معملين تحاليل", "معامل تحاليل"),
    ("مركز طبي", False, "مركزين طبيين", "مراكز طبية"),
    ("مستشفى", False, "مستشفيين", "مستشفيات"),
    ("عيادة", True, "عيادتين", "عيادات"),
)
_COUNTED_EN = (("healthcare provider", "healthcare providers"), ("laboratory", "laboratories"), ("medical center", "medical centers"),
               ("hospital", "hospitals"), ("clinic", "clinics"))


def counted_ar(n: int, described: str) -> str:
    """'مستشفى خاص واحد في القاهرة', 'عيادتين خاصتين', '6 مؤسسات صحية في القاهرة', '11 مستشفى'; unknown nouns: 'n <described>'."""
    for noun, feminine, dual, plural in _COUNTED_AR:
        if described == noun or described.startswith(noun + " "):
            rest = described[len(noun):]
            adjective = ""
            for stem in ("حكومي", "خاص"):
                for form in (stem + "ة", stem):
                    if rest == " " + form or rest.startswith(" " + form + " "):
                        adjective, rest = stem, rest[len(form) + 1:]
                        break
                if adjective:
                    break
            if n == 1:
                said = noun + (" " + adjective + ("ة" if feminine else "") if adjective else "") + (" واحدة" if feminine else " واحد")
            elif n == 2:
                said = dual + (" " + adjective + ("تين" if feminine else "ين") if adjective else "")
            elif n <= 10:
                said = f"{n} {plural}" + (" " + adjective + "ة" if adjective else "")
            else:
                return f"{n} {described}"
            # p111: the verb agrees with the counted noun: «معمل واحد بيقدم», «عيادة واحدة بتقدم», two -> «بيقدموا», 3 to 10 -> «بتقدم»
            verb = ("بتقدم" if feminine else "بيقدم") if n == 1 else "بيقدموا" if n == 2 else "بتقدم"
            rest = re.sub(r"^ (?:بيقدم|بتقدم) «", f" {verb} «", rest)
            return said + rest
    return f"{n} {described}"


def counted_en(n: int, described: str) -> str:
    if n != 1:
        for noun, plural in _COUNTED_EN:
            at = described.find(noun)
            if at >= 0 and (at + len(noun) == len(described) or described[at + len(noun)] == " "):
                return f"{n} {described[:at]}{plural}{described[at + len(noun):]}"
    return f"{n} {described}"


def providers_found_reply(
    language: str,
    providers: list[Mapping[str, Any]],
    described: str,
    *,
    incomplete: bool = False,
    closing: str | None = None,
    rest: bool = False,
) -> str:
    """
    p33: the providers are a NUMBERED list (server-controlled numbering, the same lines as selection_list): the official name (the
    Arabic one in Arabic when the provider has one, never translated) with its verified type and sector; then how many are not listed.
    """
    from medmind.engine.discovery.replies.doctor import provider_lines

    listing = "\n".join(provider_lines(language, providers))
    if closing and len(providers) == 1:                                    # one laboratory: not "which one"
        closing = "نكمل هناك؟" if language == "ar" else "Shall we continue there?"
    if language == "ar":
        head = "والباقي:" if rest else f"عندنا {counted_ar(len(providers), described)}:"
        text = f"{head}\n{listing}\n" + (closing or ("نكمل هناك؟" if len(providers) == 1 else "أنهي مكان يناسب حضرتك؟"))
        if incomplete:
            text += " وممكن يكون فيه أماكن تانية مش ظاهرة هنا."
        return text
    head = "The rest:" if rest else f"We have {counted_en(len(providers), described)}:"
    text = f"{head}\n{listing}\n" + (closing or ("Shall we continue there?" if len(providers) == 1 else "Which place suits you?"))
    if incomplete:
        text += " There may be more places than shown here."
    return text


def lab_list_closing(language: str) -> str:
    """A lab list never claims appointment times: they have not been checked."""
    return (
        "أنهي معمل يناسب حضرتك؟" if language == "ar" else "Which laboratory suits you?"
    )
