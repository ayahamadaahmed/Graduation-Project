"""Catalog management for the Provider Admin (P3-06 doctors, P3-08 services; specialties and the links between them).

A Provider Admin manages the catalog of THEIR provider only (the provider comes from the verified credential; a row of another
provider is "not found"). Rows are never deleted, only deactivated (22 tables reference a provider and appointments reference doctors
and services); the codes of specialties and services never change. Every change and its audit row (staff_audit_logs, ids only) are
saved in ONE transaction and a failed audit write rolls the change back.
"""
import functools

from fastapi import HTTPException

from app.models.doctor import Doctor, DoctorBranch, DoctorService
from app.models.service import Service
from app.models.specialty import Specialty
from app.models.staff_audit_log import StaffAuditLog
from app.repositories.catalog_admin_repository import CatalogAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.security.staff_context import StaffContext
from app.services.catalog_admin_values import DOCTOR_STATUS_ON_CREATE


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra})


def _refuse_unstored(data: dict, *fields: str) -> dict:
    """Fields the database has no column for (deferred): an empty value is accepted and dropped, a real value is refused."""
    for field in fields:
        if data.get(field) not in (None, ""):
            raise _error(422, "FIELD_NOT_STORED", f"{field} cannot be saved yet: the database has no column for it.")
    return {key: value for key, value in data.items() if key not in fields}


_VOICE = ("voice_label_ar", "voice_label_en", "voice_featured_rank")


def _atomic(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.repository.rollback()
            raise

    return wrapper


class _Base:
    resource = ""
    table = ""
    model = None

    def __init__(self, *, repository: CatalogAdminRepository, audit: StaffAuditRepository, provider_id: int) -> None:
        self.repository = repository
        self.audit = audit
        self.provider_id = provider_id

    def _guard(self, actor: StaffContext) -> None:
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")

    def _audit(self, actor: StaffContext, action: str, row_id: int | None, outcome: str = "success") -> None:
        self.audit.add(
            StaffAuditLog(
                provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id, patient_id=None,
                action=f"{self.resource}.{action}", resource_type=self.resource, resource_id=str(row_id) if row_id else None, outcome=outcome)
        )

    def _own(self, actor: StaffContext, row_id: int):
        self._guard(actor)
        row = self.repository.get(self.model, provider_id=self.provider_id, row_id=row_id)
        if row is None:
            raise _error(404, f"{self.resource.upper()}_NOT_FOUND", f"No {self.resource} of this provider matches this id.")
        return row

    def _finish(self, actor: StaffContext, action: str, row) -> None:
        self.repository.touch(self.table, row.id)
        self._audit(actor, action, row.id)
        self.repository.commit()

    def _refuse(self, actor: StaffContext, action: str, row_id: int | None, status: int, code: str, message: str):
        self._audit(actor, action, row_id, "denied")
        self.repository.commit()
        raise _error(status, code, message)

    def get(self, actor: StaffContext, row_id: int):
        return self._own(actor, row_id)

    def list_rows(self, actor: StaffContext, *, conditions: list, order, limit: int, offset: int):
        self._guard(actor)
        return self.repository.list_rows(self.model, provider_id=self.provider_id, conditions=conditions, order=order, limit=limit, offset=offset)

    def _set_fields(self, row, changes: dict) -> None:
        for key, value in changes.items():
            setattr(row, key, value)


class SpecialtyAdminService(_Base):
    resource, table, model = "specialty", "specialties", Specialty

    @_atomic
    def create(self, actor: StaffContext, data: dict) -> Specialty:
        self._guard(actor)
        code = data["code"].upper()
        if self.repository.code_taken(Specialty, provider_id=self.provider_id, code=code):
            self._refuse(actor, "create", None, 409, "SPECIALTY_CODE_EXISTS", "This provider already has a specialty with this code.")
        row = self.repository.add(Specialty(provider_id=self.provider_id, is_active=True, **{**data, "code": code}))
        self._audit(actor, "create", row.id)
        self.repository.commit()
        return row

    @_atomic
    def update(self, actor: StaffContext, row_id: int, changes: dict) -> Specialty:
        row = self._own(actor, row_id)
        self._set_fields(row, changes)
        self._finish(actor, "update", row)
        return row

    @_atomic
    def set_active(self, actor: StaffContext, row_id: int, active: bool) -> Specialty:
        row = self._own(actor, row_id)
        if not active and row.is_active and self.repository.active_doctors_of_specialty(provider_id=self.provider_id, specialty_id=row.id):
            self._refuse(actor, "deactivate", row.id, 409, "SPECIALTY_IN_USE", "Active doctors still belong to this specialty.")
        row.is_active = active
        self._finish(actor, "activate" if active else "deactivate", row)
        return row


class ServiceAdminService(_Base):
    resource, table, model = "service", "services", Service

    @_atomic
    def create(self, actor: StaffContext, data: dict) -> Service:
        self._guard(actor)
        data = _refuse_unstored(data, *_VOICE)
        code = data["code"].upper()
        if self.repository.code_taken(Service, provider_id=self.provider_id, code=code):
            self._refuse(actor, "create", None, 409, "SERVICE_CODE_EXISTS", "This provider already has a service with this code.")
        row = self.repository.add(Service(provider_id=self.provider_id, is_active=True, **{**data, "code": code}))
        self._audit(actor, "create", row.id)
        self.repository.commit()
        return row

    @_atomic
    def update(self, actor: StaffContext, row_id: int, changes: dict) -> Service:
        row = self._own(actor, row_id)
        changes = _refuse_unstored(changes, *_VOICE)
        merged_prep = changes.get("requires_preparation", row.requires_preparation)
        if merged_prep and not (changes.get("preparation_instructions_ar", row.preparation_instructions_ar)
                                or changes.get("preparation_instructions_en", row.preparation_instructions_en)):
            raise _error(422, "PREPARATION_INSTRUCTIONS_REQUIRED", "A service that requires preparation needs instructions.")
        self._set_fields(row, changes)
        self._finish(actor, "update", row)
        return row

    @_atomic
    def set_active(self, actor: StaffContext, row_id: int, active: bool) -> Service:
        row = self._own(actor, row_id)
        row.is_active = active
        self._finish(actor, "activate" if active else "deactivate", row)
        return row

    @_atomic
    def set_specialties(self, actor: StaffContext, row_id: int, specialty_ids: list[int]) -> list[int]:
        row = self._own(actor, row_id)
        unique = list(dict.fromkeys(specialty_ids))
        found = {s.id: s for s in self.repository.specialties_by_ids(provider_id=self.provider_id, ids=unique)}
        if len(found) != len(unique) or any(not s.is_active for s in found.values()):
            raise _error(404, "SPECIALTY_NOT_FOUND", "Every specialty must be an active specialty of this provider.")
        self.repository.replace_service_specialties(provider_id=self.provider_id, service_id=row.id, specialty_ids=unique)
        self._audit(actor, "set_specialties", row.id)
        self.repository.commit()
        return unique

    def specialties_of(self, actor: StaffContext, row_id: int) -> list[int]:
        row = self._own(actor, row_id)
        return self.repository.service_specialty_ids(provider_id=self.provider_id, service_id=row.id)


class DoctorAdminService(_Base):
    resource, table, model = "doctor", "doctors", Doctor

    def _specialty(self, specialty_id: int) -> Specialty:
        found = self.repository.active_specialty(provider_id=self.provider_id, specialty_id=specialty_id)
        if found is None:
            raise _error(404, "SPECIALTY_NOT_FOUND", "The specialty must be an active specialty of this provider.")
        return found

    def _license_free(self, actor: StaffContext, license_number: str | None, exclude_id: int | None, action: str) -> None:
        if license_number and self.repository.license_taken(provider_id=self.provider_id, license_number=license_number, exclude_id=exclude_id):
            self._refuse(actor, action, exclude_id, 409, "LICENSE_NUMBER_EXISTS", "Another doctor of this provider already has this license number.")

    @_atomic
    def create(self, actor: StaffContext, data: dict) -> Doctor:
        self._guard(actor)
        data = _refuse_unstored(data, "photo_url")
        self._specialty(data["specialty_id"])
        self._license_free(actor, data.get("license_number"), None, "create")
        row = self.repository.add(Doctor(
            provider_id=self.provider_id, review_count=0, verification_status=DOCTOR_STATUS_ON_CREATE, is_active=True, **data))
        self._audit(actor, "create", row.id)
        self.repository.commit()
        return row

    @_atomic
    def update(self, actor: StaffContext, row_id: int, changes: dict) -> Doctor:
        row = self._own(actor, row_id)
        changes = _refuse_unstored(changes, "photo_url")
        if "specialty_id" in changes:
            self._specialty(changes["specialty_id"])
        if "license_number" in changes:
            self._license_free(actor, changes["license_number"], row.id, "update")
        self._set_fields(row, changes)
        self._finish(actor, "update", row)
        return row

    @_atomic
    def set_active(self, actor: StaffContext, row_id: int, active: bool) -> Doctor:
        row = self._own(actor, row_id)
        if active:
            self._specialty(row.specialty_id)
        row.is_active = active
        self._finish(actor, "activate" if active else "deactivate", row)
        return row

    @_atomic
    def set_branches(self, actor: StaffContext, row_id: int, items: list[dict]) -> list[DoctorBranch]:
        row = self._own(actor, row_id)
        ids = [i["branch_id"] for i in items]
        if len(set(ids)) != len(ids):
            raise _error(422, "DUPLICATE_BRANCH", "A branch can be listed only once.")
        branches = {b.id: b for b in self.repository.branches_by_ids(provider_id=self.provider_id, ids=ids)}
        if len(branches) != len(ids) or any(not b.is_active for b in branches.values()):
            raise _error(404, "BRANCH_NOT_FOUND", "Every branch must be an active branch of this provider.")
        existing = {r.branch_id: r for r in self.repository.doctor_branch_rows(provider_id=self.provider_id, doctor_id=row.id)}
        for item in items:
            current = existing.get(item["branch_id"])
            if current is None:
                self.repository.add(DoctorBranch(provider_id=self.provider_id, doctor_id=row.id, branch_id=item["branch_id"], is_active=True))
            else:
                current.is_active = True
                self.repository.touch("doctor_branches", current.id)
        for branch_id, current in existing.items():
            if branch_id not in ids and current.is_active:
                current.is_active = False          # history is kept: the link is switched off, never deleted
                self.repository.touch("doctor_branches", current.id)
        self._audit(actor, "set_branches", row.id)
        self.repository.commit()
        return [r for r in self.repository.doctor_branch_rows(provider_id=self.provider_id, doctor_id=row.id) if r.is_active]

    @_atomic
    def set_services(self, actor: StaffContext, row_id: int, items: list[dict]) -> list[DoctorService]:
        row = self._own(actor, row_id)
        ids = [i["service_id"] for i in items]
        if len(set(ids)) != len(ids):
            raise _error(422, "DUPLICATE_SERVICE", "A service can be listed only once.")
        services = {s.id: s for s in self.repository.services_by_ids(provider_id=self.provider_id, ids=ids)}
        if len(services) != len(ids) or any(not s.is_active for s in services.values()):
            raise _error(404, "SERVICE_NOT_FOUND", "Every service must be an active service of this provider.")
        items = [_refuse_unstored(item, "fee_override", "duration_override_minutes") for item in items]
        existing = {r.service_id: r for r in self.repository.doctor_service_rows(provider_id=self.provider_id, doctor_id=row.id)}
        for item in items:
            current = existing.get(item["service_id"])
            if current is None:
                self.repository.add(DoctorService(provider_id=self.provider_id, doctor_id=row.id, service_id=item["service_id"], is_active=True))
            else:
                current.is_active = True
                self.repository.touch("doctor_services", current.id)
        for service_id, current in existing.items():
            if service_id not in ids and current.is_active:
                current.is_active = False
                self.repository.touch("doctor_services", current.id)
        self._audit(actor, "set_services", row.id)
        self.repository.commit()
        return [r for r in self.repository.doctor_service_rows(provider_id=self.provider_id, doctor_id=row.id) if r.is_active]

    def links_of(self, actor: StaffContext, row_id: int) -> tuple[list[DoctorBranch], list[DoctorService]]:
        row = self._own(actor, row_id)
        branches = [r for r in self.repository.doctor_branch_rows(provider_id=self.provider_id, doctor_id=row.id) if r.is_active]
        services = [r for r in self.repository.doctor_service_rows(provider_id=self.provider_id, doctor_id=row.id) if r.is_active]
        return branches, services