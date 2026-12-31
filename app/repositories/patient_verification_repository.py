"""Storage of verification challenges. The two state changes that matter (count a wrong attempt, accept the code) are single
conditional UPDATE statements, so two parallel requests can never both succeed and can never exceed the attempt limit."""
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.patient_verification import PatientVerificationChallenge as Challenge


class PatientVerificationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ---------------------------------------------------------------- reads
    def get(self, challenge_id: int) -> Challenge | None:
        # expire any cached copy: a conditional UPDATE changed the row behind the identity map
        self.session.expire_all()
        return self.session.get(Challenge, challenge_id)

    def count_for_subject_since(self, *, provider_id: int, subject_hash: str, since: datetime) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Challenge).where(
                Challenge.provider_id == provider_id, Challenge.subject_hash == subject_hash, Challenge.created_at >= since
            )
        ) or 0

    def latest_for_subject(self, *, provider_id: int, subject_hash: str) -> datetime | None:
        return self.session.scalar(
            select(func.max(Challenge.created_at)).where(
                Challenge.provider_id == provider_id, Challenge.subject_hash == subject_hash
            )
        )

    def count_for_service_since(self, *, provider_id: int, service_name: str, since: datetime) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Challenge).where(
                Challenge.provider_id == provider_id, Challenge.service_name == service_name, Challenge.created_at >= since
            )
        ) or 0

    # --------------------------------------------------------------- writes
    def add(self, challenge: Challenge) -> None:
        self.session.add(challenge)
        self.session.flush()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def set_delivery_status(self, challenge_id: int, delivery_status: str) -> None:
        self.session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id)
            .values(delivery_status=delivery_status)
            .execution_options(synchronize_session=False)
        )

    def register_attempt(self, *, challenge_id: int, now: datetime) -> bool:
        """Count one attempt, only while the challenge is pending, unexpired and under its limit. False = not counted."""
        result = self.session.execute(
            update(Challenge)
            .where(
                Challenge.id == challenge_id,
                Challenge.status == "pending",
                Challenge.expires_at > now,
                Challenge.attempts < Challenge.max_attempts,
            )
            .values(attempts=Challenge.attempts + 1)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def accept(self, *, challenge_id: int, now: datetime, credential_expires_at: datetime) -> bool:
        """pending -> verified, exactly once. A second request with the same (correct) code gets False."""
        result = self.session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.status == "pending", Challenge.expires_at > now)
            .values(status="verified", verified_at=now, credential_expires_at=credential_expires_at)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def lock(self, *, challenge_id: int) -> None:
        self.session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.status == "pending")
            .values(status="locked")
            .execution_options(synchronize_session=False)
        )

    def revoke(self, *, challenge_id: int, provider_id: int, service_name: str, now: datetime) -> bool:
        result = self.session.execute(
            update(Challenge)
            .where(
                Challenge.id == challenge_id,
                Challenge.provider_id == provider_id,
                Challenge.service_name == service_name,
                Challenge.status.in_(("pending", "verified")),
            )
            .values(status="revoked", revoked_at=now)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1