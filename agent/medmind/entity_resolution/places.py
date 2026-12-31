"""Places: the Egyptian governorates and the districts most often typed, in Arabic and English, with spelling variants.

One table serves two jobs: reading a place the patient STATED in a message (stated_place, used by the Global planner to keep a place the
model dropped) and comparing a place with the places a catalog entity carries (canonical_place / place_matches, used by resolve()).
A place counts as stated only right after a word that says WHERE ("in Cairo", "في القاهرة", "near Maadi", "جنب المعادي"): a place word
inside a provider's own name ("مستشفى القاهرة التخصصي") is not where the patient asked to search. NOT "October" / "أكتوبر" (also a month),
NOT "Egypt" (a country is no place). Never a guess, never a place the patient did not write.
"""
from __future__ import annotations

import re

from medmind.entity_resolution.normalize import key

# canonical id -> every way of writing it (the first English name is the id). A district lists its governorate in PARENT.
_PLACES: dict[str, tuple[str, ...]] = {
    "cairo": ("القاهرة", "cairo"),
    "new cairo": ("القاهرة الجديدة", "new cairo"),
    "giza": ("الجيزة", "giza"),
    "alexandria": ("الإسكندرية", "الاسكندرية", "إسكندرية", "اسكندرية", "alexandria", "alex"),
    "qalyubia": ("القليوبية", "qalyubia"),
    "sharqia": ("الشرقية", "sharqia"),
    "dakahlia": ("الدقهلية", "dakahlia"),
    "gharbia": ("الغربية", "gharbia"),
    "monufia": ("المنوفية", "monufia"),
    "beheira": ("البحيرة", "beheira"),
    "kafr el sheikh": ("كفر الشيخ", "kafr el sheikh"),
    "damietta": ("دمياط", "damietta"),
    "port said": ("بورسعيد", "بور سعيد", "port said"),
    "ismailia": ("الإسماعيلية", "الاسماعيلية", "ismailia"),
    "suez": ("السويس", "suez"),
    "fayoum": ("الفيوم", "fayoum", "faiyum"),
    "beni suef": ("بني سويف", "beni suef"),
    "minya": ("المنيا", "minya"),
    "asyut": ("أسيوط", "اسيوط", "asyut", "assiut"),
    "sohag": ("سوهاج", "sohag"),
    "qena": ("قنا", "qena"),
    "luxor": ("الأقصر", "الاقصر", "luxor"),
    "aswan": ("أسوان", "اسوان", "aswan"),
    "red sea": ("البحر الأحمر", "red sea"),
    "hurghada": ("الغردقة", "hurghada"),
    "new valley": ("الوادي الجديد", "new valley"),
    "matrouh": ("مطروح", "matrouh"),
    "north sinai": ("شمال سيناء", "north sinai"),
    "south sinai": ("جنوب سيناء", "south sinai"),
    # districts
    "maadi": ("المعادي", "maadi"),
    "nasr city": ("مدينة نصر", "nasr city"),
    "heliopolis": ("مصر الجديدة", "heliopolis"),
    "fifth settlement": ("التجمع الخامس", "التجمع", "fifth settlement", "tagamoa", "5th settlement"),
    "sheikh zayed": ("الشيخ زايد", "sheikh zayed"),
    "mohandessin": ("المهندسين", "mohandessin", "mohandseen"),
    "dokki": ("الدقي", "dokki"),
    "zamalek": ("الزمالك", "zamalek"),
    "montaza": ("المنتزه", "montaza"),
    "smouha": ("سموحة", "smouha"),
    "helwan": ("حلوان", "helwan"),
    "shubra": ("شبرا", "shubra"),
    "mokattam": ("المقطم", "mokattam"),
    "haram": ("الهرم", "haram"),
    "faisal": ("فيصل",),
}
_PARENT = {"maadi": "cairo", "nasr city": "cairo", "heliopolis": "cairo", "fifth settlement": "new cairo", "new cairo": "cairo",
           "helwan": "cairo", "shubra": "cairo", "mokattam": "cairo", "zamalek": "cairo",
           "sheikh zayed": "giza", "mohandessin": "giza", "dokki": "giza", "haram": "giza", "faisal": "giza",
           "montaza": "alexandria", "smouha": "alexandria"}


def _spellings(name: str) -> set[str]:
    """The way people also type it: ة as ه, ى as ي, hamza forms as a bare alef."""
    forms = {name}
    for old, new in (("ة", "ه"), ("ى", "ي")):
        forms |= {f.replace(old, new) for f in forms}
    forms |= {f.replace("أ", "ا").replace("إ", "ا") for f in forms}
    return forms


_BY_KEY = {key(spelling): place for place, names in _PLACES.items() for name in names for spelling in _spellings(name)}
KNOWN_PLACES = tuple(sorted({spelling for names in _PLACES.values() for name in names for spelling in _spellings(name)}, key=len, reverse=True))


def canonical_place(text) -> str | None:
    """The place id the words name (a whole place name only), or None."""
    return _BY_KEY.get(key(text))


def place_matches(wanted: str, offered: str) -> bool:
    """Is a catalog place ``offered`` inside the requested place ``wanted``? A district is inside its governorate, not the reverse."""
    want, have = canonical_place(wanted), canonical_place(offered)
    if want is None or have is None:
        return False
    while have is not None:
        if have == want:
            return True
        have = _PARENT.get(have)
    return False


_ALTERNATION = "|".join(re.escape(p) for p in KNOWN_PLACES)
_LOCATOR = r"(?:(?<![A-Za-z])(?:in|at|near|around)\s+(?:the\s+)?|(?<![\u0600-\u06FF])(?:في|ف|جنب|قريب من|عند|ناحية)\s+)"
_ANY_PLACE = re.compile(r"(?<![\u0600-\u06FFA-Za-z])(" + _ALTERNATION + r")(?![\u0600-\u06FFA-Za-z])", re.IGNORECASE)
_PLACE = re.compile(_LOCATOR + r"(" + _ALTERNATION + r")(?![\u0600-\u06FFA-Za-z])", re.IGNORECASE)
# a word that removes, replaces or excludes a place: then the model's reading decides, never this net
_NOT_THIS_PLACE = re.compile(
    r"مش في|مش ف |غير |بدل|بدال|من غير|بدون|ماعدا|ما عدا|إلا|الا |أي منطقة|اي منطقة|اي مكان|أي مكان|"
    r"\bnot in\b|\boutside\b|\bexcept\b|\binstead\b|\bwithout\b|\bany (?:area|location|place)\b|\banywhere\b|\bother than\b",
    re.IGNORECASE,
)


def stated_place(message: str) -> str | None:
    """The ONE known place the message names (as the patient wrote it), or None (no place, several, or a removing word)."""
    if not isinstance(message, str) or _NOT_THIS_PLACE.search(message):
        return None
    found: dict[str, str] = {}
    for match in _PLACE.finditer(message):
        found.setdefault(match.group(1).casefold(), match.group(1))           # the first spelling the patient used
    named = {match.group(1).casefold() for match in _ANY_PLACE.finditer(message)}
    # exactly one place said as WHERE, and no other place anywhere ("Cairo or Giza", a provider named after another place): else None
    return next(iter(found.values())) if len(found) == 1 and named == set(found) else None
