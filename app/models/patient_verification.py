"""One-time-code challenge for patient verification (F2).

Holds only hashes: the code (keyed hash), never the code itself, and the PHONE the code was sent to (keyed hash). A challenge proves control
of that phone and nothing else: it holds no national ID (not even a hash) and no reference to a patient. The row is also the audit trail of
the verification: who asked (service), for which provider, when, how many wrong codes, how it ended. Nothing here is a national ID, a phone
number or a code.
"""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

STATUSES = ("pending", "verified", "locked", "revoked")
SUBJECT_KINDS = ("booking", "manage", "decoy")


class PatientVerificationChallenge(Base):
    __tablename__ = "otp_verifications"

    __table_args__ = (
        CheckConstraint("status IN ('pending','verified','locked','revoked')", name="ck_pvc_status"),
        CheckConstraint("subject_kind IN ('booking','manage','decoy')", name="ck_pvc_subject_kind"),
        CheckConstraint("channel IN ('whatsapp','sms')", name="ck_pvc_channel"),
        CheckConstraint("delivery_status IN ('sent','failed','suppressed')", name="ck_pvc_delivery_status"),
        CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="ck_pvc_attempts"),
        Index("ix_pvc_provider_subject_created", "provider_id", "subject_hash", "created_at"),
        Index("ix_pvc_provider_service_created", "provider_id", "service_name", "created_at"),
        Index("ix_pvc_expires", "expires_at"),
        {"schema": "booking_ai", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=False)

    subject_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_kind: Mapped[str] = mapped_column(String(12), nullable=False)

    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    operations: Mapped[str] = mapped_column(String(100), nullable=False)
    service_name: Mapped[str] = mapped_column(String(100), nullable=False)

    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(12), nullable=False, default="sent")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credential_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)