from __future__ import annotations

import re
from typing import Literal


Language = Literal[
    "ar",
    "en",
    "mixed",
]


# ============================================================
# CHARACTER PATTERNS
# ============================================================

ARABIC_PATTERN = re.compile(
    r"[\u0600-\u06FF]"
)

ENGLISH_PATTERN = re.compile(
    r"[A-Za-z]"
)


# ============================================================
# NEUTRAL MESSAGE PATTERNS
#
# These messages carry structured data, not a conversation
# language preference.
#
# Examples:
#
# 29901010000001
# 20/8
# 14:30
# APT-260818-7733DB38
# UUID values
# ============================================================

NUMERIC_STRUCTURED_PATTERN = re.compile(
    r"^[\d\s:/.\-+()]+$"
)

IDENTIFIER_PATTERN = re.compile(
    r"^[A-Za-z0-9_-]+$"
)


def is_language_neutral(
    text: str,
) -> bool:
    """
    Return True when the message is structured data
    rather than a meaningful Arabic/English utterance.

    Neutral messages must NOT change the current
    conversation language.
    """

    normalized = (
        text
        .strip()
    )

    if not normalized:
        return True

    # --------------------------------------------------------
    # Pure numeric / date / time / phone-like input
    # --------------------------------------------------------

    if NUMERIC_STRUCTURED_PATTERN.fullmatch(
        normalized
    ):
        return True

    # --------------------------------------------------------
    # Identifier-like values
    #
    # Examples:
    # APT-260818-7733DB38
    # 955ed459-1f70-5bf3-a88c-709019974a1f
    #
    # Require at least one digit so normal English words
    # such as "hello" are NOT treated as neutral.
    # --------------------------------------------------------

    if (
        IDENTIFIER_PATTERN.fullmatch(
            normalized
        )
        and
        any(
            char.isdigit()
            for char
            in normalized
        )
    ):
        return True

    return False


# ============================================================
# STATELESS LANGUAGE DETECTION
# ============================================================

def detect_language(
    text: str,
) -> Language:
    """
    Detect whether meaningful text is mainly:
    - Arabic
    - English
    - Mixed

    This function is stateless.

    Conversation-level language persistence is handled
    separately by resolve_conversation_language().
    """

    arabic_count = len(
        ARABIC_PATTERN.findall(
            text
        )
    )

    english_count = len(
        ENGLISH_PATTERN.findall(
            text
        )
    )

    total = (
        arabic_count
        + english_count
    )

    if total == 0:
        return "ar"

    if (
        arabic_count > 0
        and
        english_count == 0
    ):
        return "ar"

    if (
        english_count > 0
        and
        arabic_count == 0
    ):
        return "en"

    arabic_ratio = (
        arabic_count
        / total
    )

    if arabic_ratio >= 0.70:
        return "ar"

    if arabic_ratio <= 0.30:
        return "en"

    return "mixed"


# ============================================================
# A NAME IS NOT A CHANGE OF LANGUAGE (07C-3)
#
# Where a name was asked for (the patient's or the doctor's), a short message that is only a name keeps the conversation's
# language, in either script: "Ahmed Samy" in an Arabic conversation, "أحمد سامي" in an English one. A message that also carries
# words of a sentence ("Dr Ahmed please", "اسمي أحمد") is a sentence, and the usual rule decides its language.
# ============================================================

_SENTENCE_WORDS_EN = frozenset(
    "please pls plz i im i'm my me want wanna would like to with the a an at on in for of book booking appointment tomorrow today "
    "yes no ok okay thanks thank you can could is it this that and or not need time date day morning evening".split()
)
_SENTENCE_WORDS_AR = frozenset(
    "عايز عايزه عايزة عاوز عاوزه احجز أحجز ممكن لو سمحت من فضلك بكرة بكره النهاردة النهارده الساعة الساعه ايوه أيوه لا لأ مش "
    "اسمي انا أنا مع عند يوم تمام شكرا الحجز حجز ميعاد موعد".split()
)


def looks_like_a_bare_name(text: str) -> bool:
    words = re.findall(r"[\w']+", text.lower())
    if not words or len(words) > 4 or any(ch.isdigit() for ch in text):
        return False
    vocabulary = _SENTENCE_WORDS_AR if ARABIC_PATTERN.search(text) else _SENTENCE_WORDS_EN
    return not any(word in vocabulary for word in words)


# ============================================================
# CONVERSATION-AWARE LANGUAGE
# ============================================================

def resolve_conversation_language(
    *,
    text: str,
    previous_language: Language,
    first_turn: bool = False,
    expects_name: bool = False,
) -> Language:
    """
    Resolve the language for the current conversation turn.

    D5: the engine and the Global chat use ONE rule (global_doctor_reply.conversation_language):
    Arabic letters or Franco-Arabic -> "ar"; two English words or more -> "en"; one word ("ok",
    "CBC"), a number, a date or an identifier keeps the conversation's language.

    first_turn: nothing was said yet, so there is no language to keep.
    expects_name: the agent just asked for a person's name; a name in Latin letters is not a
    change of language.
    """

    if is_language_neutral(
        text
    ):
        return previous_language

    established = previous_language if previous_language in ("ar", "en") else None

    if expects_name and established and looks_like_a_bare_name(text):
        return established

    from medmind.engine.discovery.replies.doctor import conversation_language

    return conversation_language(
        text,
        None if first_turn else established,
    )