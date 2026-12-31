"""Folder 07C-3: names shown to the patient in the conversation's language."""
from __future__ import annotations

from typing import Any


def shown_names(state: Any) -> tuple[str | None, str | None]:
    """The chosen doctor's and service's names in the conversation's language, from the catalog entries this session read (both names
    come from the Backend). The stored name when the catalog entry is not loaded or has no name in that language."""
    english = state.language == "en"
    doctor = next((d for d in getattr(state, "recent_doctors", None) or [] if str(d.id) == str(state.doctor_id)), None)
    service = next((s for s in getattr(state, "recent_services", None) or [] if str(s.id) == str(state.service_id)), None)
    doctor_name = ((doctor.full_name_en if english else doctor.full_name_ar) if doctor is not None else None) or state.doctor_name
    service_name = ((service.name_en if english else service.name_ar) if service is not None else None) or state.service_name
    return doctor_name, service_name
