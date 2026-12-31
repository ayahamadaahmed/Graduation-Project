"""One plain line for each value the lab pipeline can name: what it is, and what a value outside the report's range can go with. General
possibilities, never the reason for this patient's result. The values, the ranges and the flags come only from the report.
"""
from __future__ import annotations

from dataclasses import dataclass

from ai_diagnostics.exams import Text


@dataclass(frozen=True)
class Analyte:
    name: Text
    what: Text
    low: Text | None = None
    high: Text | None = None
    words: tuple[str, ...] = ()          # how patients write it (normalised spelling, see followup.norm)


def _a(name_ar, name_en, what_ar, what_en, low=None, high=None, words=()):
    return Analyte(Text(name_ar, name_en), Text(what_ar, what_en), Text(*low) if low else None, Text(*high) if high else None, tuple(words))


_RED_LOW = ("ممكن ييجي مع الأنيميا أو نقص الحديد", "can go with anemia or low iron")
_RED_HIGH = ("ممكن ييجي مع قلة شرب المية أو التدخين", "can go with not drinking enough water or with smoking")
_WHITE = ("خلايا دم بيضا بتشارك في دفاع الجسم", "white blood cells that help the body defend itself")

ANALYTES: dict[str, Analyte] = {
    "hemoglobin": _a("الهيموجلوبين", "hemoglobin", "البروتين اللي بيشيل الأكسجين في الدم", "the protein that carries oxygen in the blood", _RED_LOW, _RED_HIGH,
                     ("هيموجلوبين", "الهيموجلوبين", "هيموغلوبين", "هموجلوبين", "الهموجلوبين", "hemoglobin", "haemoglobin", "hgb", "hb")),
    "rbc": _a("كرات الدم الحمرا (RBC)", "red blood cells (RBC)", "الخلايا اللي جواها الهيموجلوبين", "the cells that hold hemoglobin", _RED_LOW, _RED_HIGH,
              ("rbc", "كرات الدم الحمرا", "كرات الدم الحمراء", "الحمرا")),
    "hematocrit": _a("الهيماتوكريت (HCT)", "hematocrit (HCT)", "نسبة كرات الدم الحمرا في الدم", "the share of the blood made of red cells", _RED_LOW, _RED_HIGH,
                     ("hct", "hematocrit", "هيماتوكريت", "الهيماتوكريت")),
    "mcv": _a("متوسط حجم كرات الدم الحمرا (MCV)", "red cell size (MCV)", "حجم كرات الدم الحمرا", "the average size of the red cells",
              ("ممكن ييجي مع نقص الحديد", "can go with low iron"), ("ممكن ييجي مع نقص فيتامين ب12 أو الفوليك", "can go with low vitamin B12 or folate"), ("mcv",)),
    "mch": _a("متوسط الهيموجلوبين في الخلية (MCH)", "hemoglobin per red cell (MCH)", "كمية الهيموجلوبين في كل خلية حمرا", "how much hemoglobin each red cell holds",
              ("ممكن ييجي مع نقص الحديد", "can go with low iron"), ("ممكن ييجي مع نقص فيتامين ب12 أو الفوليك", "can go with low vitamin B12 or folate"), ("mch",)),
    "mchc": _a("تركيز الهيموجلوبين في الخلية (MCHC)", "hemoglobin concentration (MCHC)", "تركيز الهيموجلوبين جوه الخلايا الحمرا", "how concentrated hemoglobin is in the red cells",
               ("ممكن ييجي مع نقص الحديد", "can go with low iron"), None, ("mchc",)),
    "platelets": _a("الصفايح الدموية (PLT)", "platelets (PLT)", "الخلايا اللي بتساعد الدم يتجلط لما يحصل جرح", "the cells that help the blood clot after a cut",
                    ("ممكن ييجي بعد عدوى فيروسية أو مع بعض الأدوية، والدكتور بيراجعه خصوصًا لو فيه كدمات أو نزيف", "can follow a viral infection or some medicines; a doctor checks it, especially with bruises or bleeding"),
                    ("ممكن ييجي مع التهاب في الجسم أو نقص الحديد", "can go with inflammation or low iron"),
                    ("plt", "platelets", "platelet", "صفايح", "الصفايح", "صفائح", "الصفائح")),
    "wbc": _a("كرات الدم البيضا (WBC)", "white blood cells (WBC)", "الخلايا اللي بتدافع عن الجسم ضد العدوى", "the cells that fight infection",
              ("ممكن ييجي مع عدوى فيروسية أو بعض الأدوية", "can go with a viral infection or some medicines"), ("ممكن ييجي مع عدوى أو التهاب", "can go with an infection or inflammation"),
              ("wbc", "كرات الدم البيضا", "كرات الدم البيضاء", "البيضا")),
    "neutrophils_percent": _a("نسبة الخلايا المتعادلة (Neutrophils)", "neutrophils", *_WHITE, ("ممكن ييجي مع عدوى فيروسية", "can go with a viral infection"),
                              ("ممكن ييجي مع عدوى بكتيرية أو التهاب", "can go with a bacterial infection or inflammation"), ("neutrophils", "neu", "النيتروفيل", "المتعادله")),
    "lymphocytes_percent": _a("نسبة الخلايا الليمفاوية (Lymphocytes)", "lymphocytes", *_WHITE, ("ممكن ييجي مع التوتر أو بعض العدوى", "can go with stress or some infections"),
                              ("ممكن ييجي مع عدوى فيروسية", "can go with a viral infection"), ("lymphocytes", "lym", "ليمفاويه", "الليمفاويه")),
    "monocytes_percent": _a("نسبة الخلايا الوحيدة (Monocytes)", "monocytes", *_WHITE, None, ("ممكن ييجي في فترة التعافي من عدوى", "can appear while recovering from an infection"), ("monocytes",)),
    "eosinophils_percent": _a("نسبة الخلايا الحمضية (Eosinophils)", "eosinophils", *_WHITE, None, ("ممكن ييجي مع الحساسية أو الطفيليات", "can go with allergies or parasites"), ("eosinophils",)),
    "basophils_percent": _a("نسبة الخلايا القاعدية (Basophils)", "basophils", *_WHITE, None, ("ممكن ييجي مع الحساسية", "can go with allergies"), ("basophils",)),
    "lymphocytes_absolute": _a("عدد الخلايا الليمفاوية", "lymphocyte count", *_WHITE, ("ممكن ييجي مع التوتر أو بعض العدوى", "can go with stress or some infections"),
                               ("ممكن ييجي مع عدوى فيروسية", "can go with a viral infection")),
    "granulocytes_absolute": _a("عدد الخلايا المحببة", "granulocyte count", *_WHITE, ("ممكن ييجي مع عدوى فيروسية", "can go with a viral infection"),
                                ("ممكن ييجي مع عدوى أو التهاب", "can go with an infection or inflammation")),
    "esr": _a("سرعة الترسيب (ESR)", "ESR", "مؤشر عام على وجود التهاب في الجسم", "a general sign of inflammation", None,
              ("ممكن ييجي مع التهاب أو عدوى، ومش بيحدد السبب لوحده", "can go with inflammation or an infection, and does not show the cause by itself"),
              ("esr", "سرعه الترسيب", "الترسيب")),
    "fasting_glucose": _a("السكر الصايم", "fasting blood sugar", "مستوى السكر بعد صيام", "the blood sugar level after fasting", ("ممكن ييجي مع صيام طويل أو بعض أدوية السكر", "can go with a long fast or some diabetes medicines"),
                          ("ممكن ييجي مع مقدمات السكر أو السكر، والدكتور بيأكد بتحليل تاني", "can go with prediabetes or diabetes; a doctor confirms with another test"),
                          ("السكر الصايم", "سكر صايم", "fasting glucose", "fbs", "fasting sugar")),
    "random_glucose": _a("السكر العشوائي", "random blood sugar", "مستوى السكر في أي وقت", "the blood sugar level at any time", ("ممكن ييجي مع قلة الأكل", "can go with not eating enough"),
                         ("بيتأثر بالأكل، والدكتور ممكن يطلب سكر صايم أو تراكمي", "is affected by food; a doctor may ask for a fasting sugar or an HbA1c"), ("السكر العشوائي", "سكر عشوائي", "random glucose", "rbs")),
    "glucose": _a("السكر", "blood sugar", "مستوى السكر في الدم", "the sugar level in the blood", ("ممكن ييجي مع قلة الأكل", "can go with not eating enough"),
                  ("بيتأثر بالأكل، والدكتور ممكن يطلب سكر صايم أو تراكمي", "is affected by food; a doctor may ask for a fasting sugar or an HbA1c"), ("السكر", "glucose", "sugar")),
    "hba1c": _a("السكر التراكمي (HbA1c)", "HbA1c", "متوسط السكر في الدم خلال آخر شهرين لـ 3 شهور، ومش بيتأثر بصيام يوم التحليل", "the average blood sugar over the last 2 to 3 months; fasting on the day does not change it", None,
                ("ممكن ييجي مع مقدمات السكر أو السكر، والدكتور هو اللي بيأكد", "can go with prediabetes or diabetes; a doctor confirms it"), ("hba1c", "a1c", "التراكمي", "تراكمي", "السكر التراكمي", "تحليل التراكمي", "الهيموجلوبين السكري", "هيموجلوبين سكري", "glycated hemoglobin", "glycosylated hemoglobin", "el tarakomy", "tarakomy")),
    "total_cholesterol": _a("الكوليسترول الكلي", "total cholesterol", "مجموع الدهون من نوع الكوليسترول في الدم", "all the cholesterol in the blood", None,
                            ("بيتأثر بالأكل والوراثة، وبيتقري مع باقي الدهون", "is affected by food and family history, and is read with the other fats"), ("الكوليسترول", "كوليسترول", "cholesterol", "كوليسترول كلي", "total cholesterol")),
    "ldl": _a("الكوليسترول الضار (LDL)", "LDL cholesterol", "النوع اللي ممكن يترسب في الشرايين", "the type that can build up in the arteries", None,
              ("بيزود مع الوقت احتمال مشاكل الشرايين، والدكتور بيقيّمه مع السن والضغط والتدخين", "raises the risk for the arteries over time; a doctor judges it with age, blood pressure and smoking"), ("ldl", "الضار")),
    "hdl": _a("الكوليسترول النافع (HDL)", "HDL cholesterol", "النوع اللي بيساعد في تنظيف الشرايين", "the type that helps clear the arteries",
              ("ممكن ييجي مع قلة الحركة أو التدخين", "can go with little exercise or smoking"), None, ("hdl", "النافع")),
    "triglycerides": _a("الدهون الثلاثية", "triglycerides", "دهون بيخزن فيها الجسم الطاقة", "fats the body uses to store energy", None,
                        ("بيتأثر بالأكل قبل التحليل والسكريات والوزن", "is affected by food before the test, sugar and weight"), ("الدهون الثلاثيه", "دهون ثلاثيه", "triglycerides", "tg")),
    "vldl": _a("VLDL", "VLDL", "نوع من الدهون بيتحسب غالبًا من الدهون الثلاثية", "a fat usually worked out from the triglycerides", None, ("بيزيد غالبًا مع الدهون الثلاثية", "usually rises with the triglycerides"), ("vldl",)),
    "ldl_hdl_ratio": _a("نسبة الضار للنافع (LDL/HDL)", "LDL/HDL ratio", "مقارنة بين النوعين", "compares the two types"),
    "total_cholesterol_hdl_ratio": _a("نسبة الكلي للنافع", "total cholesterol/HDL ratio", "مقارنة الكوليسترول الكلي بالنافع", "compares total and HDL cholesterol"),
    "tg_hdl_ratio": _a("نسبة الدهون الثلاثية للنافع", "triglycerides/HDL ratio", "مقارنة الدهون الثلاثية بالنافع", "compares triglycerides and HDL cholesterol"),
    "non_hdl_cholesterol": _a("الكوليسترول غير النافع (Non-HDL)", "non-HDL cholesterol", "كل الكوليسترول ماعدا النافع", "all the cholesterol except HDL", None,
                              ("بيتقري مع باقي الدهون", "is read with the other fats"), ("non hdl", "non-hdl")),
    "alt": _a("إنزيم الكبد ALT", "ALT (a liver enzyme)", "إنزيم موجود جوه خلايا الكبد", "an enzyme found in liver cells", None,
              ("ممكن ييجي مع دهون الكبد أو بعض الأدوية أو التهاب في الكبد", "can go with a fatty liver, some medicines or liver inflammation"), ("alt", "sgpt")),
    "ast": _a("إنزيم الكبد AST", "AST (a liver enzyme)", "إنزيم موجود في الكبد والعضلات", "an enzyme found in the liver and the muscles", None,
              ("ممكن ييجي مع مجهود عضلي أو مشكلة في الكبد", "can go with hard exercise or a liver problem"), ("ast", "sgot")),
    "alp": _a("إنزيم ALP", "ALP", "إنزيم موجود في الكبد والعضم", "an enzyme found in the liver and the bones",
              ("غالبًا مالوش أهمية كبيرة لوحده، والدكتور بيراجعه مع باقي التحليل", "often means little by itself; a doctor reads it with the rest"),
              ("ممكن ييجي مع القنوات المرارية أو العضم، وبيزيد طبيعي في فترة النمو", "can go with the bile ducts or the bones, and is naturally higher while growing"), ("alp", "الفوسفاتيز")),
    "total_bilirubin": _a("الصفرا الكلية (Bilirubin)", "total bilirubin", "مادة صفرا بتطلع من تكسير كرات الدم القديمة والكبد بيخرجها", "a yellow substance from old red cells that the liver clears", None,
                          ("ممكن ييجي مع الكبد أو القنوات المرارية أو تكسير الدم", "can go with the liver, the bile ducts or the breakdown of red cells"), ("bilirubin", "الصفرا", "بيليروبين", "البيليروبين")),
    "direct_bilirubin": _a("الصفرا المباشرة", "direct bilirubin", "جزء الصفرا اللي الكبد جهزه للخروج", "the part of bilirubin the liver has processed", None, ("ممكن ييجي مع القنوات المرارية أو الكبد", "can go with the bile ducts or the liver")),
    "indirect_bilirubin": _a("الصفرا غير المباشرة", "indirect bilirubin", "جزء الصفرا قبل ما الكبد يجهزه", "the part of bilirubin before the liver processes it", None, ("ممكن ييجي مع تكسير كرات الدم", "can go with the breakdown of red cells")),
    "albumin": _a("الألبومين", "albumin", "أهم بروتين بيصنعه الكبد", "the main protein the liver makes", ("ممكن ييجي مع التغذية أو الكبد أو الكلى", "can go with nutrition, the liver or the kidneys"),
                  ("ممكن ييجي مع قلة شرب المية", "can go with not drinking enough water"), ("albumin", "الالبومين", "البومين")),
    "total_protein": _a("البروتين الكلي", "total protein", "مجموع البروتينات في الدم", "all the proteins in the blood", ("ممكن ييجي مع التغذية أو الكبد أو الكلى", "can go with nutrition, the liver or the kidneys"),
                        ("ممكن ييجي مع قلة شرب المية أو التهاب", "can go with not drinking enough water or inflammation"), ("total protein", "البروتين")),
    "globulin": _a("الجلوبيولين", "globulin", "بروتينات منها الأجسام المضادة", "proteins that include antibodies", None, ("ممكن ييجي مع التهاب أو عدوى", "can go with inflammation or an infection"), ("globulin", "الجلوبيولين")),
    "ag_ratio": _a("نسبة الألبومين للجلوبيولين", "albumin/globulin ratio", "مقارنة بين نوعين من البروتين", "compares two kinds of protein"),
    "creatinine": _a("الكرياتينين", "creatinine", "مادة بتطلع من العضلات والكلى بتخرجها، فبتوري شغل الكلى", "a waste from the muscles that the kidneys clear, so it shows how they work",
                     ("ممكن ييجي مع قلة الكتلة العضلية", "can go with less muscle"), ("ممكن ييجي مع قلة شرب المية أو مجهود زيادة أو ضعف في شغل الكلى", "can go with not drinking enough water, hard exercise or weaker kidney function"),
                     ("creatinine", "كرياتينين", "الكرياتينين", "كرياتنين", "الكرياتنين")),
    "egfr": _a("معدل ترشيح الكلى (eGFR)", "eGFR", "تقدير لسرعة تنقية الكلى للدم", "an estimate of how fast the kidneys filter the blood",
               ("ممكن ييجي مع ضعف في شغل الكلى، والدكتور بيتابعه مع الكرياتينين", "can go with weaker kidney function; a doctor follows it with creatinine"), None, ("egfr", "gfr", "ترشيح")),
    "bun": _a("نيتروجين اليوريا (BUN)", "blood urea nitrogen (BUN)", "ناتج البروتين اللي الكلى بتخرجه", "a waste from protein that the kidneys clear", ("ممكن ييجي مع قلة البروتين في الأكل", "can go with little protein in food"),
              ("ممكن ييجي مع قلة شرب المية أو أكل بروتين كتير أو شغل الكلى", "can go with not drinking enough water, a lot of protein or the kidneys"), ("bun",)),
    "urea": _a("اليوريا", "urea", "ناتج البروتين اللي الكلى بتخرجه", "a waste from protein that the kidneys clear", ("ممكن ييجي مع قلة البروتين في الأكل", "can go with little protein in food"),
               ("ممكن ييجي مع قلة شرب المية أو أكل بروتين كتير أو شغل الكلى", "can go with not drinking enough water, a lot of protein or the kidneys"), ("urea", "اليوريا", "يوريا")),
}
for _key, _name in (("rdw", "RDW"), ("rdw_cv", "RDW-CV"), ("rdw_sd", "RDW-SD")):
    ANALYTES[_key] = _a(f"اختلاف أحجام كرات الدم الحمرا ({_name})", f"red cell size variation ({_name})", "بيوضح قد إيه أحجام الخلايا الحمرا مختلفة عن بعض", "how different the red cells are in size", None,
                        ("ممكن ييجي مع نقص الحديد أو الفيتامينات", "can go with low iron or vitamins"), (_name.lower(),))


# Values the lab pipeline reads but has no name of its own for (it never compares them): only what they are, by the name printed on the report.
_PRINTED: tuple[tuple[str, Analyte], ...] = (
    (r"potassium|k\+?", _a("البوتاسيوم (K)", "potassium (K)", "ملح مهم لشغل العضلات والقلب", "a salt the muscles and the heart need", words=("بوتاسيوم", "البوتاسيوم", "potassium"))),
    (r"sodium|na\+?", _a("الصوديوم (Na)", "sodium (Na)", "ملح بيساعد في توازن المية في الجسم", "a salt that helps balance the body's water", words=("صوديوم", "الصوديوم", "sodium"))),
    (r"(?:total |ionized )?calcium|ca(?:\+\+)?", _a("الكالسيوم (Ca)", "calcium (Ca)", "معدن مهم للعضم والعضلات", "a mineral the bones and muscles need", words=("كالسيوم", "الكالسيوم", "calcium"))),
    (r"chloride|cl-?", _a("الكلوريد (Cl)", "chloride (Cl)", "ملح بيتقري مع الصوديوم والبوتاسيوم", "a salt read together with sodium and potassium", words=("كلوريد", "الكلوريد", "chloride"))),
    (r"(?:inorganic )?phosph(?:orus|ate)", _a("الفوسفور", "phosphorus", "معدن بيشتغل مع الكالسيوم في العضم", "a mineral that works with calcium in the bones", words=("فوسفور", "الفوسفور", "phosphorus"))),
    (r"magnesium|mg", _a("الماغنسيوم", "magnesium", "معدن مهم للعضلات والأعصاب", "a mineral the muscles and nerves need", words=("ماغنسيوم", "الماغنسيوم", "magnesium"))),
    (r"uric acid", _a("حمض اليوريك", "uric acid", "مادة بتطلع من تكسير البروتين وبتخرج مع البول", "a waste from breaking down protein that leaves with the urine", words=("يوريك", "اليوريك", "حمض اليوريك", "uric acid"))),
    (r"(?:estimated )?average glucose|eag", _a("متوسط السكر التقديري (eAG)", "estimated average glucose (eAG)", "رقم محسوب من السكر التراكمي", "a number worked out from HbA1c", words=("eag", "average glucose", "متوسط السكر"))),
    (r"(?:hb ?a1c|hemoglobin a1c) ifcc", _a("السكر التراكمي بوحدة mmol/mol (HbA1c IFCC)", "HbA1c in mmol/mol (IFCC)", "نفس معنى السكر التراكمي بوحدة تانية", "the same HbA1c in another unit")),
    (r"rdw(?: cv| sd)?", _a("تفاوت حجم كرات الدم الحمرا (RDW)", "red cell size variation (RDW)", "بيوري قد إيه كرات الدم الحمرا أحجامها مختلفة", "how much the red cells differ in size", words=("rdw",))),
    (r"mpv", _a("متوسط حجم الصفايح (MPV)", "average platelet size (MPV)", "حجم الصفايح الدموية", "the average size of the platelets", words=("mpv",))),
    (r"c reactive protein|crp", _a("بروتين الالتهاب (CRP)", "C-reactive protein (CRP)", "مؤشر عام على وجود التهاب في الجسم", "a general sign of inflammation", words=("crp", "c reactive"))),
    (r"tsh|thyroid stimulating hormone", _a("هرمون TSH", "TSH", "هرمون بينظم شغل الغدة الدرقية", "a hormone that controls the thyroid", words=("tsh",))),
    (r"ferritin", _a("مخزون الحديد (Ferritin)", "ferritin", "بيوري مخزون الحديد في الجسم", "shows the body's store of iron", words=("ferritin", "فيريتين", "مخزون الحديد"))),
    (r"(?:25 oh |25 hydroxy )?vitamin d3?", _a("فيتامين د", "vitamin D", "فيتامين مهم للعضم", "a vitamin the bones need", words=("فيتامين د", "vitamin d"))),
    (r"vitamin b ?12", _a("فيتامين ب12", "vitamin B12", "فيتامين مهم للدم والأعصاب", "a vitamin the blood and nerves need", words=("فيتامين ب12", "b12"))),
)


def printed_as(raw_name: str) -> Analyte | None:
    """The glossary entry of a name as a report prints it ("SERUM POTASSIUM", "Uric Acid (Serum)"); None when it is not surely one of them."""
    import re

    text = " ".join(re.sub(r"[^a-z0-9+]+", " ", raw_name.casefold()).split())
    text = " ".join(w for w in text.split() if w not in ("serum", "s", "plasma", "blood", "level", "total") or text == w)
    return next((known for pattern, known in _PRINTED if re.fullmatch(pattern, text)), None)
