"""Storage for Provider Admin catalog management (specialties, services, doctors and their links). Every query is scoped by
provider_id: a row of another provider is simply not found. Nothing here commits; the service owns the transaction."""

from sqlalchemy import column, delete, func, select, table, update
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.models.doctor import Doctor, DoctorBranch, DoctorService
from app.models.service import Service
from app.models.service_specialty import ServiceSpecialty
from app.models.specialty import Specialty


class CatalogAdminRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    # ------------------------------------------------------------------ generic
    def get(self, model, *, provider_id: int, row_id: int):
        return self.session.scalar(select(model).where(model.id == row_id, model.provider_id == provider_id))

    def add(self, row):
        self.session.add(row)
        self.session.flush()
        return row

    def list_rows(self, model, *, provider_id: int, conditions: list, order, limit: int, offset: int):
        where = [model.provider_id == provider_id, *conditions]
        total = self.session.scalar(select(func.count()).select_from(model).where(*where)) or 0
        rows = list(self.session.scalars(select(model).where(*where).order_by(*order).limit(limit).offset(offset)))
        return rows, total

    def code_taken(self, model, *, provider_id: int, code: str, exclude_id: int | None = None) -> bool:
        where = [model.provider_id == provider_id, func.upper(model.code) == code.upper()]
        if exclude_id is not None:
            where.append(model.id != exclude_id)
        return bool(self.session.scalar(select(func.count()).select_from(model).where(*where)))

    def license_taken(self, *, provider_id: int, license_number: str, exclude_id: int | None = None) -> bool:
        where = [Doctor.provider_id == provider_id, func.upper(Doctor.license_number) == license_number.upper()]
        if exclude_id is not None:
            where.append(Doctor.id != exclude_id)
        return bool(self.session.scalar(select(func.count()).select_from(Doctor).where(*where)))

    def touch(self, table_name: str, row_id: int) -> None:
        """Refresh updated_at (the ORM classes do not map it). SQL Server only; other engines have no such column in tests."""
        if self.session.bind is None or self.session.bind.dialect.name != "mssql":
            return
        t = table(table_name, column("id"), column("updated_at"), schema="booking_ai")
        # specialties.updated_at is a datetime column; the others are datetimeoffset (your inspection, 2026-11-03)
        stamp = func.getdate() if table_name == "specialties" else func.sysdatetimeoffset()
        self.session.execute(update(t).where(t.c.id == row_id).values(updated_at=stamp))

    # --------------------------------------------------------------- specialties
    def active_doctors_of_specialty(self, *, provider_id: int, specialty_id: int) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Doctor).where(
                Doctor.provider_id == provider_id, Doctor.specialty_id == specialty_id, Doctor.is_active == True)  # noqa: E712
        ) or 0

    def active_specialty(self, *, provider_id: int, specialty_id: int):
        return self.session.scalar(
            select(Specialty).where(Specialty.id == specialty_id, Specialty.provider_id == provider_id, Specialty.is_active == True))  # noqa: E712

    def specialties_by_ids(self, *, provider_id: int, ids: list[int]) -> list[Specialty]:
        return list(self.session.scalars(select(Specialty).where(Specialty.provider_id == provider_id, Specialty.id.in_(ids))))

    # ------------------------------------------------------------------ services
    def service_specialty_ids(self, *, provider_id: int, service_id: int) -> list[int]:
        return list(self.session.scalars(
            select(ServiceSpecialty.specialty_id).where(ServiceSpecialty.provider_id == provider_id, ServiceSpecialty.service_id == service_id)))

    def replace_service_specialties(self, *, provider_id: int, service_id: int, specialty_ids: list[int]) -> None:

        current = set(self.service_specialty_ids(provider_id=provider_id, service_id=service_id))
        wanted = set(specialty_ids)
        if current - wanted:
            self.session.execute(delete(ServiceSpecialty).where(
                ServiceSpecialty.provider_id == provider_id, ServiceSpecialty.service_id == service_id,
                ServiceSpecialty.specialty_id.in_(current - wanted)))
        for specialty_id in wanted - current:
            self.session.add(ServiceSpecialty(provider_id=provider_id, service_id=service_id, specialty_id=specialty_id))
        self.session.flush()

    def services_by_ids(self, *, provider_id: int, ids: list[int]) -> list[Service]:
        return list(self.session.scalars(select(Service).where(Service.provider_id == provider_id, Service.id.in_(ids))))

    # ------------------------------------------------------------------- doctors
    def branches_by_ids(self, *, provider_id: int, ids: list[int]) -> list[Branch]:
        return list(self.session.scalars(select(Branch).where(Branch.provider_id == provider_id, Branch.id.in_(ids))))

    def doctor_branch_rows(self, *, provider_id: int, doctor_id: int) -> list[DoctorBranch]:
        return list(self.session.scalars(select(DoctorBranch).where(DoctorBranch.provider_id == provider_id, DoctorBranch.doctor_id == doctor_id)))

    def doctor_service_rows(self, *, provider_id: int, doctor_id: int) -> list[DoctorService]:
        return list(self.session.scalars(select(DoctorService).where(DoctorService.provider_id == provider_id, DoctorService.doctor_id == doctor_id)))