"""One row in ``accounts.account_audit_logs`` for every consultation and clinical-note action (append-only in the database). Codes and ids only.

``read``: a read whose audit row cannot be written is refused (503), the rule of the staff EHR routes. ``wrote``: the change is already stored with its own
history (consent rows, note review events), so a failed audit row is logged as an error and the answer stands."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.staff_audit_log import account_audit_logs

logger = logging.getLogger("uvicorn.error")


def _write(db: Session, *, auth: Any, account: Any, action: str, outcome: str, patient_id: Optional[int], provider_id: Optional[int],
           resource_type: str, resource_id: Optional[str]) -> None:
    staff = getattr(auth, "staff", None)
    who = (dict(actor_type="staff", user_id=staff.user_id, membership_id=staff.membership_id) if staff is not None
           else dict(actor_type="patient", patient_account_id=account) if account is not None
           else dict(actor_type="patient", patient_account_id=patient_id, safe_details='{"proof":"verified_phone"}'))        # the database asks which patient; not signed in
    provider = getattr(getattr(auth, "provider", None), "id", None) or provider_id
    try:
        db.execute(insert(account_audit_logs).values(provider_id=provider, patient_id=patient_id, action=action, resource_type=resource_type,
                                                     resource_id=resource_id, outcome=outcome, created_at=datetime.now(timezone.utc), **who))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def read(db: Session, *, action: str, auth: Any = None, account: Optional[int] = None, patient_id: Optional[int] = None, provider_id: Optional[int] = None,
         resource_type: str = "clinical_note", resource_id: Optional[str] = None) -> None:
    try:
        _write(db, auth=auth, account=account, action=action, outcome="success", patient_id=patient_id, provider_id=provider_id,
               resource_type=resource_type, resource_id=resource_id)
    except SQLAlchemyError:
        logger.error("clinical_audit_write_failed action=%s", action)
        raise HTTPException(status_code=503, detail={"code": "AUDIT_UNAVAILABLE",
                                                     "message": "The record cannot be shown because the access could not be recorded."}) from None


def wrote(db: Session, *, action: str, auth: Any = None, account: Optional[int] = None, patient_id: Optional[int] = None, provider_id: Optional[int] = None,
          outcome: str = "success", resource_type: str = "clinical_note", resource_id: Optional[str] = None) -> None:
    try:
        _write(db, auth=auth, account=account, action=action, outcome=outcome, patient_id=patient_id, provider_id=provider_id,
               resource_type=resource_type, resource_id=resource_id)
    except SQLAlchemyError:
        logger.error("clinical_audit_write_failed action=%s outcome=%s", action, outcome)
