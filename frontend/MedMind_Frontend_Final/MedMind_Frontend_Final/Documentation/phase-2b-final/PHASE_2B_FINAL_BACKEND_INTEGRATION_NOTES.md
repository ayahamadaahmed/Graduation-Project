# Phase 2B Final · Backend Integration Notes

**Scope.** This document covers the mock operations added or changed in Phase 2B Final (laboratory, medical records, provider administration, platform administration, permissions). It lists the shared demo state they use, where a real backend has to take over, and what the server must validate.

**Status.** Nothing here is connected to a backend. Every operation runs in the browser on shared demo state, and none of the frontend checks is a security boundary. No endpoint was invented. Contract names are quoted only where the handoff or the Phase 1 audit (`05_REQUIREMENTS_TRACEABILITY.md`) already names them; everything else is marked **no documented contract**.

Earlier notes still apply: [Phase 2A](../phase-2a/PHASE_2A_BACKEND_INTEGRATION_NOTES.md), [Phase 2B.1](../phase-2b1/PHASE_2B1_BACKEND_INTEGRATION_NOTES.md), [Phase 2B.2](../phase-2b2/PHASE_2B2_BACKEND_INTEGRATION_NOTES.md).

---

## 1. Where the rules live

All business rules are in plain JavaScript modules with no React. Each is unit-tested under Node and can be replaced module by module when an API exists.

| Module | Responsibility | Replace with |
|---|---|---|
| `src/services/labWorkflow.js` (new) | Specimen collection, result entry and validation, submit → review → release with the four-eyes rule, lab queues, lab dashboard figures | Lab result and specimen API (no documented contract beyond the statuses in doc 01 §6.5) |
| `src/services/recordAccess.js` (new) | One visibility rule for reports, notes and documents (patient, doctor, lab, provider admin); upload validation; AI-note and doctor-note release | Server-side record authorisation; patient timeline API ("released clinical artefacts only") |
| `src/services/adminPolicy.js` (new) | Staff invitations, account status, role changes, reviewer add-on, branches, services, doctor profile status, admin dashboard figures | `POST /staff/invitations`, `GET /users`, `/provider-settings/{key}`, `/admin/working-hours` (names from the handoff, via audit 05); the rest has no documented contract |
| `src/data/permissionMatrix.js` (new) | The implemented permission matrix (shown read-only to the platform admin) | Server RBAC configuration; the file stays useful as documentation |
| `src/services/bookingService.js` | Lab bookings refuse a test the lab no longer offers (new requests only) | Availability and booking APIs (2B.1 notes) |
| `src/services/appointmentLifecycle.js` | Lab bookings: only the lab's own front desk confirms and checks in; a booking with a collected specimen can't be cancelled | Appointment lifecycle API (2B.2 notes, GAP-08) |
| `src/context/DemoContext.jsx` | Applies the rules to shared state through `mutate()`: it checks against the current state, then checks again inside the state update, so a stale screen or a double click can't apply a change twice. Refusals are written to the audit list as `Blocked` | API client calls; the server repeats every check |

---

## 2. Shared state (localStorage `medmind-demo-v5`)

`seedRev` is now `'2bf-2'`. A stored state with a different `seedRev`, or from another day, is replaced by a fresh seed.

| Field | New or changed in this phase | Notes for integration |
|---|---|---|
| `appointments[]` | Lab bookings: `kind: 'lab'`, `doctorId: null`, `serviceName`, `branch`. New `specimen` object: `{ status, barcode, type, collectedAt, collectedBy, history[] }` | Appointment status, specimen status and report status are **three separate fields**. Don't merge them in the API model |
| `reports[]` | `source` (`provider` · `patient` · `ai_engine`); `status` (`Draft` · `Under Review` · `Reviewed` · `Released`, plus upload statuses); `lab { authorId, submittedById, reviewedById, releasedById, … }`; `results[] { test, value, unit, range, flag }`; `appointmentId`, `encounter`, `specimenBarcode`; `release { status }` on AI notes; `history[]` | Backend statuses per doc 01 §6.5 are `draft · under_review · released · amended`. The demo's "Reviewed" is an approved-but-not-released step (see §4) |
| `notes[]` | `release { status: 'not_released' | 'released', at, by }` | Doc 10 §9: clinical note `release_status not_released · released · withheld`. `withheld` is not simulated |
| `users[]` | `status` (`Active` · `Suspended` · `Invited` · `Revoked`), `suspendReason`, `addOns: ['diagnostic_reviewer']`, `invitedBy/At`, `history[]` | Account state is read on every action (§5) |
| `orgEdits{orgId}` | `status`, `suspendReason`, `branches[]` (with `status`, `address`, `phone`), `servicesOff[]` | Merged over the static provider catalogue by `utils/orgs.mergeOrgs`. Patient discovery, booking and both admin consoles read the same merged record |
| `doctorEdits{doctorId}` | `{ status: 'Active' | 'Inactive', reason, at, by }` | An inactive doctor offers no slots (`utils/slots.offered`) and is hidden from discovery |
| `audit[]` | Each entry now carries `orgId` (the actor's organisation) | Provider consoles show only their own organisation's activity. The real audit chain is `/audit-events` (doc 23 Module 6) |

---

## 3. Mock operations → future integration points

All are in `DemoContext.jsx`. "Server must check" lists what the backend has to enforce on its own, whatever the frontend does.

### 3.1 Laboratory

| Operation | Who (demo) | Server must check | Contract |
|---|---|---|---|
| `labCollect(apptId, {barcode, type})` | Lab staff of the booking's lab | Lab booking, own tenant, patient checked in, barcode format and uniqueness within the lab, specimen type from the lab's list | None documented (L-05 "Collect specimen (type, barcode, collected at)") |
| `labStartProcessing(apptId)` | Lab staff, own lab | Specimen collected | None documented |
| `labSaveDraft({apptId | reportId, results, comment})` | Lab staff, own lab | One active result per booking; values stored exactly as entered; flags only from the lab's code list; never generated | None documented (L-06) |
| `labSubmit(reportId)` | Lab staff, own lab | Draft complete; marks the specimen Resulted | None documented |
| `labReview(reportId, approve/return, reason)` | Lab staff **with** `diagnostic_reviewer`, not the author or submitter | Four-eyes rule (`REPORT_RELEASE_REQUIRES_DISTINCT_REVIEWER`, `SELF_REVIEW_NOT_ALLOWED`); reason on return | None documented (L-07) |
| `labRelease(reportId)` | Same reviewer rule | Reviewed first; release is a separate, explicit action. The patient sees the result only after this | None documented |
| `labUploadReview(reportId, to, note)` | Lab staff of the lab the patient addressed | Never sets "Released" or "verified" on a patient upload | None documented |

### 3.2 Medical records

| Operation | Who (demo) | Server must check | Contract |
|---|---|---|---|
| Reads: `patientReports`, `patientNotes`, `releasedResults`, `staffReports`, `staffNotes`, `canOpenChart` | All screens, the assistant included | Patient: own and released only. Doctor: care relationship (a visit with the patient), never unreleased lab results of other providers' patients. Lab: own lab, never AI notes. Provider admin: metadata only. Front desk and platform admin: no clinical read | Patient timeline; staff record APIs (none documented for the frontend) |
| `uploadReport(input)` | Patient, own record | File type (PDF/JPEG/PNG), size ≤ 1.5 MB, title ≤ 120, date not in the future, linked appointment must be the patient's own | Upload API (none documented); real file storage and scanning (quarantine L-09 not simulated) |
| `reviewReport(id, {reviewNote, status})` | Treating doctor | Care relationship; an upload is never "verified" | None documented |
| `releaseAIDraft(reportId)` | The doctor who held the visit | Approved first; release is separate from approval | `/soap-drafts/*` per discovery 03 §3.8 (the release step itself is not described there) |
| `releaseNote(id)` | The note's author | Released notes are locked (`released-note-locked`) | Clinical notes "write, sign, review, release" (doc 01 §6.4) |
| `saveNote` | Doctor, care relationship | Returns `{ ok, id }`; new notes start `not_released` | — |

### 3.3 Provider administration (own organisation only)

| Operation | Server must check | Contract |
|---|---|---|
| `inviteStaff({name, email, role})` | Actor is the organisation's provider admin; organisation active; e-mail unique and valid; role in the invitable list (clinic: Receptionist, Doctor; lab: Receptionist, Laboratory Staff); **never** Provider Admin or Platform Admin. The demo sends **no e-mail** and creates an `Invited` record | `POST /staff/invitations` (named in audit 05 for FR-21) |
| `setAccountStatus(userId, to, reason)` | Own organisation's staff only; never admins; never own account; Active→Suspended and Invited→Revoked need a reason | `GET /users` (audit 05); status change has no documented contract |
| `setReviewerAddOn(userId, on)` | Provider admin of a **laboratory**; target is active Laboratory Staff of that lab | None documented (doc 03 §3.6 describes the add-on) |
| `addBranch`, `updateBranch`, `setBranchStatus` | Own organisation; name 2–60 characters, unique; phone format; renaming refused (bookings and doctors refer to branch names); can't deactivate the last branch or a branch with upcoming bookings or assigned doctors | GAP-10. Who may create branches is open (DEC-08) |
| `setServiceOffered(name, on)` | Own organisation; turning a test off blocks **new** bookings only; existing bookings stay | `/provider-settings/{key}` (doc 23 Module 6, via audit 05) |
| `setDoctorStatus(doctorId, to, reason)` | Own organisation; reason needed; refused while the doctor has upcoming bookings (nothing is cancelled automatically) | None documented. Creating doctor profiles needs the onboarding contract (open) |

### 3.4 Platform administration

| Operation | Server must check | Contract |
|---|---|---|
| `createOrg`, `editOrg`, `setOrgStatus`, `suspendOrg(id, reason)` | Platform admin only; suspension needs a reason. Suspension blocks staff sign-in and open staff sessions, hides the provider from patients, and does **not** cancel bookings | PA-02 / PA-03 (no endpoint documented for the frontend) |
| `changeUserRole(userId, role, reason)` | Platform admin only; reason required; never to or from Platform Admin (allowlist); never for patient or doctor accounts; Laboratory Staff only at laboratories; never own account | None documented. Platform-admin rights come from an e-mail allowlist |
| `setAccountStatus(userId, to, reason)` | As above; the last active platform admin can't be suspended | None documented |

---

## 4. Reviewed ≠ Released (decision U8, resolved from the handoff)

- **Lab results** reach the patient only in status `Released` (or `Amended`). "Reviewed" means a second person approved the values; release is a separate, explicit reviewer action (L-07). The backend has no `reviewed` status in doc 01 §6.5. The demo's "Reviewed" step maps to *approved, release pending*; the API team should confirm how that is stored.
- **AI notes:** clinician approval signs the note. Showing it to the patient is a separate doctor action (doc 10 §9 `release_status`).
- **Doctor notes** are hidden from the patient until released.
- **Patient uploads** are always visible to their owner and never shown as verified.

---

## 5. Session and authorisation requirements

1. **Every action re-reads the account.** In the demo, `actorOf()` looks up the signed-in e-mail in `users[]` on every operation. A suspended or revoked account, staff of a suspended provider, or a session whose role was changed gets role `blocked`: every operation refuses it and the portal shows a "Session paused" screen. The server must do the same: tokens issued before a suspension or role change must stop working, not only the next sign-in.
2. **Sign-in uses the account's current role** from the users table, not the role stored in the demo account list.
3. **Tenant scope.** Every lab, provider-admin and front-desk operation compares the actor's organisation with the record's organisation. In the demo all tenants share one browser storage, so isolation **cannot be proven** from the frontend (FR-03 stays backend-dependent).
4. **Refusals are audited.** Denied operations (`not-authorised`, `other-provider`, `role-escalation`, `platform-admin-allowlist`, `self-review-not-allowed`, …) are written to the audit list as `Blocked`. The server audit chain must record them too.
5. **No client data is trusted.** The demo's `users[]`, `orgEdits`, `doctorEdits` and `reports[]` live in localStorage and can be edited by anyone with the browser's developer tools. The E2E tests do exactly that to prove the operations refuse injected values; a real server must never rely on frontend checks.

---

## 6. Pending API dependencies and open questions

| Item | Needed for | Status |
|---|---|---|
| Lab specimen and result API (collect, draft, submit, review, release, amend) | WP A screens | No documented contract. Amend-after-release, quarantine (L-09), referrals (L-02/L-03) and lab walk-ins (L-10, GAP-07) are not simulated |
| Where "Reviewed" lives in the backend model | Reviewer approval before release | Open; doc 01 §6.5 has no `reviewed` status |
| Cross-provider result sharing and consent | A doctor reading another provider's lab result | Open. The demo allows it only through a care relationship with the patient |
| Staff invitation, account status and role-change APIs | WP C, WP D | `POST /staff/invitations` and `GET /users` are named; status and role change are not |
| Doctor onboarding contract | Creating doctor profiles (specialty, fees, schedule) | Open. The demo only invites doctor accounts and changes profile status |
| Branch creation by provider admins | `addBranch` | DEC-08 open; kept as a labelled demo rule |
| Who edits working hours | Doctor schedule | DEC-06 / U7 open; doctors edit their own, the provider view is read-only |
| Provider admin confirming bookings | Doc 03 §3.3 lists "Confirm pending booking: Adm, Rec" | Not implemented; provider-admin appointment screens stay read-only (see the permissions matrix) |
| Notifications (result released, account suspended, invitation) | Messages to patients and staff | Not simulated; screens say so |
| Token revocation on suspension or role change | §5.1 | Server design needed |
