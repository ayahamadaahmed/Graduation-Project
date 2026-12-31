"""Storage of AI conversation records, turns, tool calls and human escalations (feature adoption Step 2).

Every read is bound to a provider (tenant) or, for a Global conversation, to ``provider_id IS NULL``; a session is found only by
the keyed hash of its id. Nothing here builds SQL text from input. The service that calls it owns the transaction.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_conversation import AgentExecutionLog, AgentToolCall, ConversationSession, HumanEscalation

ACTIVE_ESCALATION_STATUSES = ("open", "acknowledged")


class AIConversationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    # ------------------------------------------------------------ conversations
    def find_conversation(self, *, provider_id: int | None, session_hash: str) -> ConversationSession | None:
        statement = select(ConversationSession).where(ConversationSession.session_hash == session_hash)
        if provider_id is None:
            statement = statement.where(ConversationSession.provider_id.is_(None), ConversationSession.scope == "global")
        else:
            statement = statement.where(ConversationSession.provider_id == provider_id, ConversationSession.scope == "provider")
        return self.session.scalars(statement.limit(1)).first()

    def add_conversation(
        self,
        *,
        provider_id: int | None,
        session_hash: str,
        entry_point: str,
        channel: str,
        service_name: str | None,
        now: datetime,
    ) -> ConversationSession:
        row = ConversationSession(
            scope="global" if provider_id is None else "provider",
            provider_id=provider_id,
            handoff_provider_id=None,
            session_hash=session_hash,
            entry_point=entry_point,
            channel=channel,
            service_name=service_name,
            status="active",
            turn_count=0,
            started_at=now,
            last_activity_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return row

    # ------------------------------------------------------------ turns (append-only)
    def add_turn(self, *, conversation: ConversationSession, values: dict, tool_calls: list[dict], now: datetime) -> AgentExecutionLog:
        conversation.turn_count = int(conversation.turn_count or 0) + 1
        conversation.last_activity_at = now
        # the database requires a turn's channel to be its conversation's channel (trigger tr_p37_execution_scope)
        values = {**values, "channel": conversation.channel}
        log = AgentExecutionLog(
            conversation_id=conversation.id,
            provider_id=conversation.provider_id,
            turn_index=conversation.turn_count,
            created_at=now,
            **values,
        )
        self.session.add(log)
        self.session.flush()
        for index, call in enumerate(tool_calls, start=1):
            self.session.add(AgentToolCall(
                execution_log_id=log.id,
                provider_id=conversation.provider_id,
                call_index=index,
                created_at=now,
                **call,
            ))
        self.session.flush()
        return log

    # ------------------------------------------------------------ escalations
    def active_escalation(self, *, provider_id: int, conversation_id: int) -> HumanEscalation | None:
        return self.session.scalars(select(HumanEscalation).where(
            HumanEscalation.provider_id == provider_id,
            HumanEscalation.conversation_id == conversation_id,
            HumanEscalation.status.in_(ACTIVE_ESCALATION_STATUSES),
        ).limit(1)).first()

    def add_escalation(self, row: HumanEscalation) -> HumanEscalation:
        self.session.add(row)
        self.session.flush()
        return row

    def get_escalation(self, *, provider_id: int, escalation_id: int) -> HumanEscalation | None:
        return self.session.scalars(select(HumanEscalation).where(
            HumanEscalation.provider_id == provider_id, HumanEscalation.id == escalation_id).limit(1)).first()

    def get_conversation(self, *, provider_id: int, conversation_id: int) -> ConversationSession | None:
        return self.session.scalars(select(ConversationSession).where(
            ConversationSession.provider_id == provider_id, ConversationSession.id == conversation_id).limit(1)).first()

    def list_escalations(self, *, provider_id: int, statuses: tuple[str, ...] | None, limit: int, offset: int) -> tuple[list, int]:
        filters = [HumanEscalation.provider_id == provider_id]
        if statuses:
            filters.append(HumanEscalation.status.in_(statuses))
        rows = list(self.session.scalars(
            select(HumanEscalation).where(*filters)
            .order_by(HumanEscalation.created_at.desc(), HumanEscalation.id).offset(offset).limit(limit)))
        total = int(self.session.scalar(select(func.count()).select_from(HumanEscalation).where(*filters)) or 0)
        return rows, total
