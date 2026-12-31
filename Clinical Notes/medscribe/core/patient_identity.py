"""The keyed fingerprint of a National ID: how a patient is found by National ID without the number being stored.

A National ID has structure (century, birth date, governorate, sex), so a plain hash of it can be reversed by trying the few hundred
million well-formed numbers. The fingerprint is therefore an HMAC-SHA256 with a secret key that lives only in the environment
(``CLINICAL_NOTES_PATIENT_ID_KEY``: 32 random bytes, base64, the same format as the voiceprint key): without the key, the stored
fingerprints say nothing about anyone's number. A key id (a one-way fingerprint of the key, never the key) is stored beside each one, so a
fingerprint made with another key is recognised as such.

Nothing here reads the environment, logs, or returns the number; no message raised here contains the number or the key.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass

from medscribe.domain.patient import digits_of

KEY_ENV_VAR = "CLINICAL_NOTES_PATIENT_ID_KEY"
_FINGERPRINT_CONTEXT = b"medscribe.patient.national-id.v1\x00"
_KID_CONTEXT = b"medscribe.patient.national-id.key-id.v1"


class PatientIdKeyError(ValueError):
    """The key setting cannot be used. The message never contains the key or any part of it."""


def parse_key(text: str | None) -> bytes:
    if text is None or not text.strip():
        raise PatientIdKeyError(f"{KEY_ENV_VAR} is not set.")

    cleaned = text.strip()

    try:
        key = base64.b64decode((cleaned + "=" * (-len(cleaned) % 4)).replace("-", "+").replace("_", "/"), validate=True)
    except (binascii.Error, ValueError):
        raise PatientIdKeyError(f"{KEY_ENV_VAR} is not valid base64.") from None

    if len(key) != 32:
        raise PatientIdKeyError(f"{KEY_ENV_VAR} must hold exactly 32 random bytes (base64); it holds a different amount.")

    if len(set(key)) < 8:
        raise PatientIdKeyError(f"{KEY_ENV_VAR} does not look random (too few different bytes). Generate a new one.")

    return key


@dataclass(frozen=True, repr=False)
class NationalIdFingerprint:
    """``of(number)`` -> 32 bytes. The same number always gives the same bytes under one key, so it can be looked up exactly."""

    _key: bytes

    @classmethod
    def from_text(cls, text: str | None) -> "NationalIdFingerprint":
        return cls(parse_key(text))

    @property
    def key_id(self) -> str:
        return hashlib.sha256(_KID_CONTEXT + self._key).hexdigest()[:16]

    def of(self, national_id: str) -> bytes:
        number = digits_of(national_id)

        if len(number) != 14 or not all("0" <= c <= "9" for c in number):
            raise ValueError("A National ID is 14 digits.")

        return hmac.new(self._key, _FINGERPRINT_CONTEXT + number.encode("ascii"), hashlib.sha256).digest()

    def __repr__(self) -> str:                                     # never the key
        return f"NationalIdFingerprint(key_id={self.key_id})"
