# Phase 2B Final · Permissions Matrix

The permission rules the frontend prototype enforces after Phase 2B Final, with their sources, the conservative choices made where the documents are silent or conflict, the operations that are refused, and the questions still open.

**What "enforced" means here.** Each rule is checked **inside the shared-state operation** (`DemoContext` → the rule modules), not only by hiding a button. A refused operation changes nothing, returns a reason the screen shows, and is written to the audit log as `Blocked`. The browser tests prove this by tampering with the page: they inject options the screen never offers (for example "Platform Admin" in a role dialog) and check the operation refuses them. It is still **frontend demo behaviour**. All data lives in the browser's storage and can be edited there; the backend must enforce every rule again.

The same table is shown read-only to the platform admin at **Roles & permissions** (`/admin/roles`), generated from `src/data/permissionMatrix.js`.

---

## 1. Roles and accounts

| Role | Demo account | Scope |
|---|---|---|
| Patient | marwan@demo.med | Own records and bookings |
| Doctor | salma@demo.med | Own schedule, own notes and drafts; patients with a care relationship (a visit) |
| Front desk | rec1@demo.med (clinic), labdesk@demo.med (lab) | Bookings and escalations of their own organisation; no clinical read |
| Lab staff | lab2@demo.med; labreview@demo.med holds the `diagnostic_reviewer` add-on | Their own lab's bookings, specimens, results and addressed uploads; never AI notes |
| Provider admin | padmin@demo.med (clinic), labadmin@demo.med (lab) | Their own organisation; administrative metadata only |
| Platform admin | admin@demo.med | All organisations and accounts; no clinical read; rights from an allowlist |

One membership role per account, plus the optional reviewer add-on for lab staff (doc 03 §3.6).

---

## 2. Matrix

Cell values: **Own** = own records or own organisation · **Care relationship** = patients the doctor has a visit with · **Reviewer add-on** = lab staff holding `diagnostic_reviewer`, never on their own work · **Metadata only** = title, origin, date and status, no content · **Yes** = platform-wide · **—** = refused.

| Operation | Patient | Doctor | Front desk | Lab staff | Provider admin | Platform admin | Enforced by |
|---|---|---|---|---|---|---|---|
| Request a booking (doctor or lab test) | **Own** | — | — | — | — | — | `bookingService.validateRequest · DemoContext.requestBooking` |
| Cancel or reschedule own booking | **Own** | — | — | — | — | — | `bookingService.applyCancel / applyReschedule` |
| Confirm, move or cancel bookings at the desk | — | — | **Own** | — | — | — | `appointmentLifecycle.checkTransition (lab bookings: lab front desk only)` |
| Check patients in / complete visits | — | — | **Own** | — | — | — | `appointmentLifecycle.checkTransition (desk day)` |
| Open a patient chart | — | **Care relationship** | — | — | — | — | `recordAccess.canOpenChart · DocChart` |
| Write, edit and release clinical notes | — | **Own** | — | — | — | — | `DemoContext.saveNote / updateNote / releaseNote` |
| Approve, reject and release AI drafts | — | **Own** | — | — | — | — | `DemoContext.aiGuard · recordAccess.applyAIRelease` |
| Read results, notes and documents | **Own** | **Care relationship** | — | **Own** | **Metadata only** | — | `recordAccess.patientCanSee / staffAccess` |
| Upload a document to own record | **Own** | — | — | — | — | — | `recordAccess.validateUpload (re-checked in state)` |
| Collect specimens, enter and submit results | — | — | — | **Own** | — | — | `labWorkflow.checkCollect / buildResultDraft / applySubmit` |
| Approve and release lab results | — | — | — | **Reviewer add-on** | — | — | `labWorkflow.applyReview / applyRelease (four-eyes)` |
| Inspect patient uploads (never verify) | — | **Care relationship** | — | **Own** | — | — | `recordAccess.applyStaffUploadReview · labWorkflow.applyUploadReview` |
| Handle front-desk requests from the assistant | — | — | **Own** | — | — | — | `escalationService.applyTransition` |
| Invite staff (demo preview, no e-mail sent) | — | — | — | — | **Own** | — | `adminPolicy.validateInvite (own organisation, never an admin role)` |
| Suspend, reactivate or revoke staff accounts | — | — | — | — | **Own** | **Yes** | `adminPolicy.checkStatusChange (never own account; last platform admin kept)` |
| Assign the diagnostic reviewer add-on | — | — | — | — | **Own** | — | `adminPolicy.checkAddOn` |
| Branches, services and doctor profile status | — | — | — | — | **Own** | — | `adminPolicy.validateBranch / checkBranchStatus / checkServiceToggle / checkDoctorStatus` |
| Create, edit, suspend or activate providers | — | — | — | — | — | **Yes** | `DemoContext.createOrg / editOrg / suspendOrg / setOrgStatus` |
| Change an account’s role (never to Platform Admin) | — | — | — | — | — | **Yes** | `adminPolicy.checkRoleChange` |
| Read the audit log | — | — | — | — | **Own** | **Yes** | `AdminAudit · provider dashboard (own organisation)` |

20 operations × 6 roles. Generated from `src/data/permissionMatrix.js`, the same module the platform admin "Roles & permissions" screen renders.

---

## 3. How the rules are enforced

| Layer | Mechanism | Tested by |
|---|---|---|
| Routes | `PortalLayout` shows "This workspace isn't available to your account" for another role's portal | [E2E-F] E2 (12 cross-portal routes), D4 |
| Direct links to records | Each detail page looks the record up through `recordAccess` (`patientCanSee`, `staffAccess`, `canOpenChart`); otherwise it shows "not available" | [E2E-F] A10, B2, B5, E2; [UT] direct links |
| Operations | `mutate()` runs the rule against the current state, then again inside the state update | [UT] all 2B-F tests |
| Session | `actorOf()` re-reads the signed-in account on every action. Suspended or revoked accounts, staff of a suspended provider, and sessions whose role changed get role `blocked` and a "Session paused" screen | [E2E-F] C3, D1, D2, D3 |
| Sign-in | Refused for non-active accounts and suspended providers; the workspace comes from the account's current role | [E2E-F] C3, D1, D2, D3 |
| Audit | Refusals recorded with result `Blocked` and the actor's organisation | [E2E-F] C1, D1 |

---

## 4. Account administration rules

| Action | Provider admin (own organisation) | Platform admin |
|---|---|---|
| Invite staff | Clinic: Receptionist, Doctor. Lab: Receptionist, Laboratory Staff. Preview only, no e-mail; account stays "Invited" | Not offered (the handoff gives platform admins provider-admin invitations, which are not built) |
| Suspend / reactivate | Own staff, with a reason; never admins | Any account except the last active platform admin, with a reason |
| Revoke an invitation | Own invitations, with a reason | Yes, with a reason |
| Change role | No | Staff roles only, with a reason. Never to or from Platform Admin, never patient or doctor accounts, Laboratory Staff only at labs |
| Reviewer add-on | Labs only, own active lab staff | No |
| Own account | Never | Never |

---

## 5. Conservative decisions (documented, not invented)

| Decision | Why | Source |
|---|---|---|
| Provider admins get metadata only for appointments, patients and documents | Doc 03 §3.8 gives `provider_admin` no clinical read. The audit flagged that the earlier build let them open full records (NFR-01) | doc 03 §3.8; audit 05 NFR-01 |
| The front desk and the platform admin have no clinical read | Not listed for clinical access in the handoff | doc 03 §3.3, §3.5 |
| Lab staff never see AI documentation drafts | AI notes belong to the visit's doctor | doc 03 §3.9; recordAccess |
| Approval and release of lab results need the reviewer add-on and a different person | Four-eyes rule | L-07; `REPORT_RELEASE_REQUIRES_DISTINCT_REVIEWER`, `SELF_REVIEW_NOT_ALLOWED` |
| Approved ≠ released for AI notes; doctor notes hidden until released | Note `release_status` is separate from signing | doc 10 §9, doc 01 §6.4 |
| Doctors read a patient's records only with a care relationship (a visit) | Least privilege; no documented sharing rule | Demo rule; cross-provider sharing is open |
| Platform Admin can't be granted in the UI | Rights come from an allowlist | doc 03 §3.5 |
| Role change to or from Doctor refused | A doctor account needs a doctor profile, created through the onboarding contract | Demo rule |
| Patient accounts never become staff accounts (or back) | Separate identity types | Demo rule |
| Nobody changes their own account; the last platform admin can't be suspended | Prevents lock-out and self-escalation | Demo rule |
| Admin changes take effect on the next action | A suspended person must not keep working in an open session | Demo rule; server needs token revocation |
| Deactivating a doctor or branch with upcoming bookings is refused | Nothing is cancelled automatically | Demo rule |
| Lab bookings: lab staff don't confirm; the lab front desk does | Doc 03 §3.3 lists Adm and Rec for confirmation, lab staff "—" | doc 03 §3.3 |
| Provider admins **don't** confirm bookings in this build | Kept read-only from earlier phases; see open question 1 | — |

---

## 6. Denied operations (refusal codes)

All of these are returned by the operation itself and shown on screen. Codes marked ★ are also written to the audit log as `Blocked`.

| Code | Meaning | Example | Tested |
|---|---|---|---|
| `role-not-allowed` ★ | Wrong role for the operation | Lab staff confirming a booking | A2, [UT] |
| `other-provider` ★ | Record or account belongs to another organisation | Lab staff opening another lab's booking; provider admin suspending another provider's staff | A10, [UT] |
| `not-your-appointment` ★ | Patient acting on someone else's booking | Booking request for another patient; cancelling another patient's booking | [UT] (cancel: behaviour; booking request: source check) |
| `not-your-patient`, `not-your-report`, `not-your-note` ★ | No care relationship, or not the author | Colleague releasing another doctor's note | B2, [UT] |
| `self-review-not-allowed` ★ | Reviewer is the author or submitter | Approving own lab result | A9 |
| `reviewer-role-required` ★ | No diagnostic reviewer add-on | Lab staff approving | A7, C2 |
| `not-authorised` ★ | Role may never do this | Provider admin changing roles; schedule change by another doctor | C1, [UT] |
| `role-escalation` ★ | Granting an admin role through an invitation | Lab admin inviting a Provider Admin | C1 |
| `platform-admin-allowlist` ★ | Granting or removing Platform Admin | Admin promoting a receptionist | D1 |
| `patient-account-fixed`, `doctor-profile-required` ★ | Role change on patient or doctor accounts | — | [UT] |
| `cannot-change-own-account` ★ | Acting on own account | Admin suspending themselves | D1, [UT] |
| `last-platform-admin` ★ | Suspending the last active platform admin | — | [UT] |
| `reason-required` | Suspension, revocation, role change, deactivation or return without a reason | Every reason dialog | C3, D1, D2 |
| `branch-in-use`, `doctor-has-appointments`, `last-branch` | Change would strand bookings | Deactivating a busy branch | C5, C6 |
| `test-unavailable` | New booking for a test the lab stopped offering | Stale booking page | [UT] |
| `specimen-collected` | Cancelling a lab visit after collection | — | [UT] |
| `released-note-locked` | Editing a released note | — | [UT] (source check); [E2E-F] B3 (no Edit button after release) |

---

## 7. Unresolved authorisation questions

| # | Question | Current behaviour |
|---|---|---|
| 1 | Doc 03 §3.3 lists the provider admin ("Adm") as able to confirm pending bookings. Should provider-admin appointment screens get desk actions? | Read-only; the front desk confirms |
| 2 | Who may create branches (DEC-08)? | Provider admin, labelled as a demo rule |
| 3 | Who edits doctors' working hours (DEC-06 / U7)? | The doctor; provider admin sees them read-only |
| 4 | Who creates doctor profiles, and through which contract? | Not possible; doctor accounts can be invited, profiles only activated or deactivated |
| 5 | May a doctor read another provider's lab result for a shared patient, and under what consent? | Only with a care relationship; no consent model |
| 6 | Should provider admins see any clinical content (for example for quality review)? | No (doc 03 §3.8) |
| 7 | Should platform admins invite provider admins from the users screen? | Not built |
| 8 | How quickly must a suspension or role change end an open session on the server? | Demo: next action |
| 9 | Front-desk lifecycle actors U1–U5 and front-desk patient creation U6 (carried from 2B.2) | Unchanged |
| 10 | Amendment after release, quarantine and referrals: who may do them? | Not simulated |
