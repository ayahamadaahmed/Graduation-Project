"""Curated medical concepts: how patients say a specialty, a test or a scan (Egyptian Arabic, MSA, English, common transliterations).

Install as  agent\\medmind\\entity_resolution\\lexicon.py.

A concept never answers anything by itself: it only says that the patient's words and a CATALOG NAME mean the same thing ("دكتور عيال"
and "طب الأطفال" share the concept pediatrics). An entity is found only when a real catalog row carries a name of that concept.

Guards against merging different medicine:
  * MODIFIERS: a catalog name with a word that makes it another discipline ("جراحة", "surgery", "أورام", "مناظير") is NOT the plain
    concept unless the patient said that word too: "قلب" is cardiology, not cardiac surgery; "أطفال" is pediatrics, not pediatric
    surgery. Such a name stays a lower candidate (asked about, never chosen).
  * terms are compared on whole words (key forms), never as substrings of a word.
  * a word that belongs to several concepts of the same kind is not listed (it would choose for the patient).
Terms are written in normalize.key() form (no article, ة -> ه, ى -> ي, أ -> ا).
"""
from __future__ import annotations

from medmind.entity_resolution.normalize import key

# kind -> concept -> terms
CONCEPTS: dict[str, dict[str, tuple[str, ...]]] = {
    "specialty": {
        "cardiology": ("قلب", "امراض قلب", "قلب واوعيه دمويه", "قلب واوعيه", "cardiology", "cardio", "cardiologist", "heart", "cardiac",
                       "qalb", "2alb", "kalb", "alb", "كارديو"),
        "dermatology": ("جلديه", "جلد", "امراض جلديه", "جلديه وتناسليه", "جلديه وتجميل", "dermatology", "derma", "dermatologist", "skin",
                        "gelde", "gildeya", "geldeya", "gilda", "galdeya", "gldya", "galdya", "gildia", "geldia", "gldia", "geldiya", "جلديا"),
        "pediatrics": ("اطفال", "عيال", "طفل", "طب اطفال", "اطفال وحديثي ولاده", "pediatrics", "paediatrics", "pediatric",
                       "pediatrician", "kids", "children", "atfal", "3yal", "ayal"),
        "ent": ("انف واذن", "انف و اذن", "انف واذن وحنجره", "انف واذن و حنجره", "انف", "اذن", "حنجره", "ent", "otolaryngology",
                "ear nose throat", "ear nose and throat", "anf w ozon", "anf wa ozon", "anf we ozn", "anf w odon"),
        "internal_medicine": ("باطنه", "باطنيه", "باطني", "امراض باطنه", "باطنه عامه", "internal medicine", "internal", "internist",
                              "batna", "batneya"),
        "orthopedics": ("عظام", "عضم", "عظام ومفاصل", "orthopedics", "orthopaedics", "orthopedic", "ortho", "bones", "3adm", "3ezam", "3zam", "3edam", "عضام"),
        "chest": ("صدر", "صدريه", "امراض صدريه", "صدر وتنفس", "chest", "pulmonology", "pulmonary", "respiratory", "lungs"),
        "general_surgery": ("جراحه عامه", "general surgery", "general surgeon"),
        "obstetrics_gynecology": ("نسا", "نساء", "نسا وتوليد", "نساء وتوليد", "توليد", "حوامل", "gynecology", "gynaecology",
                                  "obstetrics", "obgyn", "ob gyn", "gyn", "gyno", "nisa", "nesa", "women", "womens health"),
        "ophthalmology": ("عيون", "رمد", "طب عيون", "ophthalmology", "ophthalmologist", "eye", "eyes", "3oyoun", "3yoon", "oyoun"),
        "dentistry": ("اسنان", "سنان", "طب اسنان", "ضرس", "dental", "dentistry", "dentist", "teeth", "tooth", "asnan", "snan"),
        "neurology": ("مخ واعصاب", "مخ و اعصاب", "اعصاب", "neurology", "neurologist", "neuro", "a3sab", "asab"),
        "psychiatry": ("نفسي", "نفسيه", "طب نفسي", "امراض نفسيه", "psychiatry", "psychiatrist", "mental health"),
        "urology": ("مسالك", "مسالك بوليه", "بوليه", "urology", "urologist", "masalek"),
        "gastroenterology": ("جهاز هضمي", "هضمي", "معده", "باطنه وجهاز هضمي", "gastroenterology", "gastro", "gastroenterologist"),
        "endocrinology": ("غدد", "غدد صماء", "غدد صماء وسكر", "endocrinology", "endocrinologist", "diabetes"),
        "nephrology": ("كلي", "امراض كلي", "nephrology", "nephrologist", "kidney"),
        "oncology": ("اورام", "oncology", "oncologist", "cancer"),
        "physiotherapy": ("علاج طبيعي", "physiotherapy", "physical therapy", "physio", "3elag tabi3y", "3elag tabi3i",
                          "3elag tabee3y"),
        "family_medicine": ("ممارس عام", "طب عام", "طب اسره", "اسره", "general practice", "general practitioner", "family medicine", "gp"),
        "rheumatology": ("روماتيزم", "روماتيزم ومفاصل", "rheumatology", "rheumatologist"),
    },
    "service": {
        "cbc": ("صوره دم", "صوره دم كامله", "دم كامل", "cbc", "complete blood count", "blood count", "full blood count"),
        "mri": ("رنين", "رنين مغناطيسي", "اشعه رنين", "mri", "magnetic resonance"),
        "ct": ("مقطعيه", "اشعه مقطعيه", "ct", "ct scan", "cat scan", "computed tomography"),
        "xray": ("اشعه عاديه", "اشعه سينيه", "اشعه اكس", "اكس راي", "x ray", "xray"),
        "ultrasound": ("سونار", "موجات صوتيه", "اشعه تلفزيونيه", "ultrasound", "sonar", "sonography"),
        "echo": ("ايكو", "echo", "echocardiography", "echocardiogram"),
        "ecg": ("رسم قلب", "رسم قلب كهربائي", "تخطيط قلب", "ecg", "ekg", "electrocardiogram", "rasm alb", "rasm 2alb"),
        "eeg": ("رسم مخ", "تخطيط مخ", "eeg", "electroencephalogram", "rasm mokh"),
        "fasting_sugar": ("سكر صايم", "سكر صائم", "fasting sugar", "fasting blood sugar", "fbs", "fasting glucose"),
        "hba1c": ("سكر تراكمي", "تراكمي", "hba1c", "a1c", "glycated hemoglobin"),
        "lipid_profile": ("دهون", "دهون ثلاثيه", "كوليسترول", "كولسترول", "lipid", "lipid profile", "lipids", "cholesterol"),
        "liver_function": ("وظائف كبد", "وظايف كبد", "liver function", "liver function test", "lft"),
        "kidney_function": ("وظائف كلي", "وظايف كلي", "kidney function", "renal function", "kft"),
        "thyroid": ("غده درقيه", "درقيه", "tsh", "thyroid", "thyroid function"),
        "urine": ("تحليل بول", "بول", "urine", "urinalysis", "urine analysis"),
        "vitamin_d": ("فيتامين د", "vitamin d", "vit d"),
        "pregnancy_test": ("تحليل حمل", "اختبار حمل", "حمل", "pregnancy test", "pregnancy", "beta hcg", "hcg"),
        "ferritin_iron": ("حديد", "فيريتين", "ferritin", "iron", "serum iron"),
        "vitamin_b12": ("فيتامين ب 12", "فيتامين ب12", "ب 12", "vitamin b12", "b12"),
        "crp": ("crp", "c reactive protein", "بروتين سي التفاعلي"),
        "hepatitis": ("فيروس سي", "فيروس بي", "التهاب كبدي", "hcv", "hbv", "hepatitis", "hepatitis c", "hepatitis b"),
        "stool": ("تحليل براز", "براز", "stool", "stool analysis"),
        "consultation": ("كشف", "استشاره", "consultation", "checkup", "check up"),
    },
}

# a word that makes a name another discipline (compared on key forms)
MODIFIERS = frozenset(key(w) for w in (
    "جراحة", "جراحات", "جراحي", "جراحية", "surgery", "surgical", "surgeon", "أورام", "oncology", "مناظير", "endoscopy", "أشعة",
    "radiology", "تخدير", "anesthesia", "طوارئ", "emergency", "عناية", "icu",
))

# words that carry no identity for matching (dropped from the patient's words and from names alike)
FILLER = frozenset(key(w) for w in (
    "دكتور", "دكتورة", "دكاترة", "دكاتره", "الدكتور", "الدكاترة", "طبيب", "طبيبة", "أطباء", "اخصائي", "أخصائي", "استشاري", "تخصص",
    "تخصصات", "قسم", "اقسام", "عايز", "عاوز", "محتاج", "اريد", "ابغى", "مين", "ايه", "إيه", "فين", "في", "فى", "عند", "عن", "اللي",
    "الي", "بتاع", "بتاعة", "بتوع", "حد", "doktor", "doktora", "dktor", "3ayez", "3ayza", "3awez", "momken", "el", "fel", "bta3", "واحد", "كويس", "doctor", "doctors", "dr", "specialist", "specialty", "speciality",
    "department", "a", "an", "the", "of", "for", "in", "at", "i", "need", "want", "any", "some", "please", "and", "و",
    "طيب", "طب", "بس", "كده", "كدا", "اوك", "تمام", "يعني", "هو", "هي", "فيه", "فيها", "عندهم", "عندها", "هناك", "موجود", "موجودة",
    "موجودين", "ok", "so", "what", "about", "which", "who", "are", "is", "there", "have", "has", "do", "does", "with",
))


def concept_terms(kind: str) -> dict[str, tuple[tuple[str, ...], ...]]:
    """kind -> {concept: (term tokens, ...)} in key form, longest terms first."""
    found = {}
    for concept, terms in CONCEPTS.get(kind, {}).items():
        forms = {tuple(key(t).split()) for t in terms if key(t)}
        found[concept] = tuple(sorted(forms, key=len, reverse=True))
    return found


# ---------------------------------------------------------------- providers: what kind of place a word names
# Words that say what KIND of place it is (compared on key forms). They carry no identity ("القاهرة" is the name, "مستشفى" is the kind), but a
# patient who says "معمل السلام" does not mean "مستشفى السلام": a different kind is a lower candidate, never the choice.
TYPE_WORDS: dict[str, str] = {}
for _type, _words in {
    "hospital": ("مستشفى", "مستشفيات", "hospital", "hospitals"),
    "clinic": ("عيادة", "عيادات", "clinic", "clinics"),
    "lab": ("معمل", "معامل", "مختبر", "مختبرات", "تحاليل", "للتحاليل", "lab", "labs", "laboratory", "laboratories", "analysis"),
    "center": ("مركز", "مراكز", "center", "centre", "medical center", "طبي", "medical"),
}.items():
    for _word in _words:
        for _part in key(_word).split():
            TYPE_WORDS[_part] = _type
del _type, _words, _word, _part

# ---------------------------------------------------------------- doctors: one person's name written in different ways
# Spelling variants of common given names (Arabic and English): the first is the form every variant is compared as. "Mohamed", "Mohammed",
# "Muhammad" and "محمد" are one name word; the Arabic and English names of one doctor then match each other as well as themselves.
NAME_FAMILIES: tuple[tuple[str, ...], ...] = (
    ("mohamed", "mohammed", "muhammad", "mohammad", "mohamad", "muhammed", "mohamd", "محمد", "mhmd"),
    ("ahmed", "ahmad", "ahmid", "احمد"),
    ("mahmoud", "mahmood", "mahmud", "محمود"),
    ("mostafa", "mustafa", "moustafa", "mostapha", "مصطفي"),
    ("ali", "aly", "علي"),
    ("omar", "umar", "omer", "عمر"),
    ("hassan", "hasan", "حسن"),
    ("hussein", "hussain", "hosein", "husain", "hossein", "حسين"),
    ("ibrahim", "ebrahim", "ibraheem", "ابراهيم"),
    ("ismail", "esmail", "ismael", "ismaeel", "اسماعيل"),
    ("youssef", "yousef", "yusuf", "yosef", "youssif", "يوسف"),
    ("khaled", "khalid", "خالد"),
    ("tarek", "tarik", "tariq", "tareq", "طارق"),
    ("sherif", "sharif", "shereef", "شريف"),
    ("karim", "kareem", "كريم"),
    ("walid", "waleed", "وليد"),
    ("osama", "usama", "اسامه"),
    ("hossam", "hosam", "حسام"),
    ("hany", "hani", "هاني"),
    ("adel", "adil", "عادل"),
    ("wael", "wail", "وائل", "وايل"),
    ("ayman", "aiman", "ايمن"),
    ("gamal", "jamal", "جمال"),
    ("gaber", "jaber", "جابر"),
    ("magdy", "magdi", "majdi", "مجدي"),
    ("samir", "sameer", "سمير"),
    ("sameh", "sameh", "سامح"),
    ("amr", "عمرو"),
    ("nour", "noor", "نور"),
    ("sara", "sarah", "سارة", "ساره"),
    ("fatma", "fatima", "fatimah", "فاطمه"),
    ("mariam", "maryam", "miriam", "مريم"),
    ("heba", "hiba", "هبه"),
    ("reem", "rim", "ريم"),
    ("nermeen", "nermin", "nirmeen", "نرمين"),
    ("abdelrahman", "abdulrahman", "abdurrahman", "abdelrahmane", "عبدالرحمن"),
    ("abdallah", "abdullah", "abdalla", "abdelah", "عبدالله"),
    ("abdelaziz", "abdulaziz", "عبدالعزيز"),
    ("abdelfattah", "abdulfattah", "عبدالفتاح"),
)
NAME_CANON: dict[str, str] = {}
for _family in NAME_FAMILIES:
    for _variant in _family:
        # compared in key form, written as one word ("abd el rahman" is joined by canon_words)
        NAME_CANON.setdefault(key(_variant).replace(" ", ""), key(_family[0]).replace(" ", ""))
del _family, _variant


_ABD_LATIN = frozenset({"abd", "abdel", "abdul", "abdal"})


def canon_words(words: list[str]) -> list[str]:
    """``words`` (key forms) with every spelling of a known given name written as its one form; "abd el rahman", "abdelrahman" and
    "abdulrahman" are one word."""
    out: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in _ABD_LATIN and i + 1 < len(words):
            i += 1
            rest = words[i]
            if rest in ("el", "al", "ul") and i + 1 < len(words):          # "abd el rahman"
                i += 1
                rest = words[i]
            elif rest[:2] in ("el", "al") and len(rest) > 4:                # "abd elrahman"
                rest = rest[2:]
            word = "abdel" + rest
        elif word.startswith(("abdel", "abdul", "abdal")) and len(word) > 6:
            word = "abdel" + word[5:]
        out.append(NAME_CANON.get(word, word))
        i += 1
    return out
