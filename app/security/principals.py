"""Verified request principals (P2-06). A route sees one AuthContext; it never reads a tenant header itself."""
from dataclasses import dataclass
from typing import Any

from app.security.patient_auth import VerifiedPatient
from app.security.permissions import StaffScope
from app.security.service_auth import ServicePrincipal
from app.security.staff_context import StaffContext


@dataclass(frozen=True)
class AuthContext:
    kind: str  # "staff" | "service" | "service_patient" | "unverified"
    provider: Any  # the active Provider row the request is authorized for
    staff: StaffContext | None = None
    service: ServicePrincipal | None = None
    patient: VerifiedPatient | None = None  # set only for kind == "service_patient"
    scope: StaffScope | None = None  # set for staff on routes that declare a permission (P2-18)

    @property
    def verified(self) -> bool:
        return self.kind in ("staff", "service", "service_patient")