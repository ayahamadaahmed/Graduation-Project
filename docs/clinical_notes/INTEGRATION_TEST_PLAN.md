# Integration test plan: the existing security model

Fictional consultations and synthetic patients only. A gate that fails stops the plan; nothing is loosened to pass it: no policy is turned off, no permission is widened, no check is skipped.

## Who reaches the database as what

| Caller | Database login | Session context (read-only) | What decides |
|---|---|---|---|
| Doctor | the Backend's own, role `clinical_consultation_api` | `actor_kind=doctor`, `provider_id`, `doctor_id`, `user_id`, `membership_id`, `tenant_id` | your `fn_p32_row_access`: active membership, role Doctor, `records.read`, active care relationship |
| Clinical Agent | its own, role `clinical_consultation_agent` in `sec_service_actor` | `actor_kind=service`, one `provider_id`, `tenant_id` | your `fn_p32_row_access`; and it has no right on notes, patients or staff |
| Patient | the Backend's own | `actor_kind=service`, one `provider_id`, `tenant_id`, `patient_id` | the policy shows this login **no row**; four procedures return only this patient's own consultation |
| Care relationship | the Backend's own | as the doctor or Provider Admin, `actor_kind=service` | three procedures check the membership and the permission again |

Your functions know doctors and services, not patients. The patient path adds no identity to them and changes none of them.

## Gates

| # | Where | Command | Passes when |
|---|---|---|---|
| 1 | Any computer | `pytest tests\clinical_notes` | 110 passed, 6 skipped |
| 2 | Live, read only | `verify_permissions` | it names a database user that is not an administrator |
| 3 | Generated `MedMind_CN_Test` | the same tests, with `MEDMIND_CN_TEST_SQL_URL` | nothing failed; only the restored-copy tests skipped |
| 4 | Restored `MedMind_1213_CN_Test` | `test_11_restored_copy.py` | all six passed, none skipped |
| 5 | Live | `cn2_0`, `cn2_2`, `cn2_3`, `cn2_2b` | every verdict OK, row counts unchanged |
| 6 | Live, read only | `verify_permissions` again | `everything OK` for both real logins |
| 7 | Live, all flags on | acceptance consultation (DEPLOYMENT step 7) | the approved note is in the right patient's record after a restart |

## What gate 4 proves

| Test | Requirement | Expected |
|---|---|---|
| `test_a` | existing policies, triggers, rules, functions and rights are preserved | after the rollback they are identical; the policy was on throughout |
| `test_a` | no identity leaks between pooled connections | 12 connections through the driver's pool, each comes back without an identity |
| `test_b` | existing records stay closed | no doctor, and no login without an identity, sees any of them |
| `test_b` | the four existing notes | all four are stored and match their digests; given a relationship **in the copy**, their own doctors see them and nobody else does |
| `test_c` | a whole consultation over HTTP | care relationship, consent, transcript, draft, approval, restart, EHR, care plan; every trigger accepts it |
| `test_c` | tenant isolation and care relationships | every other doctor sees nothing of this patient, in the database and through the API |
| `test_d` | least privilege of the Backend | cannot change or delete a note, its history or a transcript, nor write a care relationship |
| `test_d` | least privilege of the Clinical Agent | one provider; no note, patient, staff account, allergy or phone number |
| `test_d` | the patient's way in | direct queries show nothing; the procedures show only the patient's own |
| `test_d` | identity | cannot be changed or set twice; an administrator's login is refused |
| `test_e` | one open consultation per appointment | refused by the existing index |
