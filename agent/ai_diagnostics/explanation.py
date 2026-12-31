"""What the patient is told, composed in code from the structured result: the examination, the preliminary result in plain words, the values
outside the report's own ranges, and the answers to follow-up questions.

Every answer is a ``Draft``: a complete, safe text (used as it is when no language model can be used) with the facts a model may reword
(``ai_diagnostics.writer``). Findings, values, ranges and flags come from the result only. No model name, version, score or timing is here.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ai_diagnostics.exams import EXAMS, LAB, PANELS, Text, finding_of
from ai_diagnostics.followup import Asked, finding_named
from ai_diagnostics.lab_terms import ANALYTES, Analyte, printed_as
from ai_diagnostics.records import Conversation, ExamRecord, LabValue

LINES = 10
ABSENT = {"kidney": Text("الكلى", "the kidneys"), "liver": Text("الكبد", "the liver"), "fats": Text("دهون الدم", "blood fats"), "sugar": Text("السكر", "blood sugar"),
          "blood": Text("صورة الدم", "the blood count"), "chest": Text("الصدر", "the chest"), "brain": Text("المخ", "the brain")}


@dataclass
class Draft:
    text: str
    kind: str = "explain"
    facts: dict[str, Any] = field(default_factory=dict)          # what a model may use, besides the text itself
    values: list[tuple[str, str]] = field(default_factory=list)  # (value as written, "low" or "high"): each must stay, with its direction
    tentative: bool = False                                      # a finding is named: the answer must say it is only possible
    exams: tuple[int, ...] = ()
    topic: str | None = None
    fixed: bool = False                                          # never reworded (questions of the assistant, refusals)
    look_up: str | None = None                                   # what to look for in the medical information, when it can add something
    offers: tuple[str, ...] = ()                                 # the specialties a "yes" would book


def pick(language: str, ar: str, en: str) -> str:
    return en if language == "en" else ar


def number(value: float | int | None) -> str:
    if value is None:
        return ""
    return f"{value:g}" if abs(value) < 1e6 and float(value) == round(float(value), 4) and "e" not in f"{value:g}" else str(int(value) if float(value).is_integer() else value)


def range_of(value: LabValue, language: str) -> str:
    low, high = value.reference_min, value.reference_max
    if low is not None and high is not None:
        return pick(language, f"من {number(low)} لـ {number(high)}", f"{number(low)} to {number(high)}")
    if high is not None:
        return pick(language, f"لحد {number(high)}", f"up to {number(high)}")
    if low is not None:
        return pick(language, f"من {number(low)} وطالع", f"{number(low)} or more")
    return value.reference_text or ""


def analyte_of(value: LabValue) -> Analyte | None:
    return ANALYTES.get(value.canonical_name or "") or (None if value.canonical_name else printed_as(value.raw_name))


def name_of(value: LabValue, language: str) -> str:
    known = analyte_of(value)
    return known.name(language) if known else value.raw_name


def _measured(value: LabValue) -> str:
    unit = value.unit or ""
    return number(value.value) + (unit if unit == "%" else f" {unit}" if unit else "")


def _direction(flag: str, language: str) -> str:
    return pick(language, {"low": "أقل من", "high": "أعلى من"}[flag], {"low": "below", "high": "above"}[flag])


def value_line(value: LabValue, language: str, *, what: bool = True) -> str:
    known, limits = analyte_of(value), range_of(value, language)
    name = name_of(value, language) + (f" - {known.what(language)}" if what and known else "")
    if value.flag in ("low", "high"):
        said = pick(language, f"، {_direction(value.flag, language)} المعدل", f", {_direction(value.flag, language)} the range")
    else:
        said = pick(language, "، جوه المعدل", ", within the range") if value.flag == "normal" else ""
    measured = f": {_measured(value)}" if value.value is not None else ""
    if not said and measured and value.reference_text and len(value.reference_text) <= 120 and any(c.isdigit() for c in value.reference_text):      # not compared: the report's own words, as they are printed
        return f"{name}{measured}" + pick(language, f" (المكتوب جنبها في التقرير: {value.reference_text})", f" (printed beside it: {value.reference_text})") + "."
    return f"{name}{measured}{said}" + (f" ({limits})" if limits and said else "") + "."


def panels_of(exam: ExamRecord) -> list[str]:
    named = [str(v.panel or "").lower() for v in exam.values if v.panel]
    found = [p for p in PANELS if p in named]
    return found or [p for p in PANELS if p == str(exam.document_type or "").lower()]


def title(exam: ExamRecord, language: str) -> str:
    """What the examination is called: "أشعة الصدر", "صورة دم كاملة"."""
    if exam.exam_type != LAB:
        return EXAMS[exam.exam_type].name(language)
    panels = panels_of(exam)
    return pick(language, " و", " and ").join(PANELS[p][0](language) for p in panels) if panels else pick(language, "تحليل معمل", "a lab report")


def specialty(exam: ExamRecord, language: str, about: str | None = None) -> tuple[str, str]:
    """(the doctor to see, the specialty as the booking agent searches it). ``about``: the panel of the report the patient asks about."""
    if exam.exam_type != LAB:
        return EXAMS[exam.exam_type].specialty(language), EXAMS[exam.exam_type].search
    if about in PANELS and about in panels_of(exam):
        return PANELS[about][1](language), PANELS[about][2]
    out = {str(v.panel or "").lower() for v in exam.abnormal}
    panel = next((p for p in panels_of(exam) if p in out), None) or next(iter(panels_of(exam)), None)
    return (PANELS[panel][1](language), PANELS[panel][2]) if panel else (EXAMS[LAB].specialty(language), EXAMS[LAB].search)


# ------------------------------------------------------------------------------------------------ one examination
def _possible(values: Sequence[LabValue], language: str) -> list[str]:
    """What values outside the range can go with; the same possibility is said once for all the values it fits."""
    groups: dict[tuple[str, str], list[LabValue]] = {}
    for value in values:
        known = analyte_of(value)
        text = (known.low if value.flag == "low" else known.high) if known else None
        if text is not None:
            groups.setdefault((value.flag, text(language)), []).append(value)
    lines = []
    for (flag, text), found in groups.items():
        named = pick(language, " و", " and ").join(name_of(v, language) for v in found) if len(found) <= 3 else pick(language, "القيم دي", "these values")
        lines.append(pick(language, f"{'نقص' if flag == 'low' else 'ارتفاع'} {named} {text}.", f"{'Low' if flag == 'low' else 'High'} {named} {text}."))
    return lines


def _lab(exam: ExamRecord, language: str) -> Draft:
    abnormal, normal = exam.abnormal, [v for v in exam.values if v.flag == "normal"]
    unknown = [v for v in exam.values if v.flag == "unknown" or (v.flag in ("low", "high") and v.value is None)]
    this = title(exam, language)
    doctor, _ = specialty(exam, language)
    parts: list[str] = []
    lead = pick(language, f"التحليل ده {this}" if panels_of(exam) else "ده تقرير تحاليل معمل", f"This is {this}")
    if abnormal:
        directions = {v.flag for v in abnormal}
        where = pick(language, "برّه" if len(directions) > 1 else "أقل من" if directions == {"low"} else "أعلى من", "outside" if len(directions) > 1 else "below" if directions == {"low"} else "above")
        if len(abnormal) == 1:
            parts.append(pick(language, f"{lead}. فيه قيمة واحدة {where} المعدل المكتوب في التقرير:", f"{lead}. One value is {where} the range printed on the report:"))
        else:
            parts.append(pick(language, f"{lead}. فيه {len(abnormal)} قيم {where} المعدل المكتوب في التقرير، وده معنى كل واحدة:" if len(abnormal) > 2 else f"{lead}. فيه قيمتين {where} المعدل المكتوب في التقرير، وده معنى كل واحدة:",
                              f"{lead}. {len(abnormal)} values are {where} the range printed on the report. Here is what each one means:"))
        parts.append("\n".join(f"• {value_line(v, language)}" for v in abnormal[:LINES]))
        if len(abnormal) > LINES:
            parts.append(pick(language, "وكمان برّه المعدل: ", "Also outside the range: ") + "، ".join(value_line(v, language, what=False).rstrip(".") for v in abnormal[LINES:]) + ".")
        parts += [" ".join(_possible(abnormal, language))]
        if normal:
            parts.append(pick(language, "باقي القيم اللي قدرت أقارنها جوه المعدل المكتوب.", "The other values I could compare are within the printed range."))
    elif normal:
        parts.append(pick(language, f"{lead}. القيم اللي قدرت أقارنها كلها جوه المعدل المكتوب في التقرير.", f"{lead}. All the values I could compare are within the ranges printed on the report."))
    read = [v for v in unknown if v.value is not None]                       # read from the report, but without a range that is sure: shown, never judged
    if read:
        if abnormal or normal:
            parts.append(pick(language, "وفيه قيم مقارنتها بالمعدل مش مؤكدة عندي، فدي زي ما هي مكتوبة في التقرير من غير رأي مني:", "I could not compare these values reliably, so here they are as printed on the report, without an opinion:"))
        else:
            parts.append(pick(language, f"{lead}. مقارنة الأرقام بالمعدل مش مؤكدة عندي، فدي زي ما هي مكتوبة في التقرير من غير رأي مني:", f"{lead}. These are the numbers as printed on the report; I could not compare them reliably with a range from the image:"))
        parts.append("\n".join(f"• {value_line(v, language)}" for v in read[:LINES]))
        if len(read) > LINES:
            parts.append("، ".join(f"{name_of(v, language)}: {_measured(v)}" for v in read[LINES:]) + ".")
    elif not abnormal and not normal:
        parts.append(pick(language, f"{lead}، بس الأرقام مش واضحة في الصورة.", f"{lead}, but its numbers are not clear in the image."))
    if exam.unreadable or len(read) < len(unknown):
        parts.append(pick(language, "وفيه قيم مش مقروءة في الصورة، فمش هقول رأي فيها.", "Some values could not be read from the image, so I will not comment on them."))
    if abnormal:
        parts.append(pick(language, f"الأرقام دي بتتفهم مع الأعراض والتاريخ المرضي، فالأفضل تعرضها على دكتور {doctor}.", f"These numbers make sense only together with symptoms and medical history, so it's best to show them to a doctor in {doctor}."))
    elif read and not normal:
        parts.append(pick(language, f"الأرقام لوحدها مش بتقول النتيجة، فالأفضل دكتور {doctor} يشوف التقرير.", f"The numbers alone do not give the answer, so it's best to have a doctor in {doctor} see the report."))
    else:
        parts.append(pick(language, "لو فيه أعراض مستمرة، الأفضل تعرض التحليل على دكتور.", "If there are lasting symptoms, it's best to show the report to a doctor."))
    facts = {"examination": this, "outside_the_report_range": [_fact(v, language) for v in abnormal], "within_the_report_range": [name_of(v, language) for v in normal],
             "as_printed_not_compared": [_fact(v, language) for v in read], "doctor_to_see": doctor}
    return Draft("\n\n".join(p for p in parts if p), "explain", facts, [(number(v.value), v.flag) for v in (*abnormal[:LINES], *read[:LINES])], exams=(exam.number,))


def _fact(value: LabValue, language: str) -> dict[str, Any]:
    known = analyte_of(value)
    possible = (known.low if value.flag == "low" else known.high if value.flag == "high" else None) if known else None
    return {"name": name_of(value, language), "value": number(value.value), "unit": value.unit, "report_range": range_of(value, language) or None, "is": {"low": "below the range", "high": "above the range", "normal": "within the range"}.get(value.flag, "not compared"),
            **({"what_it_is": known.what(language)} if known else {}), **({"can_go_with": possible(language)} if possible else {})}


def _scan(exam: ExamRecord, language: str) -> Draft:
    kind, finding = EXAMS[exam.exam_type], finding_of(exam.exam_type, exam.classification)
    if finding is None:                                                      # a class this version does not know: said, never guessed
        return Draft(pick(language, f"{kind.this_is.ar}، بس مقدرتش أطلع منها نتيجة واضحة أشرحها. الأفضل دكتور {kind.specialty.ar} يشوفها.",
                          f"{kind.this_is.en}, but I could not get a clear result to explain. It's best to have a doctor in {kind.specialty.en} look at it."), fixed=True, exams=(exam.number,))
    first = pick(language, f"{kind.this_is.ar}، و{finding.said.ar}", f"{kind.this_is.en}, and {finding.said.en}")
    parts = [first, *([finding.means(language)] if finding.seen and finding.means else []), finding.limit(language)]
    facts = {"examination": kind.name(language), "preliminary_result": finding.said(language), "the_reading_covers_only": kind.looks_for(language),
             **({"what_the_term_means": finding.means(language)} if finding.means else {}), "limits_and_next_step": finding.limit(language), "doctor_to_see": kind.specialty(language)}
    return Draft(" ".join(parts), "explain", facts, tentative=True, exams=(exam.number,))


def explain(exam: ExamRecord, language: str) -> Draft:
    return _lab(exam, language) if exam.exam_type == LAB else _scan(exam, language)


def summary(exams: Sequence[ExamRecord], language: str) -> str | None:
    """One line for each kind of result, when several images were read. Examinations are never joined into one conclusion."""
    if len(exams) < 2:
        return None
    lines = []
    for exam in exams:
        if exam.exam_type == LAB:
            n = len(exam.abnormal)
            said = (pick(language, "قيمة واحدة برّه المعدل" if n == 1 else "قيمتين برّه المعدل" if n == 2 else f"{n} قيم برّه المعدل", f"{n} value{'s' if n > 1 else ''} outside the range") if n
                    else pick(language, "مفيش قيم برّه المعدل من اللي قدرت أقارنها", "no value outside the range among those I could compare") if any(v.flag == "normal" for v in exam.values)
                    else pick(language, "مقدرتش أقارن القيم بالمعدل", "the values could not be compared with their ranges"))
        else:
            finding = finding_of(exam.exam_type, exam.classification)
            said = pick(language, "محتاجة مراجعة دكتور", "needs a doctor's review") if finding is None else \
                pick(language, f"احتمال {finding.name.ar}، محتاج دكتور {EXAMS[exam.exam_type].specialty.ar}", f"possible {finding.name.en}, to be seen by {EXAMS[exam.exam_type].specialty.en}") if finding.seen else finding.name(language)
        lines.append(pick(language, f"• صورة {exam.number} ({title(exam, language)}): {said}.", f"• Image {exam.number} ({title(exam, language)}): {said}."))
    kinds = {e.exam_type for e in exams}
    note = pick(language, "كل فحص هنا بيتقري لوحده.", "Each examination here is read on its own.") if len(kinds) > 1 else ""
    return "\n".join([pick(language, "الخلاصة:", "In short:"), *lines, *([note] if note else [])])


# ------------------------------------------------------------------------------------------------ follow-up questions
def _own_finding(exam: ExamRecord, language: str) -> str:
    finding = finding_of(exam.exam_type, exam.classification)
    return "" if finding is None else pick(language, f"في {EXAMS[exam.exam_type].name.ar} اللي بعتها، {finding.said.ar}", f"In the {EXAMS[exam.exam_type].name.en} you sent, {finding.said.en}")


def _value(conversation: Conversation, key: str, focus: Sequence[int]) -> tuple[ExamRecord, LabValue] | None:
    order = [e for n in focus if (e := conversation.exam(n))] + list(reversed(conversation.exams))
    return next(((e, v) for e in order for v in e.values if key in (v.canonical_name, v.raw_name)), None)


def _about_value(conversation: Conversation, key: str, asked: Asked, language: str) -> Draft:
    known, held = ANALYTES.get(key), _value(conversation, key, asked.exams)
    called = known.name(language) if known else key
    if held is None or held[1].value is None:
        gone = pick(language, f"قيمة {called} مش موجودة في التقارير اللي بعتها.", f"{called} is not on the reports you sent.") if held is None else \
            pick(language, f"قيمة {called} مش واضحة في صورة التقرير.", f"The value of {called} is not clear in the image of the report.")
        text = f"{called}: {known.what(language)}. {gone}" if known else gone
        return Draft(text, asked.kind, {"value": called, "on_the_report": False}, exams=asked.exams, topic=key, look_up=known.name(language) if known else None)
    exam, value = held
    parts = [value_line(value, language)]
    possible = (known.low if value.flag == "low" else known.high if value.flag == "high" else None) if known else None
    if possible is not None:
        parts.append(pick(language, f"{'النقص' if value.flag == 'low' else 'الارتفاع'} ده {possible.ar}. التحليل لوحده مش بيحدد السبب، والدكتور بيعرفه من الأعراض وممكن يطلب تحاليل تانية.",
                          f"A {value.flag} value {possible.en}. The test alone does not show the cause; a doctor finds it from the symptoms and may ask for more tests."))
    elif value.flag == "normal" and asked.kind == "why":
        parts.append(pick(language, "يعني القيمة دي مش قليلة ولا عالية بالنسبة للمعدل المكتوب في التقرير.", "So this value is neither low nor high against the range on the report."))
    elif value.flag == "unknown":
        parts.append(pick(language, "ده الرقم زي ما هو مكتوب، ومقارنته بالمعدل مش مؤكدة عندي، فالأفضل الدكتور يراجعه.", "This is the number as printed; I could not compare it with its range reliably from the image, so a doctor should check it."))
    return Draft(" ".join(parts), asked.kind, {"value": _fact(value, language)}, [(number(value.value), value.flag)] if value.flag != "normal" else [],
                 exams=(exam.number,), topic=key, look_up=known.name(language) if known else value.raw_name if value.raw_name.isascii() and len(value.raw_name) <= 30 else None)


def answer(asked: Asked, conversation: Conversation, language: str, *, stored: bool = False) -> Draft:
    exams = [e for n in asked.exams if (e := conversation.exam(n))]
    if asked.unknown or not exams:
        listed = "\n".join(f"{e.number}. {title(e, language)}" for e in conversation.exams)
        return Draft(pick(language, f"مش لاقي الفحص ده في اللي بعته. اللي عندي:\n{listed}\nتقصد أنهي واحد؟", f"I can't find that one in what you sent. I have:\n{listed}\nWhich one do you mean?"), "which", fixed=True, exams=tuple(e.number for e in conversation.exams))
    findings, values = [k for t, k in asked.terms if t == "finding"], [k for t, k in asked.terms if t in ("value", "raw")]
    if not findings and not values and asked.kind == "why" and conversation.topic:
        values = [conversation.topic]
    first = exams[0]

    if asked.kind == "overview" and len(exams) > 1:
        return Draft(summary(exams, language) or "", "overview", fixed=True, exams=asked.exams)

    if asked.kind == "specialist":
        named = {}
        for exam in exams:
            named.setdefault(specialty(exam, language, asked.panel), []).append(title(exam, language))
        if len(named) == 1:
            (doctor, search), _ = next(iter(named.items()))
            text = pick(language, f"الأنسب هنا دكتور {doctor}.", f"The right doctor here is one in {doctor}.") + pick(language, " تحب أدورلك على ميعاد معاه؟", " Shall I look for an appointment?")
            return Draft(text, "specialist", fixed=True, exams=asked.exams, offers=(search,))
        lines = [pick(language, f"• {' و'.join(t)}: دكتور {doctor}.", f"• {' and '.join(t)}: {doctor}.") for (doctor, _), t in named.items()]
        return Draft("\n".join([pick(language, "كل فحص ليه تخصص:", "Each examination has its own specialty:"), *lines, pick(language, "تحب نبدأ بميعاد مع أنهي دكتور؟", "Which doctor would you like to book first?")]),
                     "specialist", fixed=True, exams=asked.exams, offers=tuple(s for _, s in named))

    if asked.kind == "absent":
        subject = ABSENT[asked.about]
        return Draft(pick(language, f"الصور اللي هنا مفيهاش نتيجة عن {subject.ar}، فمقدرش أقول حاجة في الموضوع ده. لو فيه تقرير أو أشعة، ممكن تتبعت هنا وأشرحها.",
                          f"None of the images here show anything about {subject.en}, so I can't say anything about it. If there is a report or a scan of it, it can be sent here and I'll explain it."), "absent", fixed=True, exams=())

    if asked.kind == "kept":
        text = (pick(language, "النتيجة بتتسجل عند المكان ده، ومستنية مراجعة دكتور.", "The result is recorded at this place and waits for a doctor's review.") if stored else
                pick(language, "النتيجة مش بتتبعت من هنا لأي دكتور أو مكان، ومش بتتسجل في ملف طبي. بتفضل في المحادثة دي بس، ولوقت محدود. الأفضل الصورة أو التقرير الأصلي يكون موجود وقت الكشف.",
                     "The result is not sent from here to any doctor or place, and it is not recorded in a medical file. It stays in this conversation only, for a limited time. It's best to have the original image or report with you at the visit."))
        return Draft(text, "kept", fixed=True, exams=asked.exams)

    if asked.kind == "compare":
        about = [finding_named(k) for k in findings]
        lines = [f"• {f.name(language)}: {f.means(language)}" for f in about if f.means] + [f"• {ANALYTES[k].name(language)}: {ANALYTES[k].what(language)}." for k in values if k in ANALYTES]
        own = [t for e in exams if e.exam_type != LAB and (t := _own_finding(e, language))][:1]
        return Draft("\n".join([*lines, *own]), "compare", {"terms": lines, "patients_result": own}, tentative=bool(own), exams=asked.exams)

    if asked.kind == "treatment":
        doctor = specialty(first, language, asked.panel)[0]
        return Draft(pick(language, f"العلاج بيحدده الدكتور بعد الكشف، ومقدرش أرشح دوا أو جرعة. الخطوة المفيدة دلوقتي إن دكتور {doctor} يشوف النتيجة.",
                          f"Treatment is decided by a doctor after an examination, so I can't suggest a medicine or a dose. The useful step now is to have a doctor in {doctor} see the result."),
                     "treatment", fixed=True, exams=asked.exams, offers=(specialty(first, language, asked.panel)[1],))

    if values and asked.kind in ("meaning", "why", "explain", "general", "normal", "serious"):
        drafts = [_about_value(conversation, k, asked, language) for k in values[:4]]
        if asked.kind == "serious":
            drafts[0].text += " " + pick(language, "مدى أهميتها بيقدّره الدكتور مع الأعراض وباقي التحاليل، ومقدرش أحكم عليها من الرقم لوحده.", "How much it matters is for a doctor to judge with the symptoms and other tests; I can't tell from the number alone.")
        if len(drafts) == 1:
            return drafts[0]
        return Draft("\n".join(f"• {d.text}" for d in drafts), asked.kind, {"values": [d.facts for d in drafts]}, [v for d in drafts for v in d.values], exams=tuple(dict.fromkeys(n for d in drafts for n in d.exams)), topic=values[0])

    if findings and asked.kind in ("meaning", "explain", "general", "why"):
        about, parts = [finding_named(k) for k in findings], []
        for item in about:
            parts.append(item.means(language) if item.means else item.said(language))
        own = next((e for e in exams if e.exam_type == findings[0].split(":")[0]), None)
        mine = finding_of(own.exam_type, own.classification) if own else None
        if asked.kind == "why":
            parts.append(pick(language, "السبب مش بيبان من الصورة، والدكتور بيقدر يتكلم فيه بعد الكشف ومراجعة الأشعة كاملة.", "The cause cannot be seen in the image; a doctor can discuss it after an examination and a review of the full scan."))
        elif mine is not None and mine in about:
            parts.append(_own_finding(own, language) if mine.seen else mine.limit(language))
        elif mine is not None:
            parts.append(_own_finding(own, language))
        return Draft(" ".join(parts), asked.kind, {"terms": [f.name(language) for f in about], "explanation": parts}, tentative=mine is not None and mine.seen, exams=asked.exams, topic=None)

    if asked.kind == "serious":
        if first.exam_type == LAB:
            text = (pick(language, "مدى أهمية القيم اللي برّه المعدل بيقدّره الدكتور مع الأعراض، ومقدرش أحكم عليها من الأرقام لوحدها. القيم اللي محتاجة مراجعة: ", "How much the values outside the range matter is for a doctor to judge with the symptoms; I can't tell from the numbers alone. The values to review: ")
                    + "، ".join(value_line(v, language, what=False).rstrip(".") for v in first.abnormal[:6]) + ".") if first.abnormal else \
                pick(language, "القيم اللي قدرت أقارنها كلها جوه المعدل المكتوب، وده شيء يطمن من ناحيتها. لو فيه أعراض، الدكتور يقدر يفهمها أحسن من التحليل لوحده.",
                     "All the values I could compare are within the printed ranges, which is reassuring as far as they go. If there are symptoms, a doctor can make more sense of them than the report alone.")
            return Draft(text, "serious", explain(first, language).facts, [(number(v.value), v.flag) for v in first.abnormal[:6]], exams=(first.number,))
        finding = finding_of(first.exam_type, first.classification)
        if finding is None:
            return explain(first, language)
        text = (pick(language, f"طبيعي إن الموضوع يقلق، بس النتيجة دي مبدئية ومقدرش أحكم منها إذا كان خطير ولا لأ. {finding.means.ar if finding.means else ''} {finding.limit.ar}",
                     f"It's natural to worry, but this result is preliminary and I can't tell from it whether it is serious. {finding.means.en if finding.means else ''} {finding.limit.en}") if finding.seen else
                pick(language, f"{_own_finding(first, language)} وده يطمن من الناحية دي، بس القراءة المبدئية مش بتغطي كل حاجة. {finding.limit.ar}",
                     f"{_own_finding(first, language)} That is reassuring on this point, but the preliminary reading does not cover everything. {finding.limit.en}"))
        return Draft(" ".join(text.split()), "serious", explain(first, language).facts, tentative=True, exams=(first.number,))

    if asked.kind == "next":
        doctor, search = specialty(first, language, asked.panel)
        limit = "" if first.exam_type == LAB else (f.limit(language) if (f := finding_of(first.exam_type, first.classification)) else "")
        lead = limit or (pick(language, f"الخطوة الجاية إن دكتور {doctor} يراجع القيم اللي برّه المعدل مع الأعراض.", f"The next step is for a doctor in {doctor} to review the values outside the range with the symptoms.") if first.abnormal else
                         pick(language, "لو مفيش أعراض، احتفظ بالتقرير واعرضه في أول زيارة للدكتور. لو فيه أعراض، الأفضل كشف.", "With no symptoms, keep the report and show it at the next doctor's visit. With symptoms, it's best to be examined."))
        return Draft(f"{lead} " + pick(language, "تحب أدورلك على ميعاد؟", "Shall I look for an appointment?"), "next", fixed=True, exams=(first.number,), offers=(search,))

    if asked.kind == "normal" and first.exam_type == LAB:
        normal = [v for v in first.values if v.flag == "normal"]
        if normal:
            text = pick(language, "القيم اللي جوه المعدل المكتوب: ", "The values within the printed range: ") + pick(language, "، ", ", ").join(f"{name_of(v, language)} ({_measured(v)})" for v in normal) + "."
            return Draft(text, "normal", {"within_the_report_range": [_fact(v, language) for v in normal]}, fixed=True, exams=(first.number,))

    drafts = [explain(e, language) for e in exams[:4]]
    if len(drafts) == 1:
        drafts[0].kind = "general" if asked.kind in ("general", "why") else asked.kind
        return drafts[0]
    return Draft("\n\n".join(pick(language, f"صورة {e.number}: ", f"Image {e.number}: ") + d.text for e, d in zip(exams, drafts)), asked.kind, {"examinations": [d.facts for d in drafts]},
                 [v for d in drafts for v in d.values], any(d.tentative for d in drafts), exams=tuple(e.number for e in exams[:4]))


# ------------------------------------------------------------------------------------------------ images that were not read
def not_read(reason: str, language: str) -> str:
    return {
        "unsupported": pick(language, "الصورة دي مش من الفحوصات اللي أقدر أقراها. اللي أقدر أساعد فيه: أشعة الصدر، رنين المخ، مقطعية الكلى، وتقارير التحاليل.",
                            "This image is not one of the examinations I can read. I can help with chest X-rays, brain MRIs, kidney CTs and lab reports."),
        "file_type": pick(language, "الملف ده مش صورة JPEG أو PNG سليمة. ممكن تبعته تاني كصورة؟", "This file is not a valid JPEG or PNG image. Could you send it again as an image?"),
        "too_large": pick(language, "الصورة دي حجمها أكبر من المسموح. ممكن تبعت نسخة أصغر؟", "This image is larger than allowed. Could you send a smaller copy?"),
        "corrupt": pick(language, "الصورة دي مش بتفتح عندي، شكلها ناقصة أو تالفة. ممكن تبعتها تاني؟", "I can't open this image; it looks damaged or incomplete. Could you send it again?"),
        "no_values": pick(language, "حاولت أقرا الصورة دي كتقرير تحاليل، بس ملقتش فيها نتايج واضحة. لو هي تقرير تحاليل، صورة أوضح وأقرب هتساعد.",
                          "I tried to read this image as a lab report but found no clear results. If it is one, a clearer and closer photo will help."),
        "labs_off": pick(language, "قراءة التحاليل مش متاحة دلوقتي. باقي الأشعة شغالة عادي.", "Reading lab reports is not available right now. Scans can still be read."),
        "labs_not_allowed": pick(language, "شكلها تقرير تحاليل. قراءة التحاليل محتاجة خدمة خارجية وهي مش مفعّلة هنا، فالصورة ما اتبعتتش لأي مكان. الأشعة أقدر أقراها عادي.",
                                 "This looks like a lab report. Reading lab reports needs an outside service, which is not switched on here, so the image was not sent anywhere. I can still read scans."),
        "no_consent": pick(language, "تمام، الصورة ما اتبعتتش وما اتقرتش، ومش محتفظ بيها.", "Okay. The image was not sent or read, and I have not kept it."),
        "expired": pick(language, "الصورة دي ما بقتش محفوظة عندي. ممكن تبعتها تاني؟", "I no longer have this image. Could you send it again?"),
        "stored_before": pick(language, "الفحص ده متسجل قبل كده للدكتور، فمش هسجله مرة تانية.", "This examination is already recorded for the doctor, so I will not record it again."),
    }.get(reason) or pick(language, "مقدرتش أقرا الصورة دي دلوقتي لمشكلة مؤقتة. ممكن تبعتها تاني بعد شوية.", "I could not read this image right now because of a temporary problem. Please send it again in a little while.")


def ask_to_send(numbers: Sequence[int], language: str, *, several: bool, sure: bool) -> str:
    """One question for one or more images: is it a laboratory report, and may it be sent? It names the images, the service and what an image can show."""
    many = len(numbers) > 1
    listed = pick(language, " و", " and ").join(str(n) for n in numbers)
    which = pick(language, f"صور {listed}" if many else f"صورة {listed}" if several else "الصورة دي", f"Images {listed}" if many else f"Image {listed}" if several else "This image")
    looks = pick(language, "شكلها تقارير تحاليل" if many else "شكلها تقرير تحاليل", "look like lab reports" if many else "looks like a lab report") if sure else \
        pick(language, "ممكن تكون تقارير تحاليل، بس مش متأكد" if many else "ممكن تكون تقرير تحاليل، بس مش متأكد", "may be lab reports, but I'm not sure" if many else "may be a lab report, but I'm not sure")
    return pick(language, f"{which} {looks}. عشان أقرا الأرقام لازم {'الصور' if many else 'الصورة'} تتبعت لخدمة قراءة خارجية (OpenAI)، بكل اللي ظاهر فيها زي الاسم أو الرقم القومي. لسه ما اتبعتش حاجة. "
                          f"لو هي تقرير تحاليل وموافق، اكتب «موافق»، ولو لأ اكتب «لا». أبعتها؟",
                f"{which} {looks}. To read the numbers, {'the images have' if many else 'the image has'} to be sent to an outside reading service (OpenAI) with everything visible, such as a name or an ID number. Nothing has been sent yet. "
                f"If it is a lab report and you agree, reply \"I agree\"; if not, reply \"no\". Shall I send it?")


def ask_what_it_is(numbers: Sequence[int], candidates: Sequence[str], language: str, *, several: bool) -> str:
    options = {"lab_report": Text("تقرير تحاليل", "a lab report"), "brain_mri": Text("رنين على المخ", "a brain MRI"), "chest_xray": Text("أشعة صدر", "a chest X-ray"), "kidney_ct": Text("مقطعية على الكلى", "a kidney CT")}
    named = [options[c] for c in candidates if c in options][:3]
    which = pick(language, f"صورة {numbers[0]}" if several else "الصورة دي", f"image {numbers[0]}" if several else "this image")
    if len(named) == 1:
        return pick(language, f"مش متأكد من نوع {which}. هي {named[0].ar}؟", f"I'm not sure what {which} is. Is it {named[0].en}?")
    return pick(language, f"مش متأكد من نوع {which}. هي {' ولا '.join(o.ar for o in named)}؟", f"I'm not sure what {which} is. Is it {' or '.join(o.en for o in named)}?")

