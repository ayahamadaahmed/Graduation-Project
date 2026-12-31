"""AI conversation storage (feature adoption Step 2, adapted from the teammate's conversation / escalation / execution-log tables).

Privacy by construction: these tables hold NO message text, NO reply text, NO tool arguments or results, NO national ID, phone,
name, code or token. A session is stored only as a keyed hash of its id (HMAC-SHA256, domain ``ai-session``). Every other text
column is a short machine code that both the code (app/services/ai_conversation_recorder.py) and a database CHECK restrict to
``[A-Za-z0-9_.:-]``, so free text cannot be written even by mistake.

Tenant isolation: a ``provider`` conversation always names its provider; a ``global`` conversation (Global AI, no provider chosen
yet) never does, and may only REFER to the provider it was handed over to (``handoff_provider_id``). Escalations always belong to a
provider. Child rows carry the provider of their conversation and reference it through a composite (provider_id, id) key.

The tables exist in the database (booking_ai) and are never created by this module. Their keys are integer identities; the
two append-only tables have triggers, so SQLAlchemy must not use an OUTPUT clause (implicit_returning=False).
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SCOPES = ("global", "provider")
ENTRY_POINTS = ("global_ai", "ai_chat")
CHANNELS = ("web", "mobile", "voice", "whatsapp")
CONVERSATION_STATUSES = ("active", "escalated", "closed")
TURN_OUTCOMES = ("ok", "client_error", "unavailable", "error")
TOOL_STATUSES = ("ok", "tool_error", "timeout", "error")
ESCALATION_REASONS = ("patient_request", "agent_unable", "safety", "complaint", "technical", "other")
ESCALATION_PRIORITIES = ("normal", "urgent")
ESCALATION_STATUSES = ("open", "acknowledged", "resolved", "cancelled")
ESCALATION_RESOLUTIONS = ("handled", "no_response", "duplicate", "not_needed", "other")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class ConversationSession(Base):
    __tablename__ = "conversation_sessions"
    __table_args__ = (
        CheckConstraint(_in("scope", SCOPES), name="ck_cs_scope"),
        CheckConstraint(_in("entry_point", ENTRY_POINTS), name="ck_cs_entry_point"),
        CheckConstraint(_in("channel", CHANNELS), name="ck_cs_channel"),
        CheckConstraint(_in("status", CONVERSATION_STATUSES), name="ck_cs_status"),
        CheckConstraint("turn_count >= 0", name="ck_cs_turn_count"),
        CheckConstraint(
            "(scope = 'global' AND provider_id IS NULL AND entry_point = 'global_ai') OR "
            "(scope = 'provider' AND provider_id IS NOT NULL AND handoff_provider_id IS NULL AND entry_point = 'ai_chat')",
            name="ck_cs_scope_provider",
        ),
        CheckConstraint("(handoff_provider_id IS NULL AND handed_off_at IS NULL) OR "
                        "(handoff_provider_id IS NOT NULL AND handed_off_at IS NOT NULL)", name="ck_cs_handoff"),
        CheckConstraint("LEN(session_hash) = 64 AND session_hash NOT LIKE '%[^0-9a-f]%'", name="ck_cs_session_hash"),
        UniqueConstraint("provider_id", "id", name="uq_cs_provider_id"),
        Index("ux_cs_provider_session", "provider_id", "session_hash", unique=True,
              mssql_where=text("provider_id IS NOT NULL"), sqlite_where=text("provider_id IS NOT NULL")),
        Index("ux_cs_global_session", "session_hash", unique=True,
              mssql_where=text("provider_id IS NULL"), sqlite_where=text("provider_id IS NULL")),
        Index("ix_cs_provider_last_activity", "provider_id", "last_activity_at"),
        {"schema": "booking_ai", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    scope: Mapped[str] = mapped_column(String(10), nullable=False)
    provider_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=True)
    handoff_provider_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=True)
    session_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_point: Mapped[str] = mapped_column(String(20), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    service_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    turn_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
    handed_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HumanEscalation(Base):
    __tablename__ = "human_escalations"
    __table_args__ = (
        ForeignKeyConstraint(["provider_id", "conversation_id"],
                             ["booking_ai.conversation_sessions.provider_id", "booking_ai.conversation_sessions.id"],
                             name="fk_he_conversation_tenant"),
        CheckConstraint(_in("reason", ESCALATION_REASONS), name="ck_he_reason"),
        CheckConstraint(_in("priority", ESCALATION_PRIORITIES), name="ck_he_priority"),
        CheckConstraint(_in("status", ESCALATION_STATUSES), name="ck_he_status"),
        CheckConstraint(_in("channel", CHANNELS), name="ck_he_channel"),
        CheckConstraint("resolution IS NULL OR " + _in("resolution", ESCALATION_RESOLUTIONS), name="ck_he_resolution"),
        CheckConstraint(
            "(status = 'open' AND acknowledged_at IS NULL AND resolved_at IS NULL AND resolution IS NULL) OR "
            "(status = 'acknowledged' AND acknowledged_at IS NOT NULL AND resolved_at IS NULL AND resolution IS NULL) OR "
            "(status IN ('resolved', 'cancelled') AND resolved_at IS NOT NULL AND resolution IS NOT NULL)",
            name="ck_he_lifecycle",
        ),
        # at most one escalation in progress per conversation
        Index("ux_he_one_active", "conversation_id", unique=True,
              mssql_where=text("status IN ('open', 'acknowledged')"), sqlite_where=text("status IN ('open', 'acknowledged')")),
        Index("ix_he_provider_status_created", "provider_id", "status", "created_at"),
        Index("ix_he_conversation", "conversation_id"),
        {"schema": "booking_ai", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    conversation_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.conversation_sessions.id"), nullable=False)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(30), nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'normal'"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'open'"))
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_by_service: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by_membership_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("accounts.staff_permissions.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_membership_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("accounts.staff_permissions.id"), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(20), nullable=True)


def _code_check(column: str, name: str) -> CheckConstraint:
    # machine codes only: letters, digits and _ . : - (no spaces, so no sentence can be stored)
    return CheckConstraint(f"{column} IS NULL OR {column} NOT LIKE '%[^A-Za-z0-9_.:-]%'", name=name)


class AgentExecutionLog(Base):
    """One AI turn. Append-only (INSTEAD OF UPDATE, DELETE trigger in the database)."""

    __tablename__ = "agent_execution_logs"
    __table_args__ = (
        UniqueConstraint("conversation_id", "turn_index", name="uq_ael_conversation_turn"),
        CheckConstraint(_in("entry_point", ENTRY_POINTS), name="ck_ael_entry_point"),
        CheckConstraint(_in("channel", CHANNELS), name="ck_ael_channel"),
        CheckConstraint(_in("outcome", TURN_OUTCOMES), name="ck_ael_outcome"),
        CheckConstraint("turn_index >= 1", name="ck_ael_turn_index"),
        CheckConstraint("http_status BETWEEN 100 AND 599", name="ck_ael_http_status"),
        CheckConstraint("latency_ms >= 0 AND tool_call_count >= 0 AND tool_error_count >= 0 AND tool_error_count <= tool_call_count",
                        name="ck_ael_counts"),
        _code_check("action", "ck_ael_action_code"),
        _code_check("stage", "ck_ael_stage_code"),
        _code_check("intent", "ck_ael_intent_code"),
        _code_check("error_code", "ck_ael_error_code"),
        _code_check("reply_source", "ck_ael_reply_source_code"),
        _code_check("language", "ck_ael_language_code"),
        Index("ix_ael_provider_created", "provider_id", "created_at"),
        {"schema": "booking_ai", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.conversation_sessions.id"), nullable=True)
    provider_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=True)
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_point: Mapped[str] = mapped_column(String(20), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    http_status: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    action: Mapped[str | None] = mapped_column(String(50), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    intent: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reply_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    handoff_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("0"))
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    tool_error_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())


class AgentToolCall(Base):
    """One MCP tool call of a turn: name, status, time and error kind. Never arguments or results. Append-only."""

    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        UniqueConstraint("execution_log_id", "call_index", name="uq_atc_log_call"),
        CheckConstraint(_in("status", TOOL_STATUSES), name="ck_atc_status"),
        CheckConstraint("call_index >= 1", name="ck_atc_call_index"),
        CheckConstraint("latency_ms >= 0", name="ck_atc_latency"),
        CheckConstraint("http_status IS NULL OR http_status BETWEEN 100 AND 599", name="ck_atc_http_status"),
        _code_check("tool_name", "ck_atc_tool_name_code"),
        _code_check("reason", "ck_atc_reason_code"),
        Index("ix_atc_tool_created", "tool_name", "created_at"),
        Index("ix_atc_provider_created", "provider_id", "created_at"),
        {"schema": "booking_ai", "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    execution_log_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.agent_execution_logs.id"), nullable=False)
    provider_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=True)
    call_index: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    http_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
