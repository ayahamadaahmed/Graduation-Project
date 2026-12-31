"""What each examination is called, what each finding means in plain words, and which specialty to see. Fixed sentences: the finding itself
always comes from the specialised model, never from here.

``Finding.said`` follows the examination's name ("دي أشعة رنين ..., و" + said). ``means`` explains the term. ``limit`` is what this result cannot
tell. Nothing here is a diagnosis, and no sentence says that an examination is normal in general: each model looks for a few findings only.
"""
from __future__ import annotations

from dataclasses import dataclass, field

RADIOLOGY = ("brain_mri", "chest_xray", "kidney_ct")
LAB = "lab_report"
EXAM_TYPES = (*RADIOLOGY, LAB)


@dataclass(frozen=True)
class Text:
    ar: str
    en: str

    def __call__(self, language: str) -> str:
        return self.en if language == "en" else self.ar


@dataclass(frozen=True)
class Finding:
    key: str
    name: Text                         # the term, as a patient may ask about it
    said: Text                         # the preliminary result
    means: Text | None                 # what the term is
    limit: Text                        # what the result cannot tell, and the natural next step
    seen: bool = True                  # the model saw something to follow up (False: it did not)
    words: tuple[str, ...] = ()        # how patients write the term (normalised spelling, see followup.norm)


@dataclass(frozen=True)
class Exam:
    key: str
    name: Text
    this_is: Text
    looks_for: Text                    # what the automatic reading covers
    specialty: Text                    # the doctor to see
    search: str                        # the specialty as the booking agent's catalog calls it
    findings: dict[str, Finding] = field(default_factory=dict)
    words: tuple[str, ...] = ()


_SHOW = Text("الأفضل تعرض الأشعة على دكتور متخصص عشان تتأكد وتطمن.", "It's best to have a specialist look at the scan so you can be sure.")

BRAIN = Exam(
    "brain_mri", Text("أشعة الرنين على المخ", "brain MRI"), Text("دي أشعة رنين مغناطيسي على المخ", "This is a brain MRI"),
    Text("علامات الأورام في المخ والغدة النخامية", "signs of a tumor in the brain or the pituitary gland"),
    Text("مخ وأعصاب", "neurology"), "مخ وأعصاب",
    {
        "notumor": Finding(
            "notumor", Text("No Tumor (مفيش علامات ورم)", "No tumor"),
            Text("النتيجة المبدئية بتشير لعدم وجود علامات على ورم.", "the preliminary result does not show signs of a tumor."),
            Text("«No Tumor» معناها إن القراءة المبدئية للأشعة ما ظهرش فيها شكل يدل على ورم. ده مش معناه إن كل حاجة تانية في المخ اتراجعت.",
                 "\"No tumor\" means the preliminary reading did not show a pattern that suggests a tumor. It does not mean everything else in the "
                 "brain was checked."),
            _SHOW, seen=False, words=("no tumor", "no tumour", "notumor", "مفيش ورم", "لا يوجد ورم", "عدم وجود ورم")),
        "glioma": Finding(
            "glioma", Text("الجليوما (Glioma)", "glioma"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود ورم من نوع اسمه جليوما (Glioma).", "the preliminary result suggests a possible type of tumor called a glioma."),
            Text("الجليوما اسم لمجموعة أورام بتبدأ من الخلايا اللي بتدعم الأعصاب في المخ، وليها أنواع ودرجات مختلفة عن بعض.",
                 "Glioma is a name for a group of tumors that start in the cells that support the nerves in the brain. There are several types and grades, "
                 "and they differ a lot."),
            Text("الصورة لوحدها مش بتأكد وجوده ولا بتحدد نوعه أو درجته، فمهم دكتور مخ وأعصاب يشوف الأشعة كاملة في أقرب وقت.",
                 "The image alone cannot confirm it or tell its type or grade, so a neurologist should see the full scan as soon as possible."),
            words=("glioma", "جليوما", "جلیوما", "غليوما", "ورم دبقي")),
        "meningioma": Finding(
            "meningioma", Text("المينينجيوما (Meningioma)", "meningioma"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود ورم اسمه مينينجيوما (Meningioma).", "the preliminary result suggests a possible tumor called a meningioma."),
            Text("المينينجيوما ورم بيبدأ من الأغشية اللي مغطية المخ، مش من المخ نفسه. أغلب الحالات منه بتكون حميدة وبتكبر ببطء.",
                 "A meningioma starts in the membranes that cover the brain, not in the brain itself. Most of them are benign and grow slowly."),
            Text("بس الصورة لوحدها مش بتأكد وجوده ولا بتحدد طبيعته، فمهم دكتور مخ وأعصاب يشوف الأشعة كاملة قريب.",
                 "Still, the image alone cannot confirm it or tell its nature, so a neurologist should see the full scan soon."),
            words=("meningioma", "مينينجيوما", "مننجيوما", "منينجيوما", "ميننجيوما", "مينجيوما", "ورم سحائي", "الورم السحائي")),
        "pituitary": Finding(
            "pituitary", Text("ورم الغدة النخامية", "pituitary tumor"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود ورم في الغدة النخامية.", "the preliminary result suggests a possible tumor in the pituitary gland."),
            Text("الغدة النخامية غدة صغيرة موجودة في قاعدة المخ وبتنظم هرمونات مهمة في الجسم. أغلب أورامها بتكون حميدة.",
                 "The pituitary is a small gland at the base of the brain that controls important hormones. Most of its tumors are benign."),
            Text("عشان نتأكد، محتاجين دكتور مخ وأعصاب يشوف الأشعة كاملة، وممكن يطلب تحليل هرمونات أو رأي دكتور غدد صماء.",
                 "To be sure, a neurologist should see the full scan, and may ask for hormone tests or an endocrinologist's opinion."),
            words=("pituitary", "نخاميه", "النخاميه", "الغده النخاميه")),
    },
    words=("رنين", "الرنين", "mri", "اشعه المخ", "brain"))

CHEST = Exam(
    "chest_xray", Text("أشعة الصدر", "chest X-ray"), Text("دي أشعة عادية (إكس راي) على الصدر", "This is a chest X-ray"),
    Text("علامات الالتهاب الرئوي", "signs of pneumonia"), Text("صدرية", "chest medicine (pulmonology)"), "صدر",
    {
        "normal": Finding(
            "normal", Text("عدم وجود علامات التهاب رئوي", "no signs of pneumonia"),
            Text("النتيجة المبدئية ما ظهرش فيها علامات واضحة على التهاب رئوي.", "the preliminary result does not show clear signs of pneumonia."),
            Text("كلمة «Normal» هنا معناها بس إن القراءة المبدئية ما لقتش علامات التهاب رئوي، ومش بتغطي كل مشاكل الصدر.",
                 "\"Normal\" here only means that the preliminary reading found no signs of pneumonia. It does not cover every chest problem."),
            Text("لو فيه كحة مستمرة أو سخونية أو نهجان، الأفضل دكتور صدرية يشوف الأشعة ويكشف.",
                 "If there is a lasting cough, a fever or shortness of breath, it's best to have a chest doctor look at the X-ray and examine you."),
            seen=False, words=("normal",)),
        "pneumonia": Finding(
            "pneumonia", Text("الالتهاب الرئوي (Pneumonia)", "pneumonia"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود التهاب رئوي.", "the preliminary result suggests possible pneumonia."),
            Text("الالتهاب الرئوي هو التهاب في جزء من الرئة، غالبًا بسبب عدوى، وممكن ييجي معاه كحة وسخونية ونهجان.",
                 "Pneumonia is an inflammation of part of the lung, usually caused by an infection. It can come with a cough, a fever and shortness of breath."),
            Text("الدكتور هو اللي بيأكده بالكشف، فالأفضل تروح لدكتور صدرية قريب. ولو النفس صعب بشكل شديد، روح الطوارئ على طول.",
                 "A doctor confirms it by examining you, so see a chest doctor soon. If breathing is very difficult, go to the emergency room right away."),
            words=("pneumonia", "التهاب رئوي", "الالتهاب الرئوي", "التهاب الرئه", "نيمونيا")),
    },
    words=("اشعه الصدر", "اشعه صدر", "على الصدر", "chest", "x-ray", "xray", "x ray", "اكس راي"))

KIDNEY = Exam(
    "kidney_ct", Text("الأشعة المقطعية على الكلى", "kidney CT"), Text("دي أشعة مقطعية على الكلى", "This is a CT scan of the kidneys"),
    Text("الحصوات والأكياس والكتل في الكلى", "stones, cysts and masses in the kidneys"), Text("مسالك بولية", "urology"), "مسالك بولية",
    {
        "normal": Finding(
            "normal", Text("عدم وجود حصوة أو كيس أو كتلة ظاهرة", "no visible stone, cyst or mass"),
            Text("النتيجة المبدئية ما ظهرش فيها حصوة أو كيس أو كتلة في الكلى.", "the preliminary result does not show a stone, a cyst or a mass in the kidney."),
            Text("كلمة «Normal» هنا معناها بس إن القراءة المبدئية ما لقتش حصوة أو كيس أو كتلة، ومش بتقيس وظيفة الكلى نفسها.",
                 "\"Normal\" here only means that the preliminary reading found no stone, cyst or mass. It does not measure how well the kidneys work."),
            Text("لو فيه ألم في الجنب أو أعراض مستمرة، الأفضل دكتور مسالك يشوف الأشعة كاملة.",
                 "If there is pain in the side or lasting symptoms, it's best to have a urologist look at the full scan."),
            seen=False, words=("normal",)),
        "stone": Finding(
            "stone", Text("حصوة الكلى", "kidney stone"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود حصوة في الكلى.", "the preliminary result suggests a possible kidney stone."),
            Text("الحصوة تجمّع صلب من الأملاح والمعادن، وممكن تسبب مغص أو ألم في الجنب، وأوقات بتكون من غير أعراض.",
                 "A stone is a hard build-up of salts and minerals. It can cause cramps or pain in the side, and sometimes causes no symptoms."),
            Text("الصورة دي مش بتحدد حجمها ولا مكانها بالظبط، وده اللي دكتور المسالك بيبني عليه الخطوة الجاية. ولو فيه ألم شديد أو سخونية، الأفضل "
                 "الكشف يكون النهارده.",
                 "This reading does not give its size or exact place, which is what a urologist needs to decide the next step. With severe pain or a "
                 "fever, it's best to be seen today."),
            words=("stone", "kidney stone", "حصوه", "الحصوه", "حصوات", "حصاوي")),
        "cyst": Finding(
            "cyst", Text("كيس الكلى", "kidney cyst"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود كيس على الكلى.", "the preliminary result suggests a possible cyst on the kidney."),
            Text("الكيس تجويف صغير جواه سائل. الأكياس البسيطة شائعة جدًا وأغلبها مش بيسبب مشاكل، وفيه أنواع محتاجة متابعة.",
                 "A cyst is a small pocket filled with fluid. Simple cysts are very common and most cause no problem, while some types need follow-up."),
            Text("نوع الكيس بيحدده الدكتور من الأشعة كاملة، فالأفضل تعرضها على دكتور مسالك.",
                 "A doctor tells the type from the full scan, so it's best to show it to a urologist."),
            words=("cyst", "كيس", "الكيس", "اكياس", "تكيس")),
        "tumor": Finding(
            "tumor", Text("كتلة في الكلى", "kidney mass"),
            Text("النتيجة المبدئية بتشير لاحتمال وجود كتلة في الكلى.", "the preliminary result suggests a possible mass in the kidney."),
            Text("كلمة كتلة معناها إن فيه جزء شكله مختلف عن نسيج الكلى حواليه. مش كل كتلة سرطان، وفيه أنواع حميدة.",
                 "A mass means an area that looks different from the kidney tissue around it. Not every mass is cancer, and some types are benign."),
            Text("الصورة لوحدها مش بتحدد نوعها، فمهم دكتور مسالك يشوف الأشعة كاملة في أقرب وقت.",
                 "The image alone cannot tell what kind it is, so a urologist should see the full scan as soon as possible."),
            words=("tumor", "tumour", "mass", "كتله", "الكتله", "ورم", "الورم")),
    },
    words=("مقطعيه", "المقطعيه", "اشعه الكلى", "اشعه الكلي", "على الكلي", "kidney", "ct"))

LAB_EXAM = Exam(
    LAB, Text("التحليل", "lab report"), Text("ده تقرير تحاليل معمل", "This is a lab report"),
    Text("القيم المكتوبة في التقرير مقارنة بالمعدل المكتوب جنبها", "the values printed on the report against the ranges printed beside them"),
    Text("باطنة", "internal medicine"), "باطنة", {}, words=("تحليل", "التحليل", "تحاليل", "التحاليل", "lab", "blood test"))

EXAMS = {exam.key: exam for exam in (BRAIN, CHEST, KIDNEY, LAB_EXAM)}

# the panels the lab pipeline recognises: name, and the doctor to see when something is outside its range
PANELS: dict[str, tuple[Text, Text, str]] = {
    "cbc": (Text("صورة دم كاملة", "a complete blood count (CBC)"), Text("باطنة", "internal medicine"), "باطنة"),
    "glycemic": (Text("تحليل سكر", "a blood sugar test"), Text("سكر وغدد صماء أو باطنة", "endocrinology or internal medicine"), "غدد صماء"),
    "lipid": (Text("تحليل دهون الدم", "a lipid (cholesterol) profile"), Text("باطنة أو قلب", "internal medicine or cardiology"), "باطنة"),
    "liver": (Text("تحليل وظائف الكبد", "a liver function test"), Text("باطنة أو كبد وجهاز هضمي", "internal medicine or hepatology"), "باطنة"),
    "renal": (Text("تحليل وظائف الكلى", "a kidney function test"), Text("باطنة أو كلى", "internal medicine or nephrology"), "باطنة"),
}


def finding_of(exam_type: str, classification: str | None) -> Finding | None:
    exam = EXAMS.get(exam_type)
    key = "".join(ch for ch in str(classification or "").lower() if ch.isalpha())
    return exam.findings.get({"notumor": "notumor", "nontumor": "notumor"}.get(key, key)) if exam else None
