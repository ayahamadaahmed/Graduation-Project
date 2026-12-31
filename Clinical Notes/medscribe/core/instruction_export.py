"""Document export of APPROVED patient instructions, as plain text or as a self-contained HTML page (print it to PDF from any browser).

The input is a ``ReleasedInstructions``, which exists only for approved instructions, so a draft, a discarded set or a withdrawn one cannot be
exported. The output contains:

* the lines the patient reads, grouped under fixed headings in the document's language, in the order of the approved care plan;
* what is missing or unclear, said in plain words (the ``gaps`` of the released shape), so the page does not look complete when it is not;
* who approved it and on what date, as the references the service holds (it holds no names);
* one fixed closing sentence.

Every fixed phrase below is wording written for this product, not clinical content: the Arabic needs review by a native Egyptian-Arabic speaker
clinician before it is shown to patients. Lines are escaped for HTML; the page loads nothing from outside and runs no script.
"""

from __future__ import annotations

from html import escape

from medscribe.domain.care_plan import SECTION_ORDER, CarePlanSection
from medscribe.domain.patient_instructions import (
    GAP_FOLLOW_UP_TIMING,
    GAP_NO_FOLLOW_UP,
    GAP_NO_INSTRUCTIONS,
    GAP_NO_MEDICATIONS,
    GAP_OTHER_LANGUAGE,
    InstructionLanguage,
    ReleasedInstructions,
)

LABELS = {
    InstructionLanguage.EN: {
        "title": "Your instructions",
        "approved_by": "Approved by your doctor",
        "approved_on": "Date approved",
        "patient": "Patient reference",
        "missing": "Information not recorded",
        "closing": "If you get worse or you are worried, contact your doctor or the clinic.",
        CarePlanSection.FOLLOW_UP: "Follow-up",
        CarePlanSection.MONITORING: "Tests and monitoring",
        CarePlanSection.INSTRUCTION: "What to do",
        CarePlanSection.MEDICATION: "Medicines",
    },
    InstructionLanguage.AR: {
        "title": "تعليماتك",
        "approved_by": "اعتمدها طبيبك",
        "approved_on": "تاريخ الاعتماد",
        "patient": "رقم المريض المرجعي",
        "missing": "معلومات غير مسجلة",
        "closing": "إذا ساءت حالتك أو كنت قلقًا، تواصل مع طبيبك أو العيادة.",
        CarePlanSection.FOLLOW_UP: "المتابعة",
        CarePlanSection.MONITORING: "الفحوصات والمتابعة",
        CarePlanSection.INSTRUCTION: "ما عليك فعله",
        CarePlanSection.MEDICATION: "الأدوية",
    },
}

GAP_TEXT = {
    InstructionLanguage.EN: {
        GAP_NO_FOLLOW_UP: "No follow-up was recorded. Ask your doctor or the clinic.",
        GAP_FOLLOW_UP_TIMING: "The time of the follow-up is not clearly stated. Ask the clinic.",
        GAP_NO_INSTRUCTIONS: "No other instructions were recorded.",
        GAP_NO_MEDICATIONS: "No medicines are listed in this document. If you take medicines, ask your doctor.",
        GAP_OTHER_LANGUAGE: "Some lines are in another language, as your doctor wrote them.",
    },
    InstructionLanguage.AR: {
        GAP_NO_FOLLOW_UP: "لم يُسجَّل موعد متابعة. اسأل طبيبك أو العيادة.",
        GAP_FOLLOW_UP_TIMING: "موعد المتابعة غير مذكور بوضوح. اسأل العيادة.",
        GAP_NO_INSTRUCTIONS: "لم تُسجَّل تعليمات أخرى.",
        GAP_NO_MEDICATIONS: "لا توجد أدوية مذكورة في هذه الوثيقة. إذا كنت تتناول أدوية فاسأل طبيبك.",
        GAP_OTHER_LANGUAGE: "بعض الأسطر بلغة أخرى كما كتبها طبيبك.",
    },
}

FORMATS = ("html", "text")


def _groups(released: ReleasedInstructions) -> list[tuple[CarePlanSection, list[str]]]:
    return [(s, [i.text for i in released.items if i.section is s]) for s in SECTION_ORDER if any(i.section is s for i in released.items)]


def _gap_lines(released: ReleasedInstructions) -> list[str]:
    texts = GAP_TEXT[released.language]

    return [texts[g] for g in released.gaps if g in texts]  # a code this version does not know is not shown rather than shown as a code


def render_text(released: ReleasedInstructions) -> str:
    labels = LABELS[released.language]
    out = [labels["title"], "=" * len(labels["title"]), ""]

    for section, lines in _groups(released):
        out += [labels[section], "-" * len(labels[section])]
        out += [f"* {line}" for line in lines]
        out.append("")

    gaps = _gap_lines(released)

    if gaps:
        out += [labels["missing"], "-" * len(labels["missing"])]
        out += [f"* {g}" for g in gaps]
        out.append("")

    out += [labels["closing"], ""]
    out += [f"{labels['approved_by']}: {released.approved_by_ref}", f"{labels['approved_on']}: {released.approved_at.date().isoformat()}",
            f"{labels['patient']}: {released.patient_ref}"]

    return "\n".join(out) + "\n"


_STYLE = (
    "body{font-family:system-ui,'Segoe UI',Tahoma,Arial,sans-serif;max-width:42rem;margin:2rem auto;padding:0 1rem;line-height:1.6;color:#111}"
    "h1{font-size:1.6rem}h2{font-size:1.15rem;margin-top:1.6rem;border-bottom:1px solid #999}"
    ".missing{border:1px solid #999;padding:.5rem 1rem;margin-top:1.6rem}.meta{color:#444;font-size:.9rem;margin-top:2rem}"
    "@media print{body{margin:0}}"
)


def render_html(released: ReleasedInstructions) -> str:
    labels = LABELS[released.language]
    direction = "rtl" if released.language is InstructionLanguage.AR else "ltr"
    body = [f"<h1>{escape(labels['title'])}</h1>"]

    for section, lines in _groups(released):
        body.append(f"<h2>{escape(labels[section])}</h2>")
        body.append("<ul>" + "".join(f"<li><bdi>{escape(line)}</bdi></li>" for line in lines) + "</ul>")

    gaps = _gap_lines(released)

    if gaps:
        body.append(
            f"<div class=\"missing\"><strong>{escape(labels['missing'])}</strong><ul>"
            + "".join(f"<li>{escape(g)}</li>" for g in gaps) + "</ul></div>"
        )

    body.append(f"<p>{escape(labels['closing'])}</p>")
    body.append(
        "<p class=\"meta\">"
        f"{escape(labels['approved_by'])}: <bdi>{escape(released.approved_by_ref)}</bdi><br>"
        f"{escape(labels['approved_on'])}: <bdi>{escape(released.approved_at.date().isoformat())}</bdi><br>"
        f"{escape(labels['patient'])}: <bdi>{escape(released.patient_ref)}</bdi></p>"
    )

    return (
        "<!doctype html>\n"
        f"<html lang=\"{released.language.value}\" dir=\"{direction}\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<meta name=\"robots\" content=\"noindex\">\n"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
        f"<title>{escape(labels['title'])}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n" + "\n".join(body) + "\n</body>\n</html>\n"
    )


def render(released: ReleasedInstructions, fmt: str) -> tuple[str, str]:
    """``(content, media type)`` for ``html`` or ``text``."""

    if fmt == "html":
        return render_html(released), "text/html; charset=utf-8"

    if fmt == "text":
        return render_text(released), "text/plain; charset=utf-8"

    raise ValueError("unknown format")
