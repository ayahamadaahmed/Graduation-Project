"""The allowed values of the catalog columns, in ONE place.

These equal what the database CHECK constraints accept. CONFIRMED on 2026-11-03 against the real constraints of MedMind_Phase1_Test
(your read-only inspection): service types surgery, procedure, diagnostic, follow_up, teleconsultation, consultation; doctor gender
female, male; doctor status rejected, verified, pending; provider status rejected, pending, verified; provider type pharmacy,
medical_center, hospital, diagnostic_lab, clinic. ``scripts/p3_catalog_admin_db_check.py`` compares these lists with the real
constraints again on SQL Server and fails if a value used here is not allowed there."""

SERVICE_TYPES = ("consultation", "teleconsultation", "follow_up", "diagnostic", "procedure", "surgery")
GENDERS = ("male", "female")
# a new doctor created by the Provider Admin; the platform and the catalog treat 'verified' as publicly visible
DOCTOR_STATUS_ON_CREATE = "verified"

MIN_DURATION_MINUTES = 5
MAX_DURATION_MINUTES = 480
MAX_FEE = 1_000_000