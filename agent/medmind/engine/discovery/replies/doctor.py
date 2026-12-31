"""
Global AI Search, Stage 2: the patient-facing words for a doctor search with provider summaries.

Pure functions, no I/O. Used by the deterministic reply (when the model is off, fails, or is rejected) and by the model's tokens, so both
say dates, times, place types and counts the same way.

Every value comes from structured results (medmind.engine.discovery.search.summary). Nothing here is guessed from earlier conversation text:
  * the language is the script of the patient's message (Arabic letters, or Egyptian Arabic in Latin letters = "ar"); a message without
    letters (a date, a number) keeps the language of the patient's previous message;
  * the providers with an opening on the requested day come first; providers whose first opening is on a later day are listed separately,
    WITH that day, and never as open on the requested day; "not verified" is never presented as an opening; "none found" is said only
    for the days that were actually searched;
  * the provider type comes from the public provider list; an unknown type is not named.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

_ARABIC = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")

# Egyptian Arabic written in Latin letters ("3ayez doctor bokra"): Arabic-number letters inside a word, or common Egyptian words.
_FRANCO_DIGIT = re.compile(r"(?i)\b[a-z]*[2378][a-z]+\b|\b[a-z]+[2378][a-z]*\b")
_FRANCO_WORDS = re.compile(
    r"(?i)\b(?:3ayez|3awez|3ayza|3awza|ana|enta|enty|bokra|bokrah|el?nharda|ennaharda|emta|ezay|feen|fein|fen|keda|kda|mesh|msh|"
    r"lazem|momken|mmkn|doktor|dakhtor|dktor|ya3ny|kwayes|mashy|tamam|sa7|la2|aywa|3ashan|3shan|delwa2ty|bas|"
    # 07C-3: more Egyptian words written in Latin letters (none of them an English word)
    r"el|bukra|naharda|elnaharda|inta|inty|ezayak|ezayek|izay|shokran|shukran|lessa|lsa|kaman|yalla|tayeb|tyb|khalas|aiwa|ayoh|"
    r"mashi|tmam|akid|akeed|leeh|emta|imta|feeh|fih|mafish|mafeesh|sa3a|sa3et|ma3ad|mi3ad|el?sob7|sobh|el?dohr|dohr|zohr|"
    r"3asr|maghrib|bel?leil|leil|ba3d|a7gez|7agz|e7gez|alghi|elghi|alghy|elghy|ghayar|aghayar|3ndi|3andi|3ndk|3andak|"
    r"khaliha|khalih|khaleeha|khalliha|khaleha|yeb2a|teb2a)\b"                       # 07C-3 final: "khaliha online" is Arabic
)
# Component 4: one of these is enough ("momken doctor asnan"): a request, question or day word, or a kind of care or place, that nobody
# writes in an English sentence. ("ok tamam", "thanks, yalla bye" are not here: those words are said in English conversations too.)
_FRANCO_SURE = re.compile(
    r"(?i)\b(?:3ayez|3awez|3ayza|3awza|momken|mmkn|mumkin|doktora?|dakhtor|dktora?|emta|ezay|izay|keda|lazem|ya3ny|3ashan|3shan|delwa2ty|"
    r"mafish|mafeesh|bokra|bokrah|bukra|el?naharda|ennaharda|sa3a|ma3ad|mi3ad|mawa3id|el?sob7|a7gez|e7gez|7agz|ba3d|"
    r"asnan|3oyoun|3eyoon|3yoon|galdeya|gldya|batna|batneya|atfal|nesa|3azm|3ezam|3edam|kashf|esteshara|ta7leel|ta7lil|ta7alil|ashe3a|"
    r"dakatra|dakatret|dkatra|dkatret|mostashfayat|3eyadat|ma3amel|meen|sonar|ta7alil|"
    r"mostashfa|mustashfa|3eyada|3iyada|ma3mal|markaz|t5asos|takhasos)\b")

_MONTHS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
_MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_DAYS_AR = ("الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الحد")
_DAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

# Place types, with the sector adjective that agrees with each noun.
_TYPE_AR = {
    "hospital": ("مستشفى", {"public": "حكومي", "private": "خاص"}),
    "clinic": ("عيادة", {"public": "حكومية", "private": "خاصة"}),
    "medical_center": ("مركز طبي", {"public": "حكومي", "private": "خاص"}),
    "diagnostic_lab": ("معمل تحاليل", {"public": "حكومي", "private": "خاص"}),
}
_TYPE_EN = {"hospital": "hospital", "clinic": "clinic", "medical_center": "medical center", "diagnostic_lab": "laboratory"}


# ------------------------------------------------------------------------------------------------ language
def message_language(message: str) -> str | None:
    """"ar", "en", or None when the message has no letters at all (a date, a number, an emoji)."""
    text = message or ""

    if _ARABIC.search(text):
        return "ar"

    if not _LATIN.search(text):
        return None

    return "ar" if _is_franco(text) else "en"


def _is_franco(text: str) -> bool:
    return bool(_FRANCO_DIGIT.search(text) or _FRANCO_SURE.search(text)) or len(_FRANCO_WORDS.findall(text)) >= 2


def conversation_language(message: str, established: str | None = None, *, history: Sequence[Mapping[str, str]] | None = None,
                          names: Sequence[str] = ()) -> str:
    """
    P1-D: THE language decision of the Global AI chat (every reply of the router and the reply writer uses it; decide_language,
    choice_language and the reply writer's fallback are this function):

      * Arabic letters (also mixed with English) or Egyptian Arabic in Latin letters (Franco) -> "ar";
      * two English words or more -> "en" (the patient switched or writes English);
      * anything else - one word ("ok", "yes"), a number, a date, a time, a list number - keeps the conversation's language;
      * ``names``: the words of a name the patient picked from a list (a doctor's English name in an Arabic conversation): a
        message made only of those (and digits) keeps the conversation's language;
      * ``history`` (when the session has no language yet): the conversation's language is decided from the patient's earlier
        messages by these same rules;
      * Arabic when nothing is known yet.
    """
    if established not in ("ar", "en") and history:
        for item in history:
            if item.get("role") == "user":
                established = _decided(str(item.get("content", "")), established)
    if names and established in ("ar", "en"):
        from medmind.engine.discovery.choice.identity import FILLERS, normalize

        known = {w for name in names for w in normalize(name).split()}
        words = [w for w in normalize(message).split() if w not in FILLERS]
        if words and all(w in known or w.isdigit() for w in words):
            return established
    return _decided(message, established)


def decide_language(message: str, established: str | None = None) -> str:
    """The language of the conversation after this message (P1-D: conversation_language decides it)."""
    return conversation_language(message, established)


def _decided(message: str, established: str | None = None) -> str:
    """
    The language of the conversation after this message (p30), kept in the session: Arabic letters (also mixed with English) or
    Egyptian Arabic in Latin letters -> "ar"; two English words or more -> "en" (the patient switched or writes English); anything else
    (a date, a number, "ok", one word) keeps the established language. Arabic when nothing is known yet.
    """
    text = message or ""

    if _ARABIC.search(text):
        return "ar"

    # D5: a booking reference or an e-mail address is data, not a change of language
    text = re.sub(r"(?i)\bAPT-\d{6}-[0-9A-Z]+|\S+@\S+", " ", text)

    if _is_franco(text):
        return "ar"

    # 07C-3: ONE Franco word with at most one English word ("ok tamam", "yes aywa") is not a switch to English: the language is kept
    english = [w for w in re.findall(r"[A-Za-z]{2,}", text) if not _FRANCO_WORDS.fullmatch(w)]
    if _FRANCO_WORDS.search(text) and len(english) <= 1:
        return established if established in ("ar", "en") else "ar"

    if len(re.findall(r"[A-Za-z]{2,}", text)) >= 2:
        return "en"

    if established in ("ar", "en"):
        return established

    return message_language(text) or "ar"


def reply_language(message: str, history: Sequence[Mapping[str, str]] = ()) -> str:
    """The language to answer in: this message's, or (when it has no letters) the patient's previous message's; Arabic by default."""
    found = message_language(message)

    if found:
        return found

    for item in reversed(list(history or ())):
        if item.get("role") == "user":
            found = message_language(str(item.get("content", "")))
            if found:
                return found

    return "ar"


# ------------------------------------------------------------------------------------------------ dates, times, counts
def say_date(value: str | date | None, language: str) -> str:
    """'الثلاثاء 17 نوفمبر' / 'Tuesday 17 November'. An unreadable value gives an empty string (a token with no value is refused)."""
    if value is None or value == "":
        return ""

    try:
        day = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    except ValueError:
        return ""

    if language == "ar":
        return f"{_DAYS_AR[day.weekday()]} {day.day} {_MONTHS_AR[day.month - 1]}"

    return f"{_DAYS_EN[day.weekday()]} {day.day} {_MONTHS_EN[day.month - 1]}"


def say_time(value: str | None, language: str) -> str:
    """'9 الصبح' / '9:30 الصبح' / '2 الضهر' / '7 بالليل';  '9:00 AM'. An unreadable value gives an empty string."""
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", str(value or "").strip())

    if not match:
        return ""

    hour, minute = int(match.group(1)), int(match.group(2))

    if hour > 23 or minute > 59:
        return ""

    twelve = hour % 12 or 12

    if language != "ar":
        return f"{twelve}:{minute:02d} {'AM' if hour < 12 else 'PM'}"

    part = "الصبح" if hour < 12 else "الضهر" if hour < 15 else "العصر" if hour < 18 else "بالليل"
    clock = f"{twelve}" if minute == 0 else f"{twelve}:{minute:02d}"

    return f"{clock} {part}"


def count_ar(n: int, one: str, two: str, few: str, many: str) -> str:
    """Egyptian count phrases: 'مكان واحد', 'مكانين', '3 أماكن', '11 مكان'."""
    if n == 1:
        return f"{one} واحد" if not one.endswith("ة") else f"{one} واحدة"
    if n == 2:
        return two
    if 3 <= n <= 10:
        return f"{n} {few}"
    return f"{n} {many}"


def place_kind(org_type: str | None, sector: str | None, language: str) -> str:
    """'مستشفى خاص', 'مركز طبي حكومي', 'private hospital'; '' when the type is unknown (an unknown type is never named)."""
    if language == "ar":
        if org_type not in _TYPE_AR:
            return ""
        noun, adjectives = _TYPE_AR[org_type]
        return f"{noun} {adjectives[sector]}" if sector in adjectives else noun

    if org_type not in _TYPE_EN:
        return ""

    return f"{sector} {_TYPE_EN[org_type]}" if sector in ("public", "private") else _TYPE_EN[org_type]


# ------------------------------------------------------------------------------------------------ the provider-first reply
def display_name(entry: Mapping[str, Any], language: str) -> str:
    """
    The name the patient reads: the provider's own Arabic name in an Arabic conversation when it has one, otherwise its official name.
    Never translated or generated; the identity stays the provider_id.
    """
    arabic = entry.get("provider_name_ar") if "provider_name_ar" in entry else entry.get("name_ar")
    if language == "ar" and isinstance(arabic, str) and arabic.strip():
        return " ".join(arabic.split())
    return " ".join(str(entry.get("provider_name") or entry.get("name") or "").split())


def _named(entry: Mapping[str, Any], language: str) -> str:
    kind = place_kind(entry.get("org_type"), entry.get("sector_type"), language)
    name = display_name(entry, language)
    return f"{name} ({kind})" if kind else name


def _joined(items: Sequence[str], language: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    if language == "ar":
        return "، ".join(items[:-1]) + " و" + items[-1]
    return ", ".join(items[:-1]) + " and " + items[-1]


# ------------------------------------------------------------------------------------------------ p33: the server's numbered list
MAX_LISTED = 5                       # places with their times
CATALOG_LISTED = 10                  # places by name only; "الباقي" shows the next ones

# p33b: "how many more" with the noun AND its adjective agreeing (live: "مكان واحد تانيين مش ظاهرين" for one place)
_MORE_AR = {
    "unlisted": ("مش ظاهر هنا", "مش ظاهرين هنا", "مش ظاهرة هنا"),
    "same_day": ("فيه مواعيد نفس اليوم", "فيهم مواعيد نفس اليوم", "فيها مواعيد نفس اليوم"),
    "later": ("مواعيده في أيام تانية", "مواعيدهم في أيام تانية", "مواعيدها في أيام تانية"),
}


def said_conditions(criteria: Any, language: str) -> str:
    """The visit online and the hours asked for, said with the day: a condition of an earlier message is never applied silently."""
    online, hours = getattr(criteria, "consultation_mode", None) == "online", getattr(criteria, "time_constraint", None) is not None
    if language == "ar":
        return (" أونلاين" if online else "") + (" في الوقت المطلوب" if hours else "")
    return (" online" if online else "") + (" at the time asked for" if hours else "")


def later_places_ar(n: int) -> str:
    """'مكان كمان في يوم تاني', 'مكانين كمان في أيام تانية', '3 أماكن كمان في أيام تانية'."""
    if n == 1:
        return "مكان كمان في يوم تاني"
    if n == 2:
        return "مكانين كمان في أيام تانية"
    return f"{n} {'أماكن' if n <= 10 else 'مكان'} كمان في أيام تانية"


_REST_AR = "، وممكن نعرضهم بكلمة «الباقي»"


def more_places_ar(n: int, kind: str) -> str:
    one, two, many = _MORE_AR[kind]
    if kind == "unlisted":
        return f"وفيه كمان {count_ar(n, 'مكان', 'مكانين', 'أماكن', 'مكان')}، وممكن نعرضهم بكلمة «الباقي»."
    if n == 1:
        return f"وفيه كمان مكان تاني {one}{_REST_AR.replace('نعرضهم', 'نعرضه')}."
    if n == 2:
        return f"وفيه كمان مكانين تانيين {two}{_REST_AR}."
    if n <= 10:
        return f"وفيه كمان {n} أماكن تانية {many}{_REST_AR}."
    return f"وفيه كمان {n} مكان تاني {two}{_REST_AR}."


def _on_day_line(number: int, row: Mapping[str, Any], language: str) -> str:
    time_ = say_time(row["nearest"].get("time"), language)
    if language == "ar":
        return f"{number}. {_named(row, language)} — {_free_doctors(row, language)}أول ميعاد الساعة {time_}."
    return f"{number}. {_named(row, language)} — {_free_doctors(row, language)}first appointment at {time_}."


def _free_doctors(row: Mapping[str, Any], language: str) -> str:
    """The doctors with a free time there that day, named when they are one or two ("free_doctors": ``with_free_doctors``)."""
    names = [n for n in row.get("free_doctors") or () if n]
    if not 1 <= len(names) <= 2:
        return ""
    return (" و".join(names) + "، ") if language == "ar" else (" and ".join(names) + ", ")


def with_free_doctors(summaries: Sequence[Mapping[str, Any]], doctors: Sequence[Mapping[str, Any]], language: str) -> list[dict[str, Any]]:
    """Each place with the names of ITS doctors that have a verified free time on the day asked for (``doctors``: search/bookable.py)."""
    key = "doctor_name_ar" if language == "ar" else "doctor_name_en"
    found: dict[str, dict[str, str]] = {}
    for doctor in doctors:
        name = doctor.get(key) or doctor.get("doctor_name_en")
        found.setdefault(str(doctor.get("provider_id")), {}).setdefault(str(doctor.get("doctor_id")), str(name or ""))
    return [{**row, "free_doctors": list(found.get(str(row.get("provider_id")), {}).values())} for row in summaries]


def _later_line(number: int, row: Mapping[str, Any], language: str, day: str) -> str:
    nearest = row["nearest"]
    when, clock = say_date(nearest.get("date"), language), say_time(nearest.get("time"), language)
    if language == "ar":
        return (
            f"{number}. {_named(row, language)}، أقرب ميعاد متاح فيه يوم {when} الساعة {clock}."
            if nearest.get("certain") else
            f"{number}. {_named(row, language)}، فيه ميعاد متاح يوم {when} الساعة {clock}."
        )
    return (
        f"{number}. {_named(row, language)} has {'its first' if nearest.get('certain') else 'an'} appointment on {when} at {clock}."
    )


def _places_by_scope(summaries: Sequence[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    rows = [row for row in summaries if isinstance(row, Mapping) and isinstance(row.get("nearest"), Mapping)]
    return (
        [row for row in rows if row["nearest"].get("scope") == "requested_date"],
        [row for row in rows if row["nearest"].get("scope") == "later_date"],
    )


def _named_providers(providers: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [p for p in providers if isinstance(p, Mapping) and str(p.get("name") or "").strip()]


def provider_lines(language: str, providers: Sequence[Mapping[str, Any]], max_listed: int = CATALOG_LISTED) -> list[str]:
    """'1. <official name> (<type and sector>)' for the first providers of a provider or lab search, then how many are not listed."""
    named = _named_providers(providers)
    shown = named[:max_listed]
    lines = [f"{number}. {_named(row, language)}" for number, row in enumerate(shown, start=1)]
    extra = len(named) - len(shown)
    if extra > 0:
        lines.append(
            more_places_ar(extra, "unlisted") if language == "ar"
            else f"{extra} more: just say \"more\"."
        )
    return lines


def selection_ids(response: Mapping[str, Any], max_listed: int = MAX_LISTED) -> list[str]:
    """
    The provider_ids of the numbered list the server shows for this turn's VERIFIED results, in number order (1, 2, ...):
    for a doctor search the places with an opening (on the requested day, then on a later day); for a provider or lab search the
    providers. Empty when nothing can be chosen. Never anything from the model.
    """
    summaries = response.get("provider_summaries") or []
    on_day, later = _places_by_scope(summaries)
    if on_day or later:
        return [str(row.get("provider_id")) for row in on_day[:max_listed] + later[:max_listed]]
    if summaries:
        return []
    return [str(row.get("id")) for row in _named_providers(response.get("providers") or [])[:CATALOG_LISTED if max_listed == MAX_LISTED else max_listed]]


def selection_list(
    *,
    language: str,
    response: Mapping[str, Any],
    target_date: str | date | None = None,
    max_listed: int = MAX_LISTED,
) -> tuple[list[str], list[str]]:
    """
    (lines, provider_ids): the numbered list the server attaches to a reply, built only from verified results, in the order of
    selection_ids. The same lines as the deterministic replies, so a number means the same provider whichever reply was used.
    """
    ids = selection_ids(response, max_listed)
    if not ids:
        return [], []
    summaries = response.get("provider_summaries") or []
    on_day, later = _places_by_scope(summaries)
    if on_day or later:
        day = say_date(target_date, language)
        lines = [_on_day_line(n, row, language) for n, row in enumerate(on_day[:max_listed], start=1)]
        extra = len(on_day) - len(on_day[:max_listed])
        if extra > 0:
            lines.append(more_places_ar(extra, "same_day") if language == "ar"
                         else f"{extra} more place{'s' if extra != 1 else ''} also {'have' if extra != 1 else 'has'} appointments that day.")
        start = len(on_day[:max_listed])
        lines += [_later_line(start + n, row, language, day) for n, row in enumerate(later[:max_listed], start=1)]
        extra_later = len(later) - len(later[:max_listed])
        if extra_later > 0:
            lines.append(more_places_ar(extra_later, "later") if language == "ar"
                         else f"{extra_later} more place{'s' if extra_later != 1 else ''} {'have' if extra_later != 1 else 'has'} openings on other days.")
        return lines, ids
    return provider_lines(language, response.get("providers") or [], CATALOG_LISTED if max_listed == MAX_LISTED else max_listed), ids


# ------------------------------------------------------------------------------------------------ Stage 3C: choosing from the list
def _entry_named(entry: Any, language: str) -> str:
    row = entry.model_dump(mode="json") if hasattr(entry, "model_dump") else dict(entry)
    return _named(row, language)


def selection_confirmation(entry: Any, language: str) -> str:
    name = display_name(entry if isinstance(entry, Mapping) else entry.model_dump(mode="json"), language)
    return f"تمام، {name}." if language == "ar" else f"Okay, {name}."


def selection_next_question(entry: Any, language: str) -> str:
    """After a choice from a provider or lab list: what is needed there (nothing is searched or booked yet)."""
    if getattr(entry, "org_type", None) == "diagnostic_lab":
        return "التحليل المطلوب إيه؟" if language == "ar" else "Which test is needed?"
    return "محتاجين أنهي تخصص أو خدمة هناك؟" if language == "ar" else "Which specialty or service is needed there?"


def selection_left(language: str, other_than: str | None = None) -> str:
    """The patient no longer wants the chosen place. p103: «مكان تاني» names the place left ("other places than X"); «أي مكان» is
    every place again."""
    if other_than:
        return f"تمام، نشوف أماكن غير {other_than}." if language == "ar" else f"Okay, let's look at places other than {other_than}."
    return "تمام، هندوّر في كل الأماكن." if language == "ar" else "Okay, I'll search every place."


def selection_after_leaving(booking_type: str | None, language: str) -> str:
    if booking_type == "lab":
        return "التحليل المطلوب إيه؟" if language == "ar" else "Which test is needed?"
    return ("محتاجين دكتور في تخصص إيه، أو خدمة معينة؟" if language == "ar"
            else "Which specialty or service is needed?")


def selection_clarification(kind: str, language: str, *, candidates: Sequence[Any] = (), position: int | None = None,
                            size: int = 0, entry: Any = None) -> str:
    """A natural question when the choice cannot be made safely. Every name and number comes from the list the patient saw."""
    ar = language == "ar"
    if kind == "ambiguous":
        lines = [f"{getattr(e, 'shown_number', None) or getattr(e, 'position', '')}. {_entry_named(e, language)}" for e in candidates]
        return ("تقصد أنهي مكان فيهم؟\n" if ar else "Which one do you mean?\n") + "\n".join(lines)
    if kind == "out_of_range":
        return (f"مفيش رقم {position} في القايمة؛ الأرقام من 1 لـ {size}. أنهي رقم يناسب حضرتك؟" if ar
                else f"There is no number {position} in the list; the numbers go from 1 to {size}. Which number suits you?")
    if kind == "no_list":
        return ("مفيش قايمة أماكن دلوقتي نختار منها. ندوّر على دكتور ولا مستشفى ولا معمل؟" if ar
                else "There is no list to choose from right now. Are we looking for a doctor, a hospital or a laboratory?")
    if kind == "help":
        # P1-C: unsure / "you choose" at a list of places: nothing is chosen for the patient
        return (f"ولا يهمك، براحة خالص. رقم المكان من القايمة يكفي (من 1 لـ {size}). أنهي مكان يناسب حضرتك؟"
                if ar else f"No problem, take your time. You can choose a place by its number in the list above (1 to {size}). "
                "Which place suits you?")
    if kind == "stale":
        return ("القايمة دي كانت قبل آخر تغيير في البحث. نعيد البحث بالشروط الحالية الأول، وبعدها نختار؟" if ar
                else "That list was shown before the last change to the search. Shall we search again with the current conditions first?")
    if kind == "wrong_type":
        return (f"{_entry_named(entry, language)} مش مناسب للبحث ده. نختار رقم تاني من القايمة؟" if ar
                else f"{_entry_named(entry, language)} does not fit this search. Shall we pick another number from the list?")
    return (f"المكان ده مش موجود في القايمة اللي قدامك. نختار برقمه من 1 لـ {size}؟" if ar
            else f"That place is not in the list shown. Shall we pick it by its number, from 1 to {size}?")


def provider_first_reply(
    *,
    language: str,
    summaries: Sequence[Mapping[str, Any]],
    target_date: str | date | None,
    doctors_incomplete: bool = False,
    availability_incomplete: bool = False,
    max_listed: int = 5,
    other_hours: bool = False,
    conditions: str = "",
) -> str | None:
    """
    The server's answer of a doctor search over every place: the places with a free time on the day asked for, numbered. Only when there is
    none: the places whose first free time is on a later day, said to be so. None when nothing verified can be shown this way.
    ``other_hours``: the places have times that day, outside the hours asked for.
    """
    on_day, later = _places_by_scope(summaries)
    if not (on_day or later):
        return None
    arabic, day = language == "ar", say_date(target_date, language) + conditions
    lines: list[str] = []
    if on_day and other_hours:
        lines.append(f"للأسف مفيش مواعيد متاحة في الوقت ده يوم {day}. المتاح في نفس اليوم:" if arabic
                     else f"Unfortunately there are no appointments at that time on {day}. On the same day there is:")
    elif on_day:
        lines.append((f"المتاح يوم {day} في {count_ar(len(on_day), 'مكان', 'مكانين', 'أماكن', 'مكان')}:" if arabic
                      else f"There are appointments on {day} at {len(on_day)} places:") if len(on_day) > 1 else
                     f"المتاح يوم {day}:" if arabic else f"Available on {day}:")
    if on_day:
        lines += [_on_day_line(number, row, language) for number, row in enumerate(on_day[:max_listed], start=1)]
        extra = len(on_day) - max_listed
        if extra > 0:
            lines.append(more_places_ar(extra, "same_day") if arabic
                         else f"{extra} more place{'s' if extra != 1 else ''} also {'have' if extra != 1 else 'has'} appointments that day.")
    else:
        lines.append(f"للأسف مفيش مواعيد متاحة يوم {day}. أقرب المواعيد في أيام تانية:" if arabic
                     else f"Unfortunately there are no appointments on {day}. The nearest ones on other days:")
        lines += [_later_line(number, row, language, day) for number, row in enumerate(later[:max_listed], start=1)]
        extra = len(later) - max_listed
        if extra > 0:
            lines.append(more_places_ar(extra, "later") if arabic
                         else f"{extra} more place{'s' if extra != 1 else ''} {'have' if extra != 1 else 'has'} openings on other days.")
    if availability_incomplete:
        lines.append("وفيه مواعيد تانية مقدرتش أراجعها دلوقتي." if arabic else "I couldn't check some other appointments just now.")
    elif doctors_incomplete:
        lines.append("وممكن يكون فيه أماكن تانية مش ظاهرة هنا." if arabic else "There may be more places than shown here.")
    if len(on_day or later) == 1:
        lines.append("نكمل هناك؟" if arabic else "Shall we continue there?")
    else:
        lines.append("أنهي مكان يناسب حضرتك؟" if arabic else "Which place suits you?")
    return "\n".join(lines)
