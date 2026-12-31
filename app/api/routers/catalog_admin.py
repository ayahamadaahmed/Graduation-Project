"""Provider Admin: catalog management (specialties, services, doctors and their links; P3-06 and P3-08). Staff credential with the
role provider_admin only (enforced by the route registry); the provider is the one in the credential. A row of another provider is
"not found"."""
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.ids import EntityId, EntityIdPath
from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedProvider, ProtectedStaff
from app.models.doctor import Doctor
from app.models.service import Service
from app.models.specialty import Specialty
from app.repositories.catalog_admin_repository import CatalogAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.schemas import catalog_admin as s
from app.services.catalog_admin_service import DoctorAdminService, ServiceAdminService, SpecialtyAdminService

API = "/api/v1/admin"


def _pair(method: str, path: str):
    return ProtectedProvider(method, API + path), ProtectedStaff(method, API + path)


P_SP_CREATE, S_SP_CREATE = _pair("POST", "/specialties")
P_SP_LIST, S_SP_LIST = _pair("GET", "/specialties")
P_SP_GET, S_SP_GET = _pair("GET", "/specialties/{specialty_id}")
P_SP_PATCH, S_SP_PATCH = _pair("PATCH", "/specialties/{specialty_id}")
P_SP_ON, S_SP_ON = _pair("POST", "/specialties/{specialty_id}/activate")
P_SP_OFF, S_SP_OFF = _pair("POST", "/specialties/{specialty_id}/deactivate")
P_SV_CREATE, S_SV_CREATE = _pair("POST", "/services")
P_SV_LIST, S_SV_LIST = _pair("GET", "/services")
P_SV_GET, S_SV_GET = _pair("GET", "/services/{service_id}")
P_SV_PATCH, S_SV_PATCH = _pair("PATCH", "/services/{service_id}")
P_SV_ON, S_SV_ON = _pair("POST", "/services/{service_id}/activate")
P_SV_OFF, S_SV_OFF = _pair("POST", "/services/{service_id}/deactivate")
P_SV_SPECS, S_SV_SPECS = _pair("PUT", "/services/{service_id}/specialties")
P_DR_CREATE, S_DR_CREATE = _pair("POST", "/doctors")
P_DR_LIST, S_DR_LIST = _pair("GET", "/doctors")
P_DR_GET, S_DR_GET = _pair("GET", "/doctors/{doctor_id}")
P_DR_PATCH, S_DR_PATCH = _pair("PATCH", "/doctors/{doctor_id}")
P_DR_ON, S_DR_ON = _pair("POST", "/doctors/{doctor_id}/activate")
P_DR_OFF, S_DR_OFF = _pair("POST", "/doctors/{doctor_id}/deactivate")
P_DR_BRANCHES, S_DR_BRANCHES = _pair("PUT", "/doctors/{doctor_id}/branches")
P_DR_SERVICES, S_DR_SERVICES = _pair("PUT", "/doctors/{doctor_id}/services")

router = APIRouter(prefix="/admin", tags=["admin catalog"])

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def _make(cls, provider, session):
    """Built from the provider of the VERIFIED credential of this very route (never from a header or a body field)."""
    return cls(repository=CatalogAdminRepository(session), audit=StaffAuditRepository(session), provider_id=provider.id)


def _specialties(provider, session) -> SpecialtyAdminService:
    return _make(SpecialtyAdminService, provider, session)


def _services(provider, session) -> ServiceAdminService:
    return _make(ServiceAdminService, provider, session)


def _doctors(provider, session) -> DoctorAdminService:
    return _make(DoctorAdminService, provider, session)


def _page(items, total, limit, offset, schema):
    return {"items": [schema.model_validate(i, from_attributes=True) for i in items], "total": total, "limit": limit, "offset": offset}


# ------------------------------------------------------------------------------------------------------------ specialties
@router.post("/specialties", response_model=s.SpecialtyRead, status_code=status.HTTP_201_CREATED)
def create_specialty(data: s.SpecialtyCreate, provider: P_SP_CREATE, actor: S_SP_CREATE, session: DatabaseSession):
    return _specialties(provider, session).create(actor, data.model_dump())


@router.get("/specialties", response_model=s.SpecialtyList)
def list_specialties(provider: P_SP_LIST, actor: S_SP_LIST, session: DatabaseSession, is_active: bool | None = None,
                     limit: Limit = 50, offset: Offset = 0):
    conditions = [] if is_active is None else [Specialty.is_active == is_active]
    rows, total = _specialties(provider, session).list_rows(actor, conditions=conditions, order=[Specialty.code, Specialty.id], limit=limit, offset=offset)
    return _page(rows, total, limit, offset, s.SpecialtyRead)


@router.get("/specialties/{specialty_id}", response_model=s.SpecialtyRead)
def get_specialty(specialty_id: EntityIdPath, provider: P_SP_GET, actor: S_SP_GET, session: DatabaseSession):
    return _specialties(provider, session).get(actor, specialty_id)


@router.patch("/specialties/{specialty_id}", response_model=s.SpecialtyRead)
def update_specialty(specialty_id: EntityIdPath, data: s.SpecialtyUpdate, provider: P_SP_PATCH, actor: S_SP_PATCH, session: DatabaseSession):
    return _specialties(provider, session).update(actor, specialty_id, data.changes())


@router.post("/specialties/{specialty_id}/activate", response_model=s.SpecialtyRead)
def activate_specialty(specialty_id: EntityIdPath, provider: P_SP_ON, actor: S_SP_ON, session: DatabaseSession):
    return _specialties(provider, session).set_active(actor, specialty_id, True)


@router.post("/specialties/{specialty_id}/deactivate", response_model=s.SpecialtyRead)
def deactivate_specialty(specialty_id: EntityIdPath, provider: P_SP_OFF, actor: S_SP_OFF, session: DatabaseSession):
    return _specialties(provider, session).set_active(actor, specialty_id, False)


# -------------------------------------------------------------------------------------------------------------- services
@router.post("/services", response_model=s.ServiceRead, status_code=status.HTTP_201_CREATED)
def create_service(data: s.ServiceCreate, provider: P_SV_CREATE, actor: S_SV_CREATE, session: DatabaseSession):
    return _services(provider, session).create(actor, data.model_dump())


@router.get("/services", response_model=s.ServiceList)
def list_services(provider: P_SV_LIST, actor: S_SV_LIST, session: DatabaseSession, is_active: bool | None = None,
                  service_type: str | None = Query(None, max_length=30), limit: Limit = 50, offset: Offset = 0):
    conditions = []
    if is_active is not None:
        conditions.append(Service.is_active == is_active)
    if service_type is not None:
        conditions.append(Service.service_type == service_type)
    rows, total = _services(provider, session).list_rows(actor, conditions=conditions, order=[Service.code, Service.id], limit=limit, offset=offset)
    return _page(rows, total, limit, offset, s.ServiceRead)


@router.get("/services/{service_id}", response_model=s.ServiceRead)
def get_service(service_id: EntityIdPath, provider: P_SV_GET, actor: S_SV_GET, session: DatabaseSession):
    return _services(provider, session).get(actor, service_id)


@router.patch("/services/{service_id}", response_model=s.ServiceRead)
def update_service(service_id: EntityIdPath, data: s.ServiceUpdate, provider: P_SV_PATCH, actor: S_SV_PATCH, session: DatabaseSession):
    return _services(provider, session).update(actor, service_id, data.changes())


@router.post("/services/{service_id}/activate", response_model=s.ServiceRead)
def activate_service(service_id: EntityIdPath, provider: P_SV_ON, actor: S_SV_ON, session: DatabaseSession):
    return _services(provider, session).set_active(actor, service_id, True)


@router.post("/services/{service_id}/deactivate", response_model=s.ServiceRead)
def deactivate_service(service_id: EntityIdPath, provider: P_SV_OFF, actor: S_SV_OFF, session: DatabaseSession):
    return _services(provider, session).set_active(actor, service_id, False)


@router.put("/services/{service_id}/specialties", response_model=s.SpecialtyIdsRead)
def set_service_specialties(service_id: EntityIdPath, data: s.SpecialtyIds, provider: P_SV_SPECS, actor: S_SV_SPECS, session: DatabaseSession):
    return {"specialty_ids": _services(provider, session).set_specialties(actor, service_id, data.specialty_ids)}


# --------------------------------------------------------------------------------------------------------------- doctors
def _detail(service: DoctorAdminService, actor, doctor) -> s.DoctorDetail:
    branches, services = service.links_of(actor, doctor.id)
    base = s.DoctorRead.model_validate(doctor, from_attributes=True).model_dump()
    return s.DoctorDetail(
        **base,
        branches=[s.DoctorBranchItem(branch_id=b.branch_id, is_primary=bool(b.is_primary)) for b in branches],
        services=[s.DoctorServiceRead(service_id=x.service_id, fee_override=x.fee_override, duration_override_minutes=x.duration_override_minutes)
                  for x in services],
    )


@router.post("/doctors", response_model=s.DoctorRead, status_code=status.HTTP_201_CREATED)
def create_doctor(data: s.DoctorCreate, provider: P_DR_CREATE, actor: S_DR_CREATE, session: DatabaseSession):
    return _doctors(provider, session).create(actor, data.model_dump())


@router.get("/doctors", response_model=s.DoctorList)
def list_doctors(provider: P_DR_LIST, actor: S_DR_LIST, session: DatabaseSession, is_active: bool | None = None,
                 specialty_id: EntityId | None = None, limit: Limit = 50, offset: Offset = 0):
    conditions = []
    if is_active is not None:
        conditions.append(Doctor.is_active == is_active)
    if specialty_id is not None:
        conditions.append(Doctor.specialty_id == specialty_id)
    rows, total = _doctors(provider, session).list_rows(actor, conditions=conditions, order=[Doctor.full_name_en, Doctor.id], limit=limit, offset=offset)
    return _page(rows, total, limit, offset, s.DoctorRead)


@router.get("/doctors/{doctor_id}", response_model=s.DoctorDetail)
def get_doctor(doctor_id: EntityIdPath, provider: P_DR_GET, actor: S_DR_GET, session: DatabaseSession):
    service = _doctors(provider, session)
    return _detail(service, actor, service.get(actor, doctor_id))


@router.patch("/doctors/{doctor_id}", response_model=s.DoctorRead)
def update_doctor(doctor_id: EntityIdPath, data: s.DoctorUpdate, provider: P_DR_PATCH, actor: S_DR_PATCH, session: DatabaseSession):
    return _doctors(provider, session).update(actor, doctor_id, data.changes())


@router.post("/doctors/{doctor_id}/activate", response_model=s.DoctorRead)
def activate_doctor(doctor_id: EntityIdPath, provider: P_DR_ON, actor: S_DR_ON, session: DatabaseSession):
    return _doctors(provider, session).set_active(actor, doctor_id, True)


@router.post("/doctors/{doctor_id}/deactivate", response_model=s.DoctorRead)
def deactivate_doctor(doctor_id: EntityIdPath, provider: P_DR_OFF, actor: S_DR_OFF, session: DatabaseSession):
    return _doctors(provider, session).set_active(actor, doctor_id, False)


@router.put("/doctors/{doctor_id}/branches", response_model=s.DoctorDetail)
def set_doctor_branches(doctor_id: EntityIdPath, data: s.DoctorBranchesRequest, provider: P_DR_BRANCHES, actor: S_DR_BRANCHES, session: DatabaseSession):
    service = _doctors(provider, session)
    service.set_branches(actor, doctor_id, [i.model_dump() for i in data.items])
    return _detail(service, actor, service.get(actor, doctor_id))


@router.put("/doctors/{doctor_id}/services", response_model=s.DoctorDetail)
def set_doctor_services(doctor_id: EntityIdPath, data: s.DoctorServicesRequest, provider: P_DR_SERVICES, actor: S_DR_SERVICES, session: DatabaseSession):
    service = _doctors(provider, session)
    service.set_services(actor, doctor_id, [i.model_dump() for i in data.items])
    return _detail(service, actor, service.get(actor, doctor_id))