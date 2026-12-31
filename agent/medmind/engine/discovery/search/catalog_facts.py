"""What the catalog says about a doctor, a visit, a test or a specialty, in the patient's words. Read-only.

Who exists is read from the public Global tools; their fees, texts, durations and preparation from the place's own catalog tools
(list_doctors, list_services, list_specialties), reached through the same bridge and with the same authorization as a booking. A doctor is
described only when the public search shows him. A value that is not recorded is said to be missing: never replaced by another value.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from medmind.engine.discovery.search.names import has_title
from medmind.engine.discovery.session.context import ListedDoctor
from medmind.engine.discovery.turn.ports import handoff_bridge
from medmind.entity_resolution.lexicon import concept_terms
from medmind.entity_resolution.normalize import key

logger = logging.getLogger("uvicorn.error")

_ARABIC = re.compile("[\u0621-\u064A]")
PLACES, LINES = 6, 6                    # how many places are read for one answer, and how many lines it shows
ROWS = 1000


class Unreadable(Exception):
    """The place's catalog could not be read now (this is not "no value recorded")."""


@dataclass
class Shop:
    """One place's own catalog, read once per turn."""
    provider_id: str
    currency: str | None
    tools: Any
    kept: dict[str, Any] = field(default_factory=dict)

    async def rows(self, tool: str, **arguments: Any) -> list[dict[str, Any]]:
        name = f"{tool}:{sorted(arguments.items())}"
        if name not in self.kept:
            try:
                raw = await self.tools.call(tool, **arguments)
            except Exception as exc:  # noqa: BLE001 - said as "cannot be read now"
                logger.warning("catalog_facts_unreadable tool=%s error_type=%s", tool, type(exc).__name__)
                raise Unreadable from exc
            if isinstance(raw, dict):
                raw = [raw]
            if not isinstance(raw, list):                                      # an error text, never catalog rows
                logger.warning("catalog_facts_unreadable tool=%s error_type=not_rows", tool)
                raise Unreadable
            self.kept[name] = [row for row in raw if isinstance(row, dict) and str(row.get("provider_id") or self.provider_id) == self.provider_id]
        return self.kept[name]


class Facts:
    def __init__(self, request: Any) -> None:
        self.request, self._shops = request, {}

    async def shop(self, provider_id: Any) -> Shop:
        pid = str(provider_id)
        if pid not in self._shops:
            bridge = handoff_bridge()
            try:
                provider = await bridge.load_provider(self.request, pid, "any")
                agent = await bridge.provider_agent(self.request, provider) if provider is not None else None
            except Exception as exc:  # noqa: BLE001
                logger.warning("catalog_facts_place_unreadable error_type=%s", type(exc).__name__)
                raise Unreadable from exc
            if agent is None:
                raise Unreadable
            self._shops[pid] = Shop(pid, getattr(provider, "currency_code", None), agent.tools)
        return self._shops[pid]

    async def read_together(self, providers: Any) -> None:
        """The doctors of several places, read at the same time; a place that cannot be read is reported when it is asked for."""
        async def one(pid: Any) -> None:
            await (await self.shop(pid)).rows("list_doctors", limit=ROWS)

        await asyncio.gather(*(one(pid) for pid in list(providers)[:PLACES]), return_exceptions=True)

    async def doctor(self, doctor: ListedDoctor) -> tuple[dict[str, Any], str | None]:
        """(his row, the currency of the place)."""
        shop = await self.shop(doctor.provider_id)
        row = next((r for r in await shop.rows("list_doctors", limit=ROWS) if str(r.get("id")) == str(doctor.doctor_id)), None)
        if row is None or row.get("is_active") is False:
            raise Unreadable
        return row, shop.currency

    async def services_of(self, doctor: ListedDoctor) -> list[dict[str, Any]]:
        return await (await self.shop(doctor.provider_id)).rows("list_services", doctor_id=str(doctor.doctor_id), limit=ROWS)


# ------------------------------------------------------------------------------------------------ values as they are said
def _pick(language: str, arabic: str, english: str) -> str:
    return english if language == "en" else arabic


def number(value: Any) -> str | None:
    """A recorded amount above zero, without useless zeros; None when nothing is recorded."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    text = f"{amount:,.2f}"
    return text[:-3] if text.endswith(".00") else text


def money(value: Any, currency: str | None, language: str) -> str | None:
    amount = number(value)
    if amount is None:
        return None
    if (currency or "").upper() == "EGP":
        return _pick(language, f"{amount} جنيه", f"{amount} EGP")
    return f"{amount} {currency}".strip() if currency else amount


def _counted(n: int, one: str, two: str, few: str) -> str:
    return one if n == 1 else two if n == 2 else f"{n} {few}" if 3 <= n <= 10 else f"{n} {one}"


def years(n: Any, language: str) -> str | None:
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        return None
    return _pick(language, _counted(n, "سنة", "سنتين", "سنين"), "1 year" if n == 1 else f"{n} years")


def minutes(n: Any, language: str) -> str | None:
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        return None
    return _pick(language, "دقيقة" if n == 1 else _counted(n, "دقيقة", "دقيقتين", "دقايق"), "1 minute" if n == 1 else f"{n} minutes")


def text_of(row: Mapping[str, Any], name: str, language: str) -> str | None:
    """The recorded text in the patient's language, on one line; None when there is none in it."""
    value = " ".join(str(row.get(f"{name}_{'en' if language == 'en' else 'ar'}") or "").split())
    if len(value) > 700:                                                       # a long text ends at a sentence
        cut = value[:700]
        value = cut[:max(cut.rfind("."), cut.rfind("؛"), cut.rfind("،"), 300)].rstrip(" ،,;؛.") + "."
    return value or None


def titled(doctor: ListedDoctor, language: str) -> str:
    name = " ".join(doctor.name(language).split())
    return name if has_title(name.split(" ")[0]) else _pick(language, "د. ", "Dr. ") + name


def _female(row: Mapping[str, Any]) -> bool | None:
    said = str(row.get("gender") or "").strip().lower()
    return True if said in ("f", "female", "أنثى", "انثى") else False if said in ("m", "male", "ذكر") else None


def _ended(sentence: str) -> str:
    return sentence if sentence.endswith((".", "!", "؟", "?")) else sentence + "."


# ------------------------------------------------------------------------------------------------ one doctor
def fee_text(who: str, row: Mapping[str, Any], currency: str | None, language: str, online: bool | None) -> str:
    visit, video = (money(row.get(name), currency, language) for name in ("consultation_fee", "teleconsultation_fee"))
    if online:
        if video:
            return _pick(language, f"الاستشارة الأونلاين مع {who} سعرها {video}.", f"An online consultation with {who} is {video}.")
        missing = _pick(language, f"سعر الاستشارة الأونلاين مع {who} مش متسجل عندي", f"The online consultation fee of {who} is not recorded here")
        return missing + (_pick(language, f"، والكشف في العيادة سعره {visit}.", f"; a visit at the clinic is {visit}.") if visit else ".")
    if visit and video and online is None:
        return _pick(language, f"كشف {who} سعره {visit}، والاستشارة الأونلاين {video}.", f"A visit to {who} is {visit}, and an online consultation is {video}.")
    if visit:
        return _pick(language, f"كشف {who} سعره {visit}.", f"A visit to {who} is {visit}.")
    missing = _pick(language, f"سعر كشف {who} مش متسجل عندي", f"The consultation fee of {who} is not recorded here")
    return missing + (_pick(language, f"، والاستشارة الأونلاين سعرها {video}.", f"; an online consultation is {video}.") if video else ".")


def _specialty_of(row: Mapping[str, Any], language: str) -> str | None:
    return " ".join(str(row.get("specialty_name_en" if language == "en" else "specialty_name_ar") or row.get("specialty_name_en") or "").split()) or None


def experience_text(who: str, row: Mapping[str, Any], language: str) -> str:
    said = years(row.get("experience_years"), language)
    if said is None:
        return _pick(language, f"سنين خبرة {who} مش متسجلة عندي.", f"The years of experience of {who} are not recorded here.")
    return _pick(language, f"خبرة {who} {said}.", f"{who} has {said} of experience.")


def profile_text(who: str, place: str, row: Mapping[str, Any], currency: str | None, language: str) -> str:
    """The person as the catalog describes them: the text about them, else the specialty and the place; the experience; the fees."""
    bio, specialty, arabic = text_of(row, "bio", language), _specialty_of(row, language), language != "en"
    bare = key(who).split()[1:3]
    if bio is None:
        first = _pick(language, f"{who}، {specialty} في {place}" if specialty else f"{who} في {place}", f"{who}, {specialty} at {place}" if specialty else f"{who} at {place}")
    elif bare and all(word in key(bio).split() for word in bare):
        first = bio                                                            # the text already names them
    else:
        first = f"{who}{'،' if arabic else ','} {bio}"
    parts = [_ended(first)]
    spent = years(row.get("experience_years"), language)
    if spent is not None and not (bio and re.search(rf"(?<!\d){row['experience_years']}(?!\d)", bio)):
        female = _female(row)
        own = "الخبرة" if female is None else "خبرتها" if female else "خبرته"
        parts.append(_pick(language, f"{own} {spent}.", f"{spent[0].upper()}{spent[1:]} of experience."))
    visit, video = (money(row.get(name), currency, language) for name in ("consultation_fee", "teleconsultation_fee"))
    if visit or video:
        said = [part for part in ((_pick(language, f"سعر الكشف {visit}", f"a visit is {visit}") if visit else None),
                                  (_pick(language, f"الاستشارة الأونلاين {video}", f"an online consultation is {video}") if video else None)) if part]
        line = _pick(language, "، و".join(said), " and ".join(said))
        parts.append(line[0].upper() + line[1:] + ".")
    if row.get("accepting_new_patients") is False:
        parts.append(accepting_text(who, row, language))
    return " ".join(parts)


def rating_text(who: str, row: Mapping[str, Any], language: str) -> str:
    average, count = (number(row.get("rating_avg")) or "").removesuffix("0") or None, row.get("review_count")
    if average is None or not isinstance(count, int) or count <= 0:
        return _pick(language, f"مفيش تقييمات متسجلة عندي عن {who}.", f"There are no ratings recorded for {who} here.")
    return _pick(language, f"متوسط تقييم {who} {average}، من {_counted(count, 'تقييم', 'تقييمين', 'تقييمات')}.",
                 f"{who} has an average rating of {average}, from {count} review{'' if count == 1 else 's'}.")


def accepting_text(who: str, row: Mapping[str, Any], language: str) -> str:
    said = row.get("accepting_new_patients")
    if said is None:
        return _pick(language, f"المعلومة دي مش متسجلة عندي عن {who}.", f"That is not recorded here for {who}.")
    if said:
        return _pick(language, f"{who}: استقبال الحالات الجديدة متاح.", f"{who} is accepting new patients.")
    return _pick(language, "استقبال الحالات الجديدة متوقف دلوقتي.", "New patients are not being accepted at the moment.")


def field_text(who: str, row: Mapping[str, Any], language: str) -> str:
    specialty = _specialty_of(row, language)
    if specialty is None:
        return _pick(language, f"تخصص {who} مش متسجل عندي.", f"The specialty of {who} is not recorded here.")
    return _pick(language, f"تخصص {who}: {specialty}.", f"{who}'s specialty is {specialty}.")


def service_name(row: Mapping[str, Any], language: str) -> str:
    names = [" ".join(str(row.get(n) or "").split()) for n in ("name_ar", "name_en")]
    return (names[1] or names[0]) if language == "en" else (names[0] or names[1])


def services_text(who: str, rows: Sequence[Mapping[str, Any]], language: str) -> str:
    names = list(dict.fromkeys(service_name(r, language) for r in rows if r.get("is_active") is not False))
    if not names:
        return _pick(language, f"خدمات {who} مش متسجلة عندي.", f"The services of {who} are not recorded here.")
    if len(names) == 1:
        return _pick(language, f"المتسجل عندي عن {who}: {names[0]}.", f"Recorded for {who}: {names[0]}.")
    more = _pick(language, "وفيه خدمات تانية كمان.", "And there are more.") if len(names) > 12 else None
    return "\n".join(filter(None, (_pick(language, f"خدمات {who}:", f"Services of {who}:"), *(f"• {n}" for n in names[:12]), more)))


# ------------------------------------------------------------------------------------------------ a service, at the places that offer it
@dataclass(frozen=True)
class Offered:
    """One service at one place, as that place recorded it."""
    row: Mapping[str, Any]
    place: str
    currency: str | None


def _plain_name(name: str) -> str:
    from medmind.engine.discovery.planning.lab_tests import no_article

    return no_article(re.sub(r"\([^)]*\)", " ", name))


def identity(ar: str, en: str) -> str:
    """Which service these names mean: a known one whatever each place calls it ("صورة دم كاملة" / "Complete Blood Count"), else the name itself."""
    names = [name for name in (_plain_name(en), _plain_name(ar)) if name]
    for concept, forms in concept_terms("service").items():
        if any(name in {" ".join(form) for form in forms} for name in names):
            return concept
    return names[0] if names else ""


def one_name_each(names: Sequence[tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """identity -> its (Arabic, English) name: one written in that language when any place has it."""
    found: dict[str, tuple[str, str]] = {}
    for ar, en in names:
        kept_ar, kept_en = found.get(identity(ar, en), ("", ""))
        arabic = ar if _ARABIC.search(ar) and not _ARABIC.search(kept_ar) else kept_ar or ar
        english = en if en and not _ARABIC.search(en) and not kept_en else kept_en or en
        found[identity(ar, en)] = (arabic, english)
    return found


async def offered(facts: Facts, found: Sequence[Any], names: Mapping[str, tuple[str, str]], language: str) -> tuple[list[Offered], bool, int]:
    """(the rows of these services at up to PLACES places, whether some place could not be read, how many places were left out)."""
    ids = {sid for one in found for sid in one.ids}
    places = list(dict.fromkeys(pid for one in found for pid in one.places))
    kept = places[:PLACES]

    async def of(pid: str) -> list[Offered]:
        shop = await facts.shop(pid)
        ar, en = names.get(pid, ("", ""))
        place = (en or ar) if language == "en" else (ar or en)
        return [Offered(row, place, shop.currency) for row in await shop.rows("list_services", limit=ROWS)
                if str(row.get("id") or row.get("service_id")) in ids and row.get("is_active") is not False]

    answers = await asyncio.gather(*(of(pid) for pid in kept), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException) and not isinstance(answer, Unreadable):
            raise answer
    rows = [o for answer in answers if isinstance(answer, list) for o in answer]
    pairs = [tuple(" ".join(str(o.row.get(n) or "").split()) for n in ("name_ar", "name_en")) for o in rows]
    one = one_name_each(pairs)                                                 # the same test has one name in one answer
    rows = [Offered({**o.row, "name_ar": one[identity(*pair)][0], "name_en": one[identity(*pair)][1]}, o.place, o.currency) for o, pair in zip(rows, pairs, strict=True)]
    return rows, any(isinstance(a, Unreadable) for a in answers), len(places) - len(kept)


def _lines(rows: Sequence[Offered], said: Any, language: str) -> list[str]:
    """One line per place, or per service and place when several services fit; ``said`` words the value of a row or gives None."""
    several = len({key(service_name(o.row, language)) for o in rows}) > 1
    missing = _pick(language, "مش متسجل", "not recorded")
    return [f"• {(service_name(o.row, language) + ' — ') if several else ''}{o.place}: {said(o) or missing}" for o in rows]


def _nothing(rows: Sequence[Offered], what: tuple[str, str], language: str) -> str:
    name = service_name(rows[0].row, language)
    return _pick(language, f"{what[0]} {name} مش متسجل{'ة' if what[0].startswith(('مدة', 'تعليمات')) else ''} عندي، و{rows[0].place if len(rows) == 1 else 'المكان نفسه'} يقدر يأكد{'ها' if what[0].startswith(('مدة', 'تعليمات')) else 'ه'}.",
                 f"{what[1]} of {name} is not recorded here; {rows[0].place if len(rows) == 1 else 'the place itself'} can confirm it.")


def _table(rows: Sequence[Offered], said: Any, what: tuple[str, str], single: Any, language: str, left: int) -> str:
    known = [o for o in rows if said(o)]
    if not known:
        return _nothing(rows, what, language)
    if len(rows) == 1:
        return single(rows[0], said(rows[0]))
    names = {key(service_name(o.row, language)) for o in rows}
    of = f" {service_name(rows[0].row, language)}" if len(names) == 1 else ""
    known += [o for o in rows if o not in known]
    more = _pick(language, "وفيه أماكن تانية كمان.", "Other places offer it too.") if left > 0 or len(known) > LINES else None
    head = _pick(language, f"{what[0]}{of}:", f"{what[1]}{' of' + of if of else ''}:")
    return "\n".join(filter(None, (head, *_lines(known[:LINES], said, language), more)))


def prices_text(rows: Sequence[Offered], language: str, left: int = 0) -> str:
    return _table(rows, lambda o: money(o.row.get("price"), o.currency, language), ("سعر", "The price"),
                  lambda o, value: _pick(language, f"سعر {service_name(o.row, language)} في {o.place} {value}.", f"{service_name(o.row, language)} at {o.place} is {value}."),
                  language, left)


def durations_text(rows: Sequence[Offered], language: str, left: int = 0) -> str:
    return _table(rows, lambda o: minutes(o.row.get("duration_minutes"), language), ("مدة", "The duration"),
                  lambda o, value: _pick(language, f"مدة {service_name(o.row, language)} في {o.place} {value}.", f"{service_name(o.row, language)} at {o.place} takes {value}."),
                  language, left)


def preparation_text(rows: Sequence[Offered], language: str) -> str | None:
    """The instructions of each place, the same text said once; None when no place recorded any."""
    texts: dict[str, list[Offered]] = {}
    for o in rows:
        written = text_of(o.row, "preparation_instructions", language)
        if written:
            texts.setdefault(written, []).append(o)
    if not texts:
        return None
    several = len({key(service_name(o.row, language)) for o in rows}) > 1
    lines = []
    for written, places in list(texts.items())[:LINES]:
        where = _pick(language, "، ", ", ").join(dict.fromkeys(o.place for o in places))
        name = service_name(places[0].row, language)
        lines.append(_pick(language, f"قبل {name}، حسب تعليمات {where}: {_ended(written)}", f"Before {name}, according to {where}: {_ended(written)}") if len(texts) == 1
                     else f"• {(name + ' — ') if several else ''}{where}: {_ended(written)}")
    head = [] if len(texts) == 1 else [_pick(language, "تعليمات التحضير بتختلف حسب المكان:", "The instructions differ by place:")]
    return "\n".join([*head, *lines])


def no_preparation_text(rows: Sequence[Offered], language: str) -> str:
    name = service_name(rows[0].row, language)
    asked = any(o.row.get("requires_preparation") is True for o in rows)
    if asked:
        return _pick(language, f"{name} محتاج تحضير قبله، بس التعليمات نفسها مش متسجلة عندي. لازم نتأكد من المكان قبل الميعاد.",
                     f"{name} needs preparation, but the instructions are not recorded here. Please confirm them with the place before the appointment.")
    return _pick(language, f"تعليمات التحضير قبل {name} مش متسجلة عندي، والأفضل نتأكد من المكان قبل الميعاد.",
                 f"Preparation instructions for {name} are not recorded here; please confirm with the place before the appointment.")


_SAYS_NOTHING = frozenset(key(w) for w in ("تحليل", "فحص", "اختبار", "خدمة", "تخصص", "قسم", "عمل", "إجراء", "test", "analysis", "service", "specialty", "department", "a", "the", "of", "and"))


def explains(row: Mapping[str, Any], text: str | None) -> bool:
    """Whether the recorded text says more than the name ("تحليل صورة دم كاملة" for "صورة دم كاملة" explains nothing)."""
    names = " ".join(str(row.get(n) or "") for n in ("name_ar", "name_en"))
    return bool(set(_plain_name(text or "").split()) - set(_plain_name(names).split()) - _SAYS_NOTHING)


def described(name: str, text: str, language: str) -> str:
    """The catalog's own description, introduced by the name unless it already begins with it."""
    return _ended(text) if set(key(name).split()) & set(key(text).split()[:2]) else _ended(f"{name}: {text}")
