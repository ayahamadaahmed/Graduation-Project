from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ehr_encounter import (
    EHREncounter,
)


class EHREncounterRepository:

    def __init__(
        self,
        session: Session,
    ) -> None:
        self.session = session

    def get_for_patient_provider(
        self,
        *,
        encounter_id: int,
        patient_id: int,
        provider_id: int,
    ) -> int | None:
        """The encounter id when the encounter belongs to this patient at this provider, else None.

        Folder 20.1: selects only ``id`` (filtering on id, patient_id and provider_id), so the
        API role needs SELECT on those three columns only, not on the whole row.
        """

        statement = (
            select(EHREncounter.id)
            .where(
                EHREncounter.id
                == encounter_id,

                EHREncounter.patient_id
                == patient_id,

                EHREncounter.provider_id
                == provider_id,
            )
        )

        return self.session.scalar(
            statement
        )