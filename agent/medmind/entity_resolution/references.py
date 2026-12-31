"""How a patient points at something in a list the server just showed: a number, an ordinal, "the last one" (Arabic, English, Franco-Arabic).

One source for the words (they were written in global_provider_identity and again in other modules): global_provider_identity,
global_provider_choice, global_slot_choice and global_service_reply read them from here. Pure functions, no I/O: the list itself, and so
the grounding of the pick, always belongs to the caller.
"""
from __future__ import annotations

from medmind.entity_resolution.normalize import normalize, tokens

# Words that only say what kind of place it is; a reference made only of these names no provider.
GENERIC_PLACE_WORDS = frozenset({
    "مستشفي", "المستشفي", "مستشفيات", "عياده", "العياده", "مركز", "المركز", "طبي", "الطبي", "خاص", "الخاص", "خاصه", "حكومي", "الحكومي",
    "hospital", "clinic", "center", "centre", "medical", "private", "public", "the", "al", "el",
    # Stage 3C: sector words of official names ("... العام") say what kind of place it is, not which one
    "عام", "العام", "عامه", "العامه", "حكوميه", "الحكوميه", "lab", "laboratory", "معمل", "المعمل", "معامل", "تحاليل", "للتحاليل",
})

_ORDINALS = {
    "الاول": 1, "الأول": 1, "اول": 1, "أول": 1, "الاولي": 1, "first": 1, "1st": 1,
    "التاني": 2, "الثاني": 2, "تاني": 2, "second": 2, "2nd": 2,
    "التالت": 3, "الثالث": 3, "تالت": 3, "third": 3, "3rd": 3,
    "الرابع": 4, "رابع": 4, "fourth": 4, "4th": 4,
    "الخامس": 5, "خامس": 5, "fifth": 5, "5th": 5,
}

# Stage 3C: the words a patient uses to pick from the list (normalized forms: no hamza, ta marbuta = ha, alef maqsura = ya)
_MORE_ORDINALS = {
    "الاولي": 1, "الاولانيه": 1, "الاولاني": 1, "اولاني": 1,
    "التانيه": 2, "الثانيه": 2, "تانيه": 2,
    "التالته": 3, "الثالثه": 3, "تالته": 3,
    "الرابعه": 4, "رابعه": 4, "الخامسه": 5, "خامسه": 5,
    # Franco-Arabic: only the common, unambiguous spellings
    "awel": 1, "awal": 1, "tany": 2, "tani": 2, "tanya": 2, "talet": 3, "talt": 3, "rabe3": 4, "khames": 5,
}
LAST_WORDS = frozenset({"الاخير", "الاخيره", "اخر واحد", "اخر حاجه", "last", "akher", "a5er"})
NUMBER_WORDS = {
    "واحد": 1, "اتنين": 2, "اثنين": 2, "تلاته": 3, "ثلاثه": 3, "اربعه": 4, "خمسه": 5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "wa7ed": 1, "etnein": 2, "etneen": 2, "talata": 3,
}
NUMBER_PREFIX = frozenset({"رقم", "number", "no", "num", "nr", "rakam", "ra2am"})
# conversational words around a choice ("اختار التاني", "خلينا في التاني", "عايز مستشفى القاهرة التخصصي", "I'll take the second one")
FILLERS = frozenset({
    "اختار", "اختر", "اخترت", "هختار", "نختار", "خلينا", "خليني", "خليها", "خليه", "في", "فى", "عايز", "عايزه", "عاوز", "عاوزه",
    "هاخد", "ناخد", "ده", "دي", "دا", "يعني", "تمام", "طيب", "ماشي", "اوك", "من", "فضلك", "لو", "سمحت", "يا", "بقي", "خلاص",
    "ok", "okay", "please", "i", "ll", "will", "want", "take", "choose", "pick", "the", "one", "let", "s", "go", "with", "like",
    "option", "khalina", "fel", "fi", "3ayez", "3awez", "ekhtar",
    # Stage 3D: "طب الأول" (= "well, the first one")
    "طب",
})


# Stage 3C: every ordinal in its normalized form (the table above lists hamza forms too)
ORDINALS = {normalize(word): value for word, value in {**_ORDINALS, **_MORE_ORDINALS}.items()}


INDEFINITE_FRANCO = frozenset({"awel", "awal", "tany", "tani", "tanya", "talet", "talt", "rabe3", "khames"})


def number_reference(wanted: str, size: int) -> tuple[int | None, bool]:
    """
    (the list number a normalized message refers to, whether the message is ONLY that reference), or (None, False).

    A bare number counts only alone ("2", "٢"); a number word only after "رقم" / "number" ("رقم اتنين", "number two"); an ordinal
    ("التاني", "التانية", "the second one", "el tany") or "الأخير" / "last" (the last entry of a list of ``size``).
    """
    words = wanted.split()
    core = [w for w in words if w not in FILLERS]

    position = None
    for i, word in enumerate(words[:-1]):
        if word in NUMBER_PREFIX:
            following = words[i + 1]
            if following.isdigit() and len(following) <= 2:
                position = int(following)
            elif following in NUMBER_WORDS:
                position = NUMBER_WORDS[following]
            break
    if position is None and len(core) == 1 and core[0].isdigit() and len(core[0]) <= 2:
        position = int(core[0])

    if position is None:
        joined = " " + " ".join(core) + " "
        # the "و" of "التاني والتالت" is not part of an ordinal: two choices are never read as one
        # an ordinal WITHOUT the article after another word is "another": "مكان تاني", "حاجة تانية", "رقم تاني", "makan tany"
        # ("التاني", "el tany", "تاني واحد", "the second one" stay ordinals)
        def ordinal(i: int, w: str) -> int | None:
            if w not in ORDINALS:
                return None
            if i > 0 and not w.startswith("ال") and not w.isascii() and core[i - 1] not in ("ال",):
                return None
            if i > 0 and w.isascii() and w in INDEFINITE_FRANCO and core[i - 1] not in ("el", "al"):
                return None
            return ORDINALS[w]

        found = {o for i, w in enumerate(core) if (o := ordinal(i, w)) is not None} | {
            ORDINALS[w[1:]] for w in core if w.startswith("و") and w[1:] in ORDINALS
        }
        is_last = any(f" {phrase} " in joined for phrase in LAST_WORDS)
        if is_last and not found:
            position = size if size else None
        elif len(found) == 1 and not is_last:
            position = found.pop()

    if position is None:
        return None, False

    known = ORDINALS.keys() | NUMBER_WORDS.keys() | NUMBER_PREFIX | GENERIC_PLACE_WORDS | {"ال"} | {w for p in LAST_WORDS for w in p.split()}
    pure = all(w.isdigit() or w in known for w in core)
    return position, pure


# the Franco-Arabic (Latin-letter) spellings of the ordinals
FRANCO_ORDINALS = frozenset(w for w in _MORE_ORDINALS if w.isascii())


# Words that point back at what was just talked about ("ده", "نفس الدكتور", "the same one", "that one"), never at a new thing.
BACK_WORDS = frozenset({"ده", "دي", "دا", "دى", "نفسه", "نفسها", "نفس", "ذات", "هناك", "هنا", "there", "here", "same", "this", "that", "it"})


_KIND_WORDS = frozenset({"دكتور", "دكتوره", "طبيب", "مكان", "فرع", "معمل", "مستشفي", "عياده", "doctor", "dr", "place", "branch", "one", "lab"})


def refers_back(text: str) -> bool:
    """Do the words only point back at the entity in focus? ("ده", "نفس الدكتور", "the same one"): the caller then uses what it focused."""
    words = [w for w in tokens(text) if (w not in FILLERS or w in BACK_WORDS) and w not in GENERIC_PLACE_WORDS and w not in _KIND_WORDS]
    return bool(words) and all(w in BACK_WORDS for w in words)
