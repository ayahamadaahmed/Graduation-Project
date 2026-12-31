"""Patient identification for the Doctor Workspace: find the patient of a consultation, or register a FICTIONAL one, and show the
patient's approved history before recording.

What is kept, and why:
* the National ID (Egyptian, 14 digits) is NEVER stored or returned as text. It is checked here (``parse_national_id``), turned into a
  keyed fingerprint by ``medscribe.core.patient_identity`` (HMAC-SHA256, the key only in the environment) for an exact-match lookup, and
  only its last four digits are kept for display. Nothing in a consultation, a note, a prompt or a speech request carries it;
* the name is matched on a normalised form (``name_key``): Arabic letter variants, diacritics and the tatweel removed, Latin lower-cased,
  spaces collapsed, so "أحمد" finds "احمد";
* knowing a name or a National ID is never access: a search returns only patients the doctor already has an active care relationship
  with in their own tenant (the store decides that; see ``PatientDirectory``), and an unknown or inaccessible patient both read as
  "not found".

The facts read from a National ID (century, birth date, governorate, sex) follow the published structure of the Egyptian number: C YY MM DD
GG SSSS X, where C is 2 for 1900-1999 and 3 for 2000-2099, GG the governorate of birth (88: born abroad), the 13th digit odd for male and
even for female, and X a check digit. The check digit's formula is not published by the issuing authority, so it is NOT verified here:
a well-formed number can still be one that was never issued.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timezone
from typing import List, Literal, Optional

from pydantic import AwareDatetime, Field, field_validator

from medscribe.domain.base import DomainModel
from medscribe.domain.types import Ref

NATIONAL_ID_DIGITS = 14
MIN_NAME_QUERY = 2
MAX_NAME_CHARS = 120
MAX_SEARCH = 20
DEFAULT_SEARCH = 10
MAX_HISTORY_NOTES = 20

# Governorate of birth, digits 8-9 of the National ID (the published list; 88 = born outside Egypt).
GOVERNORATES = {
    "01": "Cairo", "02": "Alexandria", "03": "Port Said", "04": "Suez", "11": "Damietta", "12": "Dakahlia", "13": "Sharqia",
    "14": "Qalyubia", "15": "Kafr El Sheikh", "16": "Gharbia", "17": "Monufia", "18": "Beheira", "19": "Ismailia", "21": "Giza",
    "22": "Beni Suef", "23": "Fayoum", "24": "Minya", "25": "Assiut", "26": "Sohag", "27": "Qena", "28": "Aswan", "29": "Luxor",
    "31": "Red Sea", "32": "New Valley", "33": "Matrouh", "34": "North Sinai", "35": "South Sinai", "88": "Born abroad",
}
_CENTURY = {"2": 1900, "3": 2000}

# Arabic-Indic (U+0660..) and Extended Arabic-Indic (U+06F0..) digits are read as 0-9: a number typed on an Arabic keyboard is the same number.
_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")} | {ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}
_SEPARATORS = re.compile(r"[\s\-_.]")
_ARABIC_VARIANTS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ـ": ""})
_NAME_ALLOWED = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$")


class NationalIdError(ValueError):
    """A National ID that is not a well-formed Egyptian number. The message never contains the number."""


class NationalIdFacts(DomainModel):
    birth_date: date
    sex: Literal["male", "female"]
    governorate_code: str = Field(min_length=2, max_length=2)
    last4: str = Field(min_length=4, max_length=4)

    @property
    def governorate(self) -> str:
        return GOVERNORATES[self.governorate_code]


def digits_of(text: str) -> str:
    """``text`` with Arabic digits read as 0-9 and spaces, dashes, dots and underscores removed (nothing else is changed)."""

    return _SEPARATORS.sub("", str(text).translate(_DIGITS))


def looks_like_national_id(text: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{14}", digits_of(text)))


def parse_national_id(text: str, *, today: Optional[date] = None) -> NationalIdFacts:
    """The facts of a well-formed Egyptian National ID, or ``NationalIdError`` (whose message never repeats the number)."""

    number = digits_of(text)

    if not re.fullmatch(r"[0-9]{14}", number):                    # ASCII 0-9 only (after Arabic digits were read as such): no other script's digits
        raise NationalIdError(f"A National ID is {NATIONAL_ID_DIGITS} digits.")

    century = _CENTURY.get(number[0])

    if century is None:
        raise NationalIdError("A National ID starts with 2 (born 1900-1999) or 3 (born 2000-2099).")

    try:
        born = date(century + int(number[1:3]), int(number[3:5]), int(number[5:7]))
    except ValueError:
        raise NationalIdError("The birth date inside the National ID is not a real date.") from None

    if born > (today or datetime.now(timezone.utc).date()):
        raise NationalIdError("The birth date inside the National ID is in the future.")

    if number[7:9] not in GOVERNORATES:
        raise NationalIdError("The governorate code inside the National ID is not a known one.")

    return NationalIdFacts(birth_date=born, sex="male" if int(number[12]) % 2 else "female", governorate_code=number[7:9], last4=number[-4:])


def name_key(text: str) -> str:
    """The form names are matched on: Unicode-normalised, Arabic diacritics and tatweel removed, alef / yaa / taa marbuta / hamza variants
    unified, Latin lower-cased, spaces collapsed."""

    value = unicodedata.normalize("NFKC", str(text))
    value = "".join(c for c in value if not unicodedata.combining(c))            # Arabic harakat (and Latin accents) are combining marks
    value = value.translate(_ARABIC_VARIANTS).casefold()

    return " ".join(value.split())


def display_name_of(full_name: str) -> str:
    """The stand-in database's display name: every patient row there must start with SYNTH, which marks it as fictional."""

    return "SYNTH " + full_name


def shown_name(display_name: str) -> str:
    """The name a doctor sees: the store's SYNTH marker removed (the page says once that every patient here is fictional)."""

    return display_name[len("SYNTH "):] if display_name.startswith("SYNTH ") else display_name


# ---- what the API takes and returns ----------------------------------------------------------------------------------------------------


class PatientSummary(DomainModel):
    """One patient as the workspace shows them. Never the National ID: at most its last four digits."""

    patient_ref: Ref
    name: str = Field(min_length=1, max_length=200)
    sex: Optional[Literal["female", "male", "other", "unknown"]] = None
    birth_year: Optional[int] = Field(default=None, ge=1900, le=2100)
    birth_date: Optional[date] = None
    national_id_last4: Optional[str] = Field(default=None, pattern=r"^\d{4}$")
    preferred_language: Optional[Literal["ar", "en"]] = None
    registered_at: Optional[AwareDatetime] = None


class PatientSearchRequest(DomainModel):
    """A full or partial name (at least two letters), or a 14-digit National ID. Sent in a request BODY, so a National ID never appears in
    a URL or an access log."""

    query: str = Field(min_length=MIN_NAME_QUERY, max_length=MAX_NAME_CHARS, repr=False)
    limit: int = Field(default=DEFAULT_SEARCH, ge=1, le=MAX_SEARCH)


class PatientSearchResponse(DomainModel):
    searched_by: Literal["name", "national_id"]
    items: List[PatientSummary]
    note: str = "Only your own patients (an active care relationship in your clinic) are found."


class RegisterPatientRequest(DomainModel):
    """A FICTIONAL patient for the graduation demonstration. Sex and birth date are read from the National ID (they must agree with it,
    so they are not asked separately). ``fictional`` must be true: this demo never registers a real person."""

    full_name: str = Field(min_length=2, max_length=MAX_NAME_CHARS, repr=False)
    national_id: str = Field(min_length=NATIONAL_ID_DIGITS, max_length=40, repr=False)
    preferred_language: Literal["ar", "en"] = "ar"
    fictional: bool = Field(default=False, validate_default=True)

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = "".join(c for c in unicodedata.normalize("NFKC", value) if not unicodedata.combining(c))     # Arabic harakat are not part of a name's spelling
        value = " ".join(value.replace("ـ", "").split())

        if len(value) < 2 or not _NAME_ALLOWED.match(value):
            raise ValueError("The full name is letters, separated by single spaces, apostrophes or hyphens.")

        if value.upper().startswith("SYNTH"):
            raise ValueError("Write the name without the SYNTH marker; the system adds it.")

        return value

    @field_validator("national_id")
    @classmethod
    def _national_id(cls, value: str) -> str:
        try:
            parse_national_id(value)
        except NationalIdError as error:
            raise ValueError(str(error)) from None

        return digits_of(value)

    @field_validator("fictional")
    @classmethod
    def _fictional(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Confirm that this is a fictional patient: this demonstration never registers a real person.")

        return value


class ApprovedNoteSummary(DomainModel):
    """One previous APPROVED note, as the doctor wrote and approved it (the approved version's own statements, nothing re-worded)."""

    note_id: str
    approved_at: AwareDatetime
    approved_by_ref: Ref
    encounter_ref: Optional[Ref] = None
    chief_complaint: List[str] = Field(default_factory=list)
    conditions: List[str] = Field(default_factory=list)          # diagnoses, the clinician's assessment and the documented medical history
    investigations: List[str] = Field(default_factory=list)      # what the plan asked for
    medications: List[str] = Field(default_factory=list)         # planned and current medications
    allergies: List[str] = Field(default_factory=list)
    follow_up: List[str] = Field(default_factory=list)


class LabResultSummary(DomainModel):
    test_name: str
    value: Optional[str] = None
    unit: Optional[str] = None
    abnormal_flag: Optional[str] = None
    collected_at: Optional[AwareDatetime] = None
    panel_name: Optional[str] = None
    shared: bool = False                                         # from another provider, through a sharing grant


HISTORY_NOTICE = ("From previous APPROVED notes and recorded results only. None of this was said in the current consultation; "
                  "check it with the patient.")


class PatientHistoryOverview(DomainModel):
    patient: PatientSummary
    notice: str = HISTORY_NOTICE
    approved_notes: List[ApprovedNoteSummary] = Field(default_factory=list)
    conditions: List[str] = Field(default_factory=list)          # every documented condition across those notes, once, newest first
    lab_results: List[LabResultSummary] = Field(default_factory=list)
    labs_available: bool = False                                 # False: this store has no recorded results to read (not "no results")
