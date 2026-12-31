"""Human escalation of an AI conversation (feature adoption Step 2).

  * a verified SERVICE of a provider (the AI chat or voice channel, scope ``ai:escalate``) asks for a human: the conversation of
    that provider and session is found by the keyed hash of the session id (created if this is its first record) and one escalation
    is opened. A conversation has at most one escalation in progress;
  * that provider's STAFF (Provider Admin by role; a receptionist with the grant ``ai.escalation.manage``) list, acknowledge and
    resolve them. Every staff action is written to staff_audit_logs. Another provider's escalation is never visible (404);
  * an escalation holds only codes (reason, priority, channel, status, resolution) and times: no message text, no patient data.

A Global conversation has no provider, so it cannot be escalated here: a human hand-off needs a provider whose staff answer it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.models.ai_conversation import ESCALATION_RESOLUTIONS, ESCALATION_STATUSES, HumanEscalation
from app.repositories.ai_conversation_repository import AIConversationRepository
from app.services.ai_conversation_recorder import channel as channel_code, service_name as service_code, session_hash


def _error(http: int, error: str, message: str) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": error, "message": message})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def escalation_out(row: HumanEscalation) -> dict[str, Any]:
    return {
        "id": row.id, "conversation_id": row.conversation_id, "reason": row.reason, "priority": row.priority, "status": row.status,
        "channel": row.channel, "requested_by_service": row.requested_by_service, "created_at": row.created_at,
        "acknowledged_at": row.acknowledged_at, "resolved_at": row.resolved_at, "resolution": row.resolution,
    }


class AIEscalationService:
    def __init__(self, *, repository: AIConversationRepository, audit: Any = None, enabled: bool, clock=_now) -> None:
        self.repository = repository
        self.audit = audit
        self.enabled = enabled
        self.clock = clock

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "AI_STORAGE_DISABLED", "Conversation storage is not enabled yet.")

    # ------------------------------------------------------------ service side
    def request_escalation(self, *, provider_id: UUID, service: str, session_id: str, channel: str, reason: str,
                           priority: str) -> dict[str, Any]:
        self._require_enabled()
        repo = self.repository
        now = self.clock()
        digest = session_hash(session_id)
        try:
            conversation = repo.find_conversation(provider_id=provider_id, session_hash=digest)
            if conversation is None:
                conversation = repo.add_conversation(provider_id=provider_id, session_hash=digest, entry_point="ai_chat",
                                                     channel=channel_code(channel), service_name=service_code(service), now=now)
            if repo.active_escalation(provider_id=provider_id, conversation_id=conversation.id) is not None:
                raise _error(status.HTTP_409_CONFLICT, "ESCALATION_ALREADY_OPEN", "This conversation already has an escalation in progress.")
            row = repo.add_escalation(HumanEscalation(
                id=uuid4(), conversation_id=conversation.id, provider_id=provider_id, reason=reason, priority=priority, status="open",
                channel=channel_code(channel), requested_by_service=service_code(service) or "unknown", created_at=now))
            conversation.status = "escalated"
            conversation.escalated_at = now
            conversation.last_activity_at = now
            repo.commit()
        except IntegrityError as exc:
            repo.rollback()
            raise _error(status.HTTP_409_CONFLICT, "ESCALATION_ALREADY_OPEN", "This conversation already has an escalation in progress.") from exc
        except HTTPException:
            repo.rollback()
            raise
        except Exception:
            repo.rollback()
            raise
        return escalation_out(row)

    # ------------------------------------------------------------ staff side
    def _audit(self, staff, action: str, outcome: str, resource_id: str | None = None) -> None:
        if self.audit is not None:
            self.audit.record(provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id, action=action,
                              resource_type="human_escalation", resource_id=resource_id, outcome=outcome)

    def list_for_staff(self, *, staff, status_filter: str | None, limit: int, offset: int) -> dict[str, Any]:
        self._require_enabled()
        if status_filter is not None and status_filter not in ESCALATION_STATUSES + ("active",):
            raise _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_STATUS", "Unknown escalation status.")
        statuses = ("open", "acknowledged") if status_filter == "active" else ((status_filter,) if status_filter else None)
        rows, total = self.repository.list_escalations(provider_id=staff.provider_id, statuses=statuses, limit=limit, offset=offset)
        self._audit(staff, "ai_escalation.list", "success")
        return {"items": [escalation_out(r) for r in rows], "total": total, "limit": limit, "offset": offset}

    def _staff_row(self, staff, escalation_id: UUID, action: str) -> HumanEscalation:
        row = self.repository.get_escalation(provider_id=staff.provider_id, escalation_id=escalation_id)
        if row is None:
            self._audit(staff, action, "not_found", str(escalation_id))
            raise _error(status.HTTP_404_NOT_FOUND, "ESCALATION_NOT_FOUND", "The escalation was not found.")
        return row

    def acknowledge(self, *, staff, escalation_id: UUID) -> dict[str, Any]:
        self._require_enabled()
        action = "ai_escalation.acknowledge"
        row = self._staff_row(staff, escalation_id, action)
        if row.status != "open":
            self.repository.rollback()
            self._audit(staff, action, "denied", str(escalation_id))
            raise _error(status.HTTP_409_CONFLICT, "ESCALATION_NOT_OPEN", "Only an open escalation can be acknowledged.")
        row.status, row.acknowledged_at, row.acknowledged_by_membership_id = "acknowledged", self.clock(), staff.membership_id
        self.repository.commit()
        self._audit(staff, action, "success", str(escalation_id))
        return escalation_out(row)

    def resolve(self, *, staff, escalation_id: UUID, resolution: str) -> dict[str, Any]:
        self._require_enabled()
        action = "ai_escalation.resolve"
        if resolution not in ESCALATION_RESOLUTIONS:
            raise _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_RESOLUTION", "Unknown resolution.")
        row = self._staff_row(staff, escalation_id, action)
        if row.status not in ("open", "acknowledged"):
            self.repository.rollback()
            self._audit(staff, action, "denied", str(escalation_id))
            raise _error(status.HTTP_409_CONFLICT, "ESCALATION_ALREADY_CLOSED", "This escalation is already closed.")
        now = self.clock()
        row.status, row.resolved_at, row.resolved_by_membership_id, row.resolution = "resolved", now, staff.membership_id, resolution
        conversation = self.repository.get_conversation(provider_id=staff.provider_id, conversation_id=row.conversation_id)
        if conversation is not None and conversation.status == "escalated":
            conversation.status = "active"
            conversation.last_activity_at = now
        self.repository.commit()
        self._audit(staff, action, "success", str(escalation_id))
        return escalation_out(row)
