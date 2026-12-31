"""The booking tables the consultation modules READ (never write), as MedMind_1213_Integration has them: schema ``booking_ai``, integer keys, and the
appointment key column named ``appointment_id``. Only the columns used here. A booking is never changed by the clinical-notes modules."""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Date, Integer, MetaData, String, Table, Time

_meta = MetaData()

appointments = Table(
    "appointments", _meta,
    Column("appointment_id", Integer, key="id", primary_key=True),
    Column("provider_id", Integer), Column("doctor_id", Integer), Column("patient_id", Integer), Column("branch_id", Integer),
    Column("slot_id", Integer), Column("status", String(20)), Column("phone", String(30)), Column("consultation_mode", String(20)),
    Column("scheduled_date", Date), Column("start_time", Time), Column("end_time", Time),
    schema="booking_ai",
)
slots = Table(
    "doctor_availability_slots", _meta,
    Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("consultation_mode", String(20)),
    schema="booking_ai",
)
providers = Table("providers", _meta, Column("id", Integer, primary_key=True), Column("is_active", Boolean), schema="booking_ai")
branches = Table(
    "branches", _meta,
    Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("timezone", String(64)),
    schema="booking_ai",
)
