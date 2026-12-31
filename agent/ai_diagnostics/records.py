"""What a diagnostic conversation remembers, so that nothing has to be uploaded again: one record for each examination, in the order it was sent.

A record holds the structured result and the number and name of its image; never the image, a patient's name or an identifier. The model's name,
version and probabilities stay in the Backend's technical answer and its stored reports; they are not part of the conversation.

Kept through the shared records of ``medmind.state.records`` (Redis: sealed and expiring; memory in development), under the caller's own key:
the tenant, the channel and the caller's session; in the Global patient chat, which has no tenant, the session the server issued. Another tenant or
session has another key and finds nothing.
An image is kept only while the assistant waits for the patient to say what it is, for ``IMAGE_SECONDS``.
"""
from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger("uvicorn.error")

MAX_EXAMS = 20
MAX_VALUES = 80
MAX_WAITING = 10
IMAGE_SECONDS = 900
KIND, IMAGE_KIND = "diagnostic", "diagnostic_image"


def seconds_kept() -> int:
    try:
        return min(max(int(float(os.getenv("DIAGNOSTIC_CHAT_TTL_SECONDS") or 7200)), 300), 86400)
    except ValueError:
        return 7200


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LabValue(_Model):
    raw_name: str = Field(max_length=120)
    canonical_name: str | None = Field(default=None, max_length=80)
    panel: str | None = Field(default=None, max_length=40)
    value: float | None = None
    unit: str | None = Field(default=None, max_length=40)
    reference_min: float | None = None
    reference_max: float | None = None
    reference_text: str | None = Field(default=None, max_length=160)
    flag: Literal["low", "high", "normal", "unknown"] = "unknown"


class ExamRecord(_Model):
    number: int                                              # the image's number in the conversation (1, 2, ...), as the patient sees it
    filename: str = Field(default="", max_length=120)
    sha256: str
    exam_type: Literal["brain_mri", "chest_xray", "kidney_ct", "lab_report"]
    classification: str | None = Field(default=None, max_length=60)         # radiology: the model's class, unchanged
    document_type: str | None = Field(default=None, max_length=60)          # laboratory
    values: list[LabValue] = Field(default_factory=list, max_length=MAX_VALUES)
    unreadable: int = 0

    @property
    def abnormal(self) -> list[LabValue]:
        return [v for v in self.values if v.flag in ("low", "high") and v.value is not None]


class WaitingImage(_Model):
    number: int
    filename: str = Field(default="", max_length=120)
    sha256: str
    content_type: str
    candidates: list[str] = Field(default_factory=list)
    sure: bool = False                                       # recognised, or named by the patient, as what the question says
    need: Literal["type", "consent"] = "type"                # what the patient is asked: what it is, or whether it may be sent to be read


class Conversation(_Model):
    language: Literal["ar", "en"] | None = None
    exams: list[ExamRecord] = Field(default_factory=list)
    waiting: list[WaitingImage] = Field(default_factory=list)
    images: int = 0                                          # how many images were numbered so far
    focus: list[int] = Field(default_factory=list)           # the examinations of the last answer
    topic: str | None = None                                 # the value or term of the last answer
    ours: bool = False                                       # the last reply was this assistant's (else the booking agent's)
    asked: Literal["which_doctor", "still_now", None] = None      # an open question of this assistant besides "what is this image?"
    asked_image: bool = False                                # the last reply ended with the question about the waiting images: only then "yes" answers it
    choices: list[str] = Field(default_factory=list)
    booking_wanted: bool = False                             # asked for together with images that are not all read yet
    last_reply: str = Field(default="", max_length=6000)

    def exam(self, number: int) -> ExamRecord | None:
        return next((e for e in self.exams if e.number == number), None)

    def same_image(self, sha256: str) -> ExamRecord | None:
        return next((e for e in self.exams if e.sha256 == sha256), None)

    def add(self, exam: ExamRecord) -> None:
        self.exams = [*[e for e in self.exams if e.number != exam.number], exam][-MAX_EXAMS:]
        self.exams.sort(key=lambda e: e.number)


def lab_values(results: Any) -> list[LabValue]:
    """The report's values as the lab pipeline returned them. A flag counts only for a value it recognised; nothing is filled in or worked out."""
    kept: list[LabValue] = []
    for item in results if isinstance(results, list) else ():
        if not isinstance(item, dict) or not str(item.get("raw_name") or "").strip():
            continue
        flag = str(item.get("flag") or "unknown").lower() if str(item.get("mapping_status") or "").lower() == "mapped" else "unknown"
        text = lambda name, size: (str(item[name]).strip()[:size] or None) if item.get(name) is not None else None  # noqa: E731
        try:
            kept.append(LabValue(raw_name=str(item["raw_name"]).strip()[:120], canonical_name=text("canonical_name", 80), panel=text("panel", 40),
                                 value=item.get("value"), unit=text("unit", 40), reference_min=item.get("reference_min"), reference_max=item.get("reference_max"),
                                 reference_text=text("reference_text", 160), flag=flag if flag in ("low", "high", "normal") else "unknown"))
        except ValidationError:
            continue
        if len(kept) == MAX_VALUES:
            break
    return kept


class ConversationStore:
    """The conversations of this service, on the application's shared records."""

    def __init__(self, records: Any) -> None:
        self._records = records

    @staticmethod
    def key(*parts: str) -> str:
        return json.dumps(parts, ensure_ascii=False)

    async def known(self, key: str) -> bool:
        """Whether this conversation ever had an image or a question here."""
        return await self._records.get(KIND, key) is not None

    async def load(self, key: str) -> Conversation:
        stored = await self._records.get(KIND, key)
        if stored is None:
            return Conversation()
        try:
            return Conversation.model_validate_json(stored)
        except ValidationError:                              # written by another version: started again, never half read
            logger.warning("diagnostic_conversation_reset reason=unreadable")
            return Conversation()

    async def save(self, key: str, conversation: Conversation) -> None:
        await self._records.put(KIND, key, conversation.model_dump_json(), seconds_kept())

    async def keep_image(self, key: str, sha256: str, data: bytes) -> None:
        await self._records.put(IMAGE_KIND, self.key(key, sha256), base64.b64encode(data).decode("ascii"), IMAGE_SECONDS)

    async def image(self, key: str, sha256: str) -> bytes | None:
        stored = await self._records.get(IMAGE_KIND, self.key(key, sha256))
        return base64.b64decode(stored) if stored else None

    async def drop_image(self, key: str, sha256: str) -> None:
        await self._records.drop(IMAGE_KIND, self.key(key, sha256))
