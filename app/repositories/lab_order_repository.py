
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session


class LabOrderRepository:

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_for_appointment(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        service_ids: list[int],
    ) -> int:

        if not service_ids:
            raise ValueError(
                "At least one lab test is required."
            )

        if len(service_ids) != len(set(service_ids)):
            raise ValueError(
                "Duplicate lab tests are not allowed."
            )

        # Validate the appointment and provider.
        appointment = self.session.execute(
            text("""
                SELECT a.patient_id, a.branch_id
                FROM booking_ai.appointments AS a
                INNER JOIN booking_ai.providers AS p
                    ON p.id = a.provider_id
                WHERE a.appointment_id = :appointment_id
                  AND a.provider_id = :provider_id
                  AND a.appointment_kind = 'lab_test'
                  AND a.lab_slot_id IS NOT NULL
                  AND a.doctor_id IS NULL
                  AND a.slot_id IS NULL
                  AND a.status = 'confirmed'
                  AND p.org_type = 'diagnostic_lab'
                  AND p.is_active = 1
            """),
            {
                "appointment_id": appointment_id,
                "provider_id": provider_id,
            },
        ).mappings().first()

        if appointment is None:
            raise ValueError(
                "Valid lab appointment not found."
            )

        # Verify every requested test belongs
        # to this provider and is active.
        service_query = text("""
            SELECT id
            FROM booking_ai.services
            WHERE provider_id = :provider_id
              AND service_type = 'diagnostic'
              AND is_active = 1
              AND id IN :service_ids
        """).bindparams(
            bindparam("service_ids", expanding=True)
        )

        valid_ids = self.session.execute(
            service_query,
            {
                "provider_id": provider_id,
                "service_ids": [
                    service_id
                    for service_id in service_ids
                ],
            },
        ).scalars().all()

        if {
            str(value).lower() for value in valid_ids
        } != {
            str(value).lower() for value in service_ids
        }:
            raise ValueError(
                "One or more lab services are invalid."
            )

        self.session.execute(
            text("""
                INSERT INTO booking_ai.lab_orders (
                    provider_id,
                    appointment_id,
                    patient_id,
                    branch_id
                )
                VALUES (
                    :provider_id,
                    :appointment_id,
                    :patient_id,
                    :branch_id
                )
            """),
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "patient_id": appointment["patient_id"],
                "branch_id": appointment["branch_id"],
            },
        )

        order_id = int(self.session.execute(
            text("SELECT id FROM booking_ai.lab_orders WHERE appointment_id = :appointment_id AND provider_id = :provider_id"),
            {"appointment_id": appointment_id, "provider_id": provider_id},
        ).scalar_one())

        for service_id in service_ids:
            self.session.execute(
                text("""
                    INSERT INTO booking_ai.lab_order_items (
                        provider_id,
                        lab_order_id,
                        service_id
                    )
                    VALUES (
                        :provider_id,
                        :lab_order_id,
                        :service_id
                    )
                """),
                {
                    "provider_id": provider_id,
                    "lab_order_id": order_id,
                    "service_id": service_id,
                },
            )

        # No commit here.
        # The booking service owns the transaction.
        return order_id

    def service_ids_of(self, *, provider_id: int, appointment_id: int) -> list[int]:
        """The tests of this laboratory appointment's order, in the order they were added. Read only."""
        return [int(value) for value in self.session.execute(
            text("""
                SELECT item.service_id
                FROM booking_ai.lab_order_items AS item
                INNER JOIN booking_ai.lab_orders AS lab_order
                    ON lab_order.id = item.lab_order_id
                    AND lab_order.provider_id = item.provider_id
                WHERE lab_order.appointment_id = :appointment_id
                  AND lab_order.provider_id = :provider_id
                ORDER BY item.id
            """),
            {"appointment_id": appointment_id, "provider_id": provider_id},
        ).scalars().all()]

    def confirmation_details(
        self,
        *,
        provider_id: int,
        lab_slot_id: int,
        service_ids: list[int],
        language: str,
    ) -> dict:
        """
        L-1: the names a booked lab time is confirmed with (read only): the lab, the slot's branch and each test in the
        booking's language, with the catalog's preparation text when the test requires preparation. All of ONE provider.
        """

        arabic = language != "en"

        place = self.session.execute(
            text("""
                SELECT
                    provider.name AS provider_name,
                    provider.name_ar AS provider_name_ar,
                    branch.name_ar AS branch_name_ar,
                    branch.name_en AS branch_name_en
                FROM booking_ai.lab_availability_slots AS slot
                INNER JOIN booking_ai.providers AS provider
                    ON provider.id = slot.provider_id
                INNER JOIN booking_ai.branches AS branch
                    ON branch.id = slot.branch_id
                    AND branch.provider_id = slot.provider_id
                WHERE slot.id = :lab_slot_id
                  AND slot.provider_id = :provider_id
            """),
            {
                "lab_slot_id": lab_slot_id,
                "provider_id": provider_id,
            },
        ).mappings().one_or_none()

        tests = self.session.execute(
            text("""
                SELECT
                    id,
                    name_ar,
                    name_en,
                    requires_preparation,
                    preparation_instructions_ar,
                    preparation_instructions_en
                FROM booking_ai.services
                WHERE provider_id = :provider_id
                  AND id IN :service_ids
            """).bindparams(
                bindparam("service_ids", expanding=True)
            ),
            {
                "provider_id": provider_id,
                "service_ids": list(service_ids),
            },
        ).mappings().all()

        by_id = {
            int(row["id"]): row
            for row in tests
        }

        def pick(row, ar_key, en_key):
            first, second = (row[ar_key], row[en_key]) if arabic else (row[en_key], row[ar_key])
            return first or second

        listed = []
        for service_id in service_ids:
            row = by_id.get(int(service_id))
            if row is None:
                continue
            required = bool(row["requires_preparation"])
            text_value = pick(row, "preparation_instructions_ar", "preparation_instructions_en") if required else None
            listed.append({
                "name": pick(row, "name_ar", "name_en"),
                "requires_preparation": required,
                "preparation_instructions": (text_value or "").strip() or None,
            })

        return {
            "lab_name": (
                None if place is None
                else (place["provider_name_ar"] or place["provider_name"]) if arabic
                else (place["provider_name"] or place["provider_name_ar"])
            ),
            "branch_name": (
                None if place is None
                else pick(place, "branch_name_ar", "branch_name_en")
            ),
            "tests": listed,
        }
