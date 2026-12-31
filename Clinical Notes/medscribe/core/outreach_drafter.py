"""The first wording of an outreach request: a fixed template over the follow-up item. No model is involved.

The wording is addressed to the patient (a message, a call script) or to the booking system (a booking request), in Arabic or English.
It is a DRAFT for a clinician to read, change and authorize. To keep what leaves the system small:

* it names the KIND of follow-up and the time frame or due date, never the follow-up's title or detail, the diagnosis, a result, a
  medication or the note it came from. A clinician who wants to say more edits the wording and takes that responsibility;
* it never names the patient or the doctor: the gateway addresses the patient, the clinic's own systems know who the doctor is;
* it never promises an appointment, a result or a treatment.
"""

from __future__ import annotations

from datetime import date

from medscribe.domain.enums import OutputLanguage
from medscribe.domain.follow_up import FollowUpKind, FollowUpPriority
from medscribe.domain.outreach import MAX_CONTENT_CHARS, OutreachChannel

_KIND = {
    OutputLanguage.EN: {
        FollowUpKind.VISIT: "a follow-up visit",
        FollowUpKind.LAB_TEST: "a laboratory test",
        FollowUpKind.IMAGING: "an imaging study",
        FollowUpKind.MEDICATION_REVIEW: "a medication review",
        FollowUpKind.PHONE_CALL: "a follow-up phone call",
        FollowUpKind.REFERRAL_CHECK: "a check on your referral",
        FollowUpKind.OTHER: "a follow-up",
    },
    OutputLanguage.AR: {
        FollowUpKind.VISIT: "زيارة متابعة",
        FollowUpKind.LAB_TEST: "فحص مخبري",
        FollowUpKind.IMAGING: "فحص بالتصوير الطبي",
        FollowUpKind.MEDICATION_REVIEW: "مراجعة الأدوية",
        FollowUpKind.PHONE_CALL: "مكالمة متابعة",
        FollowUpKind.REFERRAL_CHECK: "متابعة التحويل الطبي",
        FollowUpKind.OTHER: "متابعة",
    },
}


def _when(language: OutputLanguage, timeframe_days: int | None, due_on: date | None) -> str:
    """A due date wins over a time frame; neither gives no time at all (never an invented one)."""

    if due_on is not None:
        return f" by {due_on.isoformat()}" if language is OutputLanguage.EN else f" قبل {due_on.isoformat()}"

    if timeframe_days is None:
        return ""

    if language is OutputLanguage.EN:
        return " within the next day" if timeframe_days <= 1 else f" within {timeframe_days} days"

    return f" خلال {_arabic_days(timeframe_days)}"


def _arabic_days(days: int) -> str:
    """The Arabic counted noun: one day, two days, 3 to 10 take the plural, above that the singular after the number."""

    if days <= 1:
        return "اليوم القادم"

    if days == 2:
        return "يومين"

    if days <= 10:
        return f"{days} أيام"

    return f"{days} يوما"


def draft_content(
    channel: OutreachChannel,
    language: OutputLanguage,
    kind: FollowUpKind,
    priority: FollowUpPriority,
    timeframe_days: int | None,
    due_on: date | None,
) -> str:
    what = _KIND[language][kind]
    when = _when(language, timeframe_days, due_on)
    urgent = priority is FollowUpPriority.URGENT

    if language is OutputLanguage.EN:
        if channel is OutreachChannel.BOOKING:
            text = f"Please arrange {what}{when}." + (" This is urgent." if urgent else "")
        elif channel is OutreachChannel.NOTIFICATION:
            text = f"Your doctor has asked you to arrange {what}{when}. Please contact the clinic to book it." + (
                " This is time-sensitive." if urgent else ""
            )
        else:
            text = (
                f"Hello, this is a call from your clinic on behalf of your doctor. Your doctor has asked you to arrange {what}{when}. "
                "Please contact the clinic to book it."
            ) + (" This is time-sensitive." if urgent else "")
    else:
        if channel is OutreachChannel.BOOKING:
            text = f"يرجى ترتيب {what}{when}." + (" الأمر عاجل." if urgent else "")
        elif channel is OutreachChannel.NOTIFICATION:
            text = f"طلب منك طبيبك ترتيب {what}{when}. يرجى التواصل مع العيادة لحجز موعد." + (" الأمر مستعجل." if urgent else "")
        else:
            text = (
                f"مرحبا، هذه مكالمة من العيادة نيابة عن طبيبك. طلب منك طبيبك ترتيب {what}{when}. يرجى التواصل مع العيادة لحجز موعد."
            ) + (" الأمر مستعجل." if urgent else "")

    assert len(text) <= MAX_CONTENT_CHARS
    return text
