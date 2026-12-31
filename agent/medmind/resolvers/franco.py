"""Egyptian Arabic written in Latin letters ("Franco"), for days and times of day: "bokra", "yom el 7ad el gay", "el sa3a 5 el 3asr".

A known Franco word becomes the Arabic word the resolvers read; everything else stays as it was, so a message the resolvers cannot read
completely still goes to the planner. Whole words only, and only in text that has Latin letters. The article is optional in every
spelling ("el sob7", "elsob7", "sob7"), so each word is listed once.
"""
from __future__ import annotations

import re

# Arabic word: its Franco spellings without the article (space separated)
_WITH_ARTICLE = {
    "النهاردة": "naharda nharda nahrda naharda2 enaharda ennaharda",
    "السبت": "sabt sbt", "الاحد": "7ad a7ad ahad 7add", "الاتنين": "etnein etnen itnein itnen etnin itnin", "التلات": "talat tlat talaat tlata talata",
    "الاربع": "arba3 arb3 arbe3 arba3a2", "الخميس": "khamis 5amis khames 5ames khmis", "الجمعة": "gom3a gom3aa gomaa gum3a gom3ah jom3a",
    "الجاي": "gay gai gayy", "الجاية": "gaya gaia gayya", "الاسبوع": "esbo3 osbo3 esbou3 osbou3 isbou3 usbu3", "الشهر": "shahr shahr2",
    "الساعة": "sa3a sa3 sa3ah", "الصبح": "sob7 sobh sub7 sobo7", "الضهر": "dohr zohr duhr dhohr", "العصر": "3asr 3asr2",
    "المغرب": "maghrib maghreb mo8rb ma8rib maghrb", "العشا": "3esha 3isha 3sha", "الليل": "leil lel lail",
}
# words that need their article to be the day or time ("had" alone is an English word)
_ONLY_WITH_ARTICLE = {"الاحد": "had", "الاتنين": "tnein"}
_AS_WRITTEN = {
    "بعد": "ba3d b3d ba3d2", "بكرة": "bokra bukra bokrah bukrah bokraa", "بالليل": "belleil billeil bellel belleel", "يوم": "yom youm yoom",
    "يومين": "yomein yomen youmein", "اسبوع": "esbo3 osbo3 esbou3 osbou3", "اسبوعين": "esbo3ein osbo3ein esbou3ein", "ايام": "ayam ayyam",
    "كمان": "kaman", "قبل": "abl 2abl", "ونص": "wnos wnoss", "وربع": "wrob3", "وتلت": "wtolt",
}
_PHRASES = {
    "بالليل": ("bel leil", "bel lel", "bel lail", "bel leel", "bil leil"), "ونص": ("w nos", "wi nos", "we nos"), "وربع": ("w rob3", "wi rob3", "we rob3"),
    "وتلت": ("w tolt", "wi tolt"), "الا ربع": ("ella rob3", "ela rob3", "illa rob3"), "الا تلت": ("ella tolt", "ela tolt"),
    "اللي بعده": ("elly ba3do", "elli ba3do", "ely ba3do", "elly ba3deh"), "اللي بعدها": ("elly ba3daha", "elli ba3daha", "elly ba3dha"),
}


def _table() -> dict[str, str]:
    table = {phrase: arabic for arabic, phrases in _PHRASES.items() for phrase in phrases}
    for arabic, words in _WITH_ARTICLE.items():
        for word in words.split():
            table.update({form: arabic for form in (word, f"el {word}", f"el{word}", f"al {word}", f"il {word}")})
    for arabic, words in _ONLY_WITH_ARTICLE.items():
        for word in words.split():
            table.update({f"el {word}": arabic, f"el{word}": arabic})
    for arabic, words in _AS_WRITTEN.items():
        table.update({word: arabic for word in words.split()})
    return table


_TABLE = _table()
_PATTERN = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(p) for p in sorted(_TABLE, key=len, reverse=True)) + r")(?![a-z0-9])")
_LATIN = re.compile(r"[A-Za-z]")


def franco_to_arabic(text: str) -> str:
    """The text with each known Franco day / time word in Arabic letters; text without Latin letters is returned unchanged."""
    if not text or not _LATIN.search(text):
        return text
    return _PATTERN.sub(lambda m: _TABLE[m.group(1)], text.lower())
