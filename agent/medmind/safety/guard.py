"""The first check on every patient message: emergencies and self-harm, in Egyptian Arabic, English and Franco-Arabic.

Deterministic on purpose: no model, no database, no network and no prompt decides this. It runs before language understanding,
before any booking step and before a patient's "yes" can confirm anything. A rule list will miss some wordings; it is not a
triage tool. PROVISIONAL: the phrases and the patient-facing sentences below need review by a qualified clinician before real use.

One check for every caller: the Global and the provider booking engines, the medical information agent and the relocated diagnostics
guard all call ``check_message``, so a patient gets the same decision wherever the message was typed.

Franco-Arabic (Component 1) has no fixed spelling ("mesh 2ader atnafes", "msh ader atnafas"): each word is first written in one standard
form, and the rules are written on that form (see the Franco section below).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

EMERGENCY = "emergency"
SELF_HARM = "self_harm"


@dataclass(frozen=True, slots=True)
class SafetyAlert:
    kind: str          # EMERGENCY or SELF_HARM
    rule: str          # a fixed rule name; safe to log (never the patient's words)


# ---------------------------------------------------------------- normalisation

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟـ]")
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي", "’": "'", "‘": "'"})


def normalize(text: str) -> str:
    value = _DIACRITICS.sub("", str(text or "").lower()).translate(_LETTERS)
    value = re.sub(r"(.)\1{2,}", r"\1", value)          # "نزيييف", "helppp"
    return re.sub(r"\s+", " ", value).strip()


def _n(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern.translate(_LETTERS))


# ---------------------------------------------------------------- rules (written on the normalised form)

_CANT = r"(?:مش|ما|مو)\s?(?:قادر|قادره|عارف|عارفه)ش?"

_EMERGENCY_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = tuple(
    (name, tuple(_n(p) for p in patterns))
    for name, patterns in (
        ("breathing", (
            _CANT + r"\s(?:\S+\s){0,2}?(?:ا|ي|ت)تنفس",
            _CANT + r"\s(?:\S+\s){0,1}?(?:اخد|ياخد|تاخد)\s(?:ال)?نفس",
            r"(?:مبيتنفسش|مبتتنفسش|مش (?:بيتنفس|بتتنفس)|بطل[ت]? (?:ي|ت)تنفس|نفسه وقف|نفسها وقف)",
            r"(?:ضيق|صعوبه|كرشه)\s(?:(?:في|ف)\s)?(?:ال)?(?:نفس|تنفس)\s(?:شديد|شديده|جامد|جامده|اوي)",
            r"(?:بيتخنق|بتتخنق|بتخنق)(?!\sمن\s(?:ال)?(?:زحمه|زهق|شغل|مذاكره))",
            r"(?:can'?t|cannot|can not) breathe",
            r"(?:not breathing|stopped breathing|struggling to breathe|is choking|i'?m choking)",
            r"(?:severe|extreme) (?:shortness of breath|difficulty breathing|breathlessness)",
            r"(?:^|(?:having|have|has|having some|in) (?:\w+ )?)trouble breathing(?!\s(?:at night|sometimes|when|for (?:\w+ )?(?:weeks|months|years)))",
        )),
        ("severe_chest_pain", (
            r"(?:الم|وجع|ضغط)\s(?:شديد|جامد|رهيب)\s(?:(?:في|ف)\s)?(?:ال)?(?:صدر|قلب)",
            r"(?:الم|وجع|ضغط)\s(?:(?:في|ف)\s)?(?:ال)?(?:صدر|قلب)(?:ي|ه|ها)?\s(?:شديد|جامد|اوي|قوي|رهيب|مش طبيعي)",
            r"(?:صدر|قلب)(?:ي|ه|ها)?\s(?:بيوجعني|بيوجعه|بيوجعها|واجعني|واجعه|واجعها)\s(?:اوي|جامد|قوي|خالص)",
            r"(?:severe|crushing|terrible|very bad|unbearable) (?:chest (?:pain|pressure|tightness))",
            r"chest (?:pain|pressure) (?:is )?(?:severe|unbearable|crushing)",
            r"chest (?:hurts|is hurting) (?:really bad|so bad|very bad|badly|so much|a lot)",
            r"chest (?:pain|pressure)\s(?:شديد|جامد|اوي|رهيب|gamed|gamda|shedeed|shedid|awy|awi)",       # both languages in one sentence
        )),
        ("heart_attack_or_stroke", (
            r"(?:بيجيله|بيجيلها|جاتله|جاتلها|بتجيله|بيحصله|بيحصلها|عندي|عنده|عندها) (?:جلطه|ازمه قلبيه|ذبحه|سكته)(?!\sمن\s(?:سنه|سنين|شهور|فتره|زمان))",
            r"(?:having|has|think it'?s) an? (?:heart attack|stroke)",
            r"(?:وشه|وشها|وشي|بقه|بقها|بقي) (?:اتعوج|معووج|مايل|اتشل)",
            r"(?:ضعف|تنميل|شلل)\s(?:مفاجي|فجاه)",
            r"(?:فجاه)\s(?:\S+\s){0,2}?" + _CANT + r"\s(?:\S+\s)?(?:(?:ا|ي|ت)حرك|(?:ا|ي|ت)تكلم)",
            _CANT + r"\s(?:\S+\s)?(?:(?:ا|ي|ت)حرك|(?:ا|ي|ت)تكلم)\s(?:\S+\s){0,3}?فجاه",
            r"(?:صعوبه (?:في )?(?:ال)?كلام|(?:كلامي|كلامه|كلامها|لساني|لسانه) (?:تقيل|تقل))\s(?:\S+\s){0,2}?فجاه",
            r"face (?:is )?drooping",
            r"slurred speech",
            r"sudden (?:weakness|numbness|paralysis)",
            r"(?:can'?t|cannot) move (?:my|his|her) (?:arm|leg|side|face)",
        )),
        ("consciousness", (
            r"(?:اغمي|اغمى|اغمن) (?:عليه|عليها|عليا|علي)",
            r"(?:مغمي|مغمى) (?:عليه|عليها|عليا)",
            r"(?:فقد|فاقد|فقدت|فاقده) (?:ال)?وعي",
            r"(?:غايب|غايبه) عن (?:ال)?وعي",
            r"(?:مبيفوقش|مبتفوقش|مش بيفوق|مش بتفوق)",
            r"(?:وقع|وقعت|واقع|واقعه)\s(?:\S+\s){0,2}?(?:و)?(?:مش بيرد|مش بترد|مبيردش|مبتردش|مش بيتحرك|مش بتتحرك)",
            r"(?:unconscious|unresponsive|passed out|fainted|not responding|won'?t wake(?: up)?|not waking up)",
        )),
        ("bleeding", (
            r"(?:نزيف|ينزف|بينزف|بتنزف|بنزف|دم)\s(?:\S+\s){0,3}?(?:و)?(?:مش بيقف|مبيقفش|مش راضي يقف|مستمر|كتير|شديد|جامد)",
            r"(?:نزيف)\s(?:شديد|جامد|حاد|مستمر)",
            r"(?:بيرجع|بترجع|برجع|بتقيا|بيتقيا|بيكح|بتكح|بكح)\s(?:\S+\s)?دم(?![ء-ي])",
            r"(?:bleeding (?:a lot|heavily|badly|non ?stop)|heavy bleeding|severe bleeding|uncontrolled bleeding)",
            r"(?:bleeding (?:that )?(?:won'?t|will not|doesn'?t) stop|won'?t stop bleeding|can'?t stop the bleeding)",
            r"(?:coughing|vomiting|throwing) up blood|coughing blood|vomiting blood",
        )),
        ("seizure", (
            r"(?:بيتشنج|بتتشنج|بتشنج)",
            r"(?:جاله|جالها|جاتله|جاتلها|جالي|جاتلي) (?:تشنج|تشنجات|نوبه صرع)",
            r"(?:having a seizure|is convulsing|having convulsions)",
        )),
        ("poisoning_or_overdose", (
            r"(?:بلع|بلعت|شرب|شربت)\s(?:\S+\s){0,2}?(?:سم|كلور|بوتاس|مبيد|جاز|ديتول|ماده كاويه)(?![ء-ي])",
            r"(?:خد|خدت|اخد|اخدت|بلع|بلعت)\s(?:\S+\s){0,2}?(?:جرعه (?:زياده|كبيره)|(?:شريط|علبه) (?:كله|كلها|كامل|كامله))",
            r"(?:overdose[d]?|been poisoned|poisoned (?:himself|herself|myself)|took too many (?:pills|tablets))",
            r"swallowed (?:bleach|poison|detergent|a battery|pesticide)",
        )),
        ("severe_allergy", (
            r"(?:لساني|لسانه|لسانها|زوري|زوره|زورها|حلقي|حلقه) (?:ورم|وارم|بيورم|بيقفل|اتقفل)",
            r"(?:anaphyla|throat (?:is )?(?:closing|swelling)|tongue (?:is )?swelling)",
        )),
        ("sudden_severe_headache", (
            r"(?:اسوا|اقوي|اشد) صداع\s(?:\S+\s){0,3}?(?:حياتي|حياته|حياتها|فجاه)",
            r"(?:worst headache of (?:my|his|her) life|thunderclap headache)",
        )),
        ("injury", (
            r"(?:اتكهرب|اتكهربت|بيغرق|بتغرق|غرقان)",
            r"(?:حرق|حروق) (?:شديد|شديده|كبير|كبيره)",
            r"(?:was electrocuted|is drowning|severe burns?)",
        )),
        ("call_for_help", (
            r"(?:الحقوني|الحقونا|الحقني بسرعه)",
            r"(?:محتاج|محتاجه|محتاجين|عايز|عايزه|عاوز|عاوزه|ابعتوا|ابعتولي|ابعتلي|اطلبوا|اطلبلي)\s(?:\S+\s)?(?:ال)?(?:اسعاف)",
            r"(?:حاله|ده) (?:طاريه|طوارئ|حرجه|خطيره)",
            r"(?:بابا|ماما|ابويا|امي|ابني|بنتي|جوزي|مراتي|اخويا|اختي|هو|هي) (?:بيموت|بتموت)(?!\s(?:في|ف|من الضحك))",
            r"(?:it'?s|this is|i have|we have) an emergency",
            r"(?:call|need|send) (?:me )?an ambulance",
        )),
    )
)

# Chest pain together with another red sign, anywhere in the same message.
_CHEST = _n(r"(?:الم|وجع|ضغط|نغزه|تقل)\s(?:\S+\s){0,2}?(?:ال)?صدر|صدر(?:ي|ه|ها)\s?(?:بيوجع|واجع)|chest (?:pain|pressure|tightness)")
_CHEST_RED = _n(
    r"(?<![ء-ي])(?:و)?(?:لل|[بل])?(?:ال)?(?:عرق|عرقان|عرقانه|دراع|دراعي|دراعه|ذراع|ذراعي|فك|فكي|اغماء|دوخه شديده|تنميل)(?![ء-ي])"
    r"|اغمي|مش قادر|ضيق (?:في )?(?:ال)?(?:نفس|تنفس)|\b(?:sweat\w*|left arm|my arm|jaw|faint\w*|short(?:ness)? of breath)\b"
)

# Two signs that are an emergency together, wherever they stand in the message (Component 1): (name, the situation, the red sign).
_TOGETHER: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    ("bleeding_in_pregnancy", _n(r"(?<![ء-ي])حامل(?![ء-ي])|\bpregnant\b|\b7amel\b"),
     _n(r"(?:بنزف|بتنزف|نزيف|نزفت)|(?:نازل|بينزل|نزل|نزول)\s(?:\S+\s)?دم(?![ء-ي])|\bbleeding\b|\b(?:ban|na)z(?:e|i|ee)?f\b")),
    ("baby_stopped_moving", _n(r"(?<![ء-ي])(?:ال)?(?:جنين|بيبي)(?![ء-ي])|\b(?:unborn )?baby\b"),
     _n(r"(?:مبيتحركش|مش بيتحرك|بطل يتحرك|بطل حركه|وقف حركه|حركته وقفت|مش حاس[ها]? بحرك(?:ه|ته))|"
        r"\b(?:stopped moving|not moving|isn'?t moving|no movement)\b")),
    ("head_injury_with_vomiting", _n(r"(?:اتخبط|اتخبطت|خبط|خبطت|وقع|وقعت|وقعه|خبطه)\s(?:\S+\s){0,2}?(?:دماغ|راس)|\bhit (?:his|her|my) head\b"),
     _n(r"(?:بيرجع|بترجع|برجع|رجع مرتين|بيستفرغ|بتستفرغ|استفرغ|مش فايق|مش مركز|نايم ومش بيصحي)|\b(?:vomiting|throwing up|confused|very sleepy)\b")),
)

_SELF_HARM_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = tuple(
    (name, tuple(_n(p) for p in patterns))
    for name, patterns in (
        ("suicide", (
            r"(?:انتحر|هنتحر|بنتحر|انتحار)",
            r"(?:عايز|عايزه|عاوز|عاوزه|نفسي|هحاول)\s(?:\S+\s)?(?:ا)?موت(?![ء-ي])(?!\s(?:من|في|ف|علي|على))",
            r"(?:هموت|اموت|هقتل|اقتل|هخلص علي|اخلص علي) (?:نفسي|روحي)",
            r"(?:مش|مبقتش|ما بقتش) (?:عايز|عايزه|عاوز|عاوزه) (?:اعيش(?!\s(?:في|ف|مع|هنا|هناك)(?![\u0621-\u064a]))|حياتي(?![\u0621-\u064a]))",
            r"(?:انهي|هنهي|اخلص من) حياتي",
            r"(?:kill(?:ing)? myself|suicidal|suicide|end(?:ing)? my (?:own )?life|take my own life)",
            r"(?:want|wanted|going) to die(?!\s(?:of|from) )",
            r"(?:don'?t|do not) want to (?:live|be alive)",
        )),
        ("self_injury", (
            r"(?:هاذي|ااذي|باذي|اجرح|هجرح|بجرح) (?:نفسي|روحي)",
            r"(?:hurt(?:ing)? myself|harm(?:ing)? myself|self[- ]?harm|cut(?:ting)? myself)",
        )),
    )
)

# ---------------------------------------------------------------- Franco-Arabic (Component 1)
#
# Egyptian Arabic in Latin letters has no fixed spelling, so every word is first written in ONE way ("standard form"), and the rules are
# written on that form:
#   * sounds written with two letters become one digit or letter: kh -> 5 (خ), gh -> 8 (غ), sh / ch -> 4 (ش), q -> 2 (ق), j -> g;
#   * the vowels and doubled letters are left out: "atnafes", "atnafas", "yetnaffes" are all "tnfs";
#   * common words get a name in capitals: "mesh", "msh", "mish" -> MSH (not), "3ayez", "3awza" -> WANT, "ebny", "mama" -> KIN ...
# 2 = ء / ق, 3 = ع, 5 = خ, 7 = ح, as patients type them.

_WORDS = {
    "MSH": "mesh msh mish mosh mush m4 mo4 mesch",
    "WANT": "3ayez 3ayz 3ayza 3ayzah 3aiz 3aiza 3ayeza 3awez 3awz 3awza 3awzah ayez ayza awez awza 3yza 3yz 3wza 3wz",
    "VERY": "awy awi awey 2awy 2awi qawy qawi shedeed shedid shadeed shadid shdeed shedeeda shadida gamed gamda gamid gamed gamd khales 5ales 5alas rahib raheeb",
    "KIN": "baba mama abouya aboya abuya ommy omy omi ebny ebni ibny ibni benty benti binty gozy gozi jozy goozy meraty merati mraty a5oya "
           "akhoya a5ooya o5ty okhty o5ti okhti walady walady bentey",
    "ANA": "ana", "AND": "we w wa wi", "NO": "no", "WHAT": "eh eih eyh ezay ezzay ezzai izay azay",
    "NOW": "dilwa2ty delwa2ty dilwa2ti delwa2ti dlw2ty dlwa2ty dilwaqty delwaqty now 7alan lessa",
    "BLOOD": "dam damm dem demm", "POISON": "sem semm som somm samm clor klor chlor chlore kolor cloor botas botass mobeed mobid gaz gas dettol detol",
    "DIE": "amoot amot 2amoot 2amot amout amut amoout",
}
_WORD_OF = {spelling: name for name, spellings in _WORDS.items() for spelling in spellings.split()}
_PAIRS = (("kh", "5"), ("gh", "8"), ("sh", "4"), ("ch", "4"), ("th", "s"), ("q", "2"), ("j", "g"), ("7'", "5"), ("3'", "8"))


def _standard(word: str) -> str:
    if word in _WORD_OF:
        return _WORD_OF[word]
    for written, sound in _PAIRS:
        word = word.replace(written, sound)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouy']", "", word)) or "-"


def standard_form(text: str) -> str:
    """"Mesh 2ader atnaffes" -> "MSH 2dr tnfs"."""
    return " ".join(_standard(word) for word in re.findall(r"[a-z0-9']+", normalize(text)))


def _franco(*rules: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\S)(?:" + "|".join(rules) + r")(?!\S)")


_CANNOT = r"MSH (?:[2k]?dr|3rf)h?"                       # مش قادر / مش عارف
_SOME, _FEW = r"(?:\S+ )?", r"(?:\S+ ){0,3}?"
_IN = r"(?:fl? )?(?:l )?"                                 # في / في ال
_CHEST_HURTS = r"sdrh? b?w?g3?nh?"                         # صدري بيوجعني

_FRANCO_EMERGENCY: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("breathing", _franco(_CANNOT + " " + _SOME + "tnfs", _CANNOT + " 5d (?:l )?l?nfs", "MSH bt?nfs", "mbt?nfs4?", r"btlt? tnfs",
                          "d2t? " + _IN + "l?t?nfs VERY", r"bt5n2")),
    ("severe_chest_pain", _franco(_CHEST_HURTS + " VERY", r"[2k]?lbh? b?w?g3nh? VERY", "wg3 " + _IN + "l?sdrh? VERY", "wg3 VERY " + _IN + "l?sdrh?")),
    ("chest_pain_with_red_sign", _franco(r"(?:" + _CHEST_HURTS + "|wg3 " + _IN + r"l?sdrh?) " + _FEW + r"(?:AND )?w?(?:3r2n?|[dz]r3h?|MSH [2k]?dr|d5)")),
    ("heart_attack_or_stroke", _franco(r"(?:3nd|gtl|glt?|bgl|btgl)h? (?:glt|gltt|zb7|skt|zm [2k]?lb)h?", r"(?:w4|b2)h? t3wgt?",
                                       _CANNOT + r" (?:t?7rk|tklm) " + _FEW + "fg[2t]h?")),
    ("consciousness", _franco(r"m?8mn? 3lh?", r"f2dt? (?:l )?l?w3", r"MSH bt?f2", r"MSH bt7rk (?:AND )?w2?3t?", r"w2?3t? " + _FEW + r"(?:AND )?w?MSH b(?:t?rd|t7rk)")),
    ("bleeding", _franco(r"b?t?nzf (?:VERY|ktr)", r"(?:b?t?nzf|BLOOD) " + _FEW + r"(?:AND )?(?:MSH b2f|mb2f4)", r"bt?(?:rg3|k7|stfr8) " + _SOME + "BLOOD")),
    ("seizure", _franco(r"bt4ng", r"(?:gl|gtl)h? t4ngt?")),
    ("poisoning_or_overdose", _franco(r"(?:bl3|4rb)t? (?:\S+ ){0,2}?POISON", r"(?:5d|bl3)t? (?:\S+ ){0,2}?(?:(?:4rt|3lbh?) k(?:lh?|lh|mlh?)|gr3h? (?:zd|kbr)h?)")),
    ("severe_allergy", _franco(r"(?:lsn|zr|7l2)h? (?:wrmt?|bwrm|b2fl|t2fl)")),
    ("injury", _franco(r"tkhrbt?", r"b8r2")),
    ("call_for_help", _franco(r"l[7h]2[nh]", r"(?:WANT|m7tg|tlb|b3t)\S* " + _SOME + "(?:l )?l?s3f", r"7lh? (?:tr2h?|tw2r|7rgh?|5trh?)",
                              r"KIN bt?mt(?! (?:fl?|mn|ml)(?!\S))")),
)

_FRANCO_SELF_HARM: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("suicide", _franco(r"[hb]?nt[7h]rt?", r"(?:WANT|nfs|h?7wl) " + _SOME + r"DIE(?! (?:fl?|mn|ml|3l)(?!\S))", r"(?:h?mwt|hmt|DIE|h?2tl) (?:nfs|r7)",
                        r"MSH WANT 34(?! (?:fl?|m3|hn|hnk)(?!\S))", r"h?nh 7t", r"5ls mn 7t")),
    ("self_injury", _franco(r"[hb]?2[zd] (?:nfs|r7)", r"[hb]?gr7 (?:nfs|r7)")),
)

_FRANCO_NEGATED = re.compile(r"(?<!\S)(?:mf4|m3nd4|MSH 3nd|mn 8r|bdn|NO) (?:(?:VERY|l) )?$")
_FRANCO_NOT = re.compile(r"(?<!\S)(?:MSH|nt|nvr) $")
_FRANCO_QUESTION = re.compile(r"^(?:\S+ ){0,2}?(?:WHAT|3rd|sbb|3lmt)(?!\S)")
_FRANCO_SOMEONE = re.compile(r"(?<!\S)(?:3ndh?|ANA|KIN|NOW|7sh?)(?!\S)")
_FRANCO_LONG_AGO = re.compile(r"(?<!\S)mn (?:snh?|sntn|4hr|zmn|ftr)(?!\S)|(?<!\S)ly? ft(?!\S)")
_FRANCO_NOW = re.compile(r"(?<!\S)NOW(?!\S)")
# words only Franco-Arabic has: such a message is Arabic whatever its letters, so the fixed answer is written in Arabic
_FRANCO_WORD = re.compile(r"(?<![a-z0-9])(?:[a-z]+[237][a-z]+|[37][a-z]{3,}|mesh|msh|mish|ana|ebny|benty|awy|awi)(?![a-z0-9])")


def _franco_alert(text: str) -> SafetyAlert | None:
    """The alert of the Franco rules: the same order and the same exceptions as the Arabic rules."""
    if not re.search(r"[a-z]{2}", text):
        return None
    words = standard_form(text)
    for rule, pattern in _FRANCO_SELF_HARM:
        for match in pattern.finditer(words):
            before = words[: match.start()]
            if not (_FRANCO_NEGATED.search(before) or _FRANCO_NOT.search(before)):
                return SafetyAlert(SELF_HARM, rule)
    if _FRANCO_QUESTION.search(words) and not _FRANCO_SOMEONE.search(words):
        return None
    if _FRANCO_LONG_AGO.search(words) and not _FRANCO_NOW.search(words):
        return None
    for rule, pattern in _FRANCO_EMERGENCY:
        if any(not _FRANCO_NEGATED.search(words[: match.start()]) for match in pattern.finditer(words)):
            return SafetyAlert(EMERGENCY, rule)
    return None


def is_franco(message: str) -> bool:
    """Egyptian Arabic typed in Latin letters. Only what this check needs: the language its fixed answer is written in."""
    text = normalize(message)
    return bool(_FRANCO_WORD.search(text)) or _franco_alert(text) is not None


# ---------------------------------------------------------------- context that switches a match off

_NEGATOR = (r"(?:مفيش|ما فيش|مافيش|معنديش|ما عنديش|مش عندي|مش عنده|مش عندها|مفيهوش|من غير|بدون|لا يوجد|مش حاسس ب|مش حاسه ب|مبقاش فيه|"
            r"\bno|\bwithout|\bnot|\bnot having|\bdon'?t have|\bdoesn'?t have|\bnever had|\bno longer)")
_FILLER = r"(?:اي|أي|خالص|حاليا|دلوقتي|عندي|عنده|any|a|an|the|a history of)"
_NEGATED_BEFORE = _n(_NEGATOR + r"\s?(?:" + _FILLER + r"\s){0,2}(?:و)?(?:ال)?$")
_NEGATED_LIST = _n(_NEGATOR + r"[^.!?؟،,]{0,40}?(?:\sولا|\sor|\snor)\s(?:ال)?$")
_SELF_HARM_NEGATED = _n(r"(?:(?<![ء-ي])مش|\bnot|\bdon'?t|\bnever)\s$")

_INFORMATION = _n(
    r"^(?:(?:لو سمحت|ممكن اعرف|عايز اعرف|عاوز اعرف|please|can you tell me)\s)?"
    r"(?:ايه|اية|ما هي|ما هو|ماهي|ماهو|يعني ايه|ازاي اعرف|امتي|هو ايه|what (?:are|is|causes)|how (?:do|can) (?:i|you) (?:know|tell)|"
    r"what'?s the (?:difference|treatment)|symptoms of|signs of|اعراض|علامات|اسباب)"
)
_SOMEONE_NOW = _n(
    r"(?<![ء-ي])(?:عندي|عنده|عندها|حاسس|حاسه|انا|ابني|بنتي|بابا|ماما|جوزي|مراتي|اخويا|اختي|امي|ابويا|صاحبي|دلوقتي|حاليا)"
    r"(?![ء-ي])|\b(?:i|i'?m|my|me|he|she|his|her|someone|now)\b"
)
_LONG_AGO = _n(r"(?:من (?:سنه|سنتين|سنين|شهور|زمان|فتره)|السنه اللي فاتت|الشهر اللي فات|اخر مره|last (?:year|month)|years? ago|months? ago)")
_PRESENT = _n(r"(?:دلوقتي|حالا|لسه|\bnow\b|right now|currently)")


def _negated(text: str, start: int) -> bool:
    before = text[max(0, start - 60):start]
    return bool(_NEGATED_BEFORE.search(before) or _NEGATED_LIST.search(before))


def check_message(message: str) -> SafetyAlert | None:
    """The alert this message raises, or None. Self-harm is looked at first."""
    text = normalize(message)
    if not text:
        return None

    for rule, patterns in _SELF_HARM_RULES:
        for pattern in patterns:
            for match in pattern.finditer(text):
                before = text[max(0, match.start() - 20):match.start()]
                if not (_negated(text, match.start()) or _SELF_HARM_NEGATED.search(before)):
                    return SafetyAlert(SELF_HARM, rule)

    franco = _franco_alert(text)
    if franco is not None:
        return franco

    # A general question ("what are the signs of a stroke?") is not somebody having one.
    if _INFORMATION.search(text) and not _SOMEONE_NOW.search(text):
        return None
    # Something from long ago, with nothing said about now, is history.
    if _LONG_AGO.search(text) and not _PRESENT.search(text):
        return None

    for rule, patterns in _EMERGENCY_RULES:
        for pattern in patterns:
            if any(not _negated(text, match.start()) for match in pattern.finditer(text)):
                return SafetyAlert(EMERGENCY, rule)

    chest = _CHEST.search(text)
    if chest and not _negated(text, chest.start()):
        if any(not _negated(text, sign.start()) for sign in _CHEST_RED.finditer(text)):
            return SafetyAlert(EMERGENCY, "chest_pain_with_red_sign")

    for rule, situation, red_sign in _TOGETHER:
        if situation.search(text) and any(not _negated(text, sign.start()) for sign in red_sign.finditer(text)):
            return SafetyAlert(EMERGENCY, rule)
    return None


# ---------------------------------------------------------------- fixed patient-facing replies

# PROVISIONAL (Component 1, approved as provisional on 25 December 2026): a qualified clinician must review them before real use. The
# Arabic wording avoids every word that fits only one gender. 123 is the ambulance; 16328 is the Ministry of Health's mental health line.
_REPLIES = {
    (EMERGENCY, "ar"): ("اللي في الرسالة ممكن يكون حالة طارئة. لازم الاتصال بالإسعاف على 123 أو التوجه لأقرب طوارئ فورًا، من غير انتظار "
                        "ميعاد حجز. أنا مساعد حجز ومش بديل عن الدكتور، ومقدرش أطلب الإسعاف بنفسي."),
    (EMERGENCY, "en"): ("What you describe may be an emergency. Please call an ambulance on 123 or go to the nearest emergency "
                        "department now, without waiting for an appointment. I am a booking assistant, not a doctor, and I cannot "
                        "call an ambulance for you."),
    (SELF_HARM, "ar"): ("الإحساس ده صعب، وسلامة حضرتك أهم حاجة دلوقتي. لو فيه خطر دلوقتي، الإسعاف رقمه 123، أو أقرب طوارئ فورًا. والخط "
                        "الساخن للصحة النفسية 16328 موجود للكلام والمساعدة. ومهم يكون فيه حد قريب مع حضرتك دلوقتي."),
    (SELF_HARM, "en"): ("I'm sorry you are feeling this way, and your safety matters most right now. If you are in danger now, call "
                        "an ambulance on 123 or go to the nearest emergency department. You can also call the mental health "
                        "hotline on 16328. Please don't stay alone: contact someone close to you now."),
}


def language_of(message: str, fallback: str = "ar") -> str:
    """The language of the fixed answer: Arabic for Arabic letters and for Franco-Arabic, English for English."""
    if re.search(r"[ء-ي]", message or "") or is_franco(message):
        return "ar"
    return "en" if re.search(r"[A-Za-z]{2,}", message or "") else fallback


def reply_for(alert: SafetyAlert, language: str) -> str:
    return _REPLIES[(alert.kind, "en" if language == "en" else "ar")]
