"""The patient's known allergies and current medicines for the Clinical Notes safety checks: a draft is compared with them when it is made, and again at approval
(``CHART_CHANGED`` when the chart now conflicts).

Read through the database's own rule, the existing view ``clinical_notes.agent_v_chart_context``: this verified doctor, an active care relationship, records.read, and
other clinics' entries only where a share grant allows them. Each read is recorded by the existing procedure ``clinical_notes.record_chart_read`` (counts and hashes,
no text). Nothing read here is sent to a language model: the extractor gets the transcript alone. A chart that cannot be read, or whose reading cannot be recorded,
stops the step (``CHART_UNAVAILABLE``): a note is never presented as checked when it was not."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy import Boolean, Column, Integer, MetaData, Table, Unicode, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clinical_notes.db_context import DbContextUnavailable
from app.clinical_notes.db_doors import call

chart_context = Table("agent_v_chart_context", MetaData(), Column("patient_id", Integer), Column("kind", Unicode(16)), Column("item_text", Unicode(200)),
                      Column("detail_text", Unicode()), Column("is_shared", Boolean), schema="clinical_notes")


class SqlChartContext:
    def __init__(self, session_factory: Callable[[], Session], scope: Any, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._sessions, self._scope, self._clock = session_factory, scope, clock

    async def fetch(self, ctx: Any, patient_ref: str, *, purpose: Any, note_id: Optional[str] = None) -> Any:
        from medscribe.domain.enums import ErrorCode
        from medscribe.domain.errors import WorkflowError
        from medscribe.ports.chart_context import ChartSnapshot

        s, now, v = self._scope, self._clock(), chart_context.alias("v")
        if ctx.tenant_id != s.tenant_id or ctx.doctor_ref != str(s.doctor_id) or patient_ref != str(s.patient_id):
            raise WorkflowError(ErrorCode.NOT_AUTHORIZED, "The chart does not belong to this consultation.")
        try:
            with self._sessions() as db, db.begin():
                rows = db.execute(select(v.c.kind, v.c.item_text, v.c.detail_text, v.c.is_shared).where(v.c.patient_id == s.patient_id)).all()
                allergies = [r.item_text for r in rows if r.kind == "allergy"]
                medicines = [" ".join(x for x in (r.item_text, r.detail_text) if x) for r in rows if r.kind == "medication"]
                snapshot = ChartSnapshot.build(allergies, medicines, now)
                call(db, "record_chart_read", provider_id=s.provider_id, doctor_id=s.doctor_id, patient_id=s.patient_id, purpose=str(getattr(purpose, "value", purpose)),
                     allergy_count=len(allergies), medication_count=len(medicines), shared_count=sum(1 for r in rows if r.is_shared), chart_fingerprint=snapshot.fingerprint)
        except (SQLAlchemyError, DbContextUnavailable):
            raise WorkflowError(ErrorCode.CHART_UNAVAILABLE, "The patient's chart could not be read.") from None
        return snapshot
