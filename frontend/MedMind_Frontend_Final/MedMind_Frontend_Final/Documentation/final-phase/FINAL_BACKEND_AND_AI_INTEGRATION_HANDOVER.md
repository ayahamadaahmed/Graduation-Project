# MedMind final frontend phase · Backend and AI integration handover

**Date:** 25 December 2026 · **Frontend version:** the final frozen snapshot (see `FRONTEND_FREEZE_REPORT.md`)

**Status.**
- Nothing in this phase is connected to a backend, an AI model, a payment provider, a messaging channel or media infrastructure.
- Every operation runs in the browser on shared demo state, and no frontend check is a security boundary.
- **No endpoint was invented.** The only API paths quoted here already existed in `src/services/authService.js` before this phase, and this phase did not change them.

The earlier notes still apply, and this document adds to them:
- [Phase 2A](../phase-2a/PHASE_2A_BACKEND_INTEGRATION_NOTES.md)
- [2B.1](../phase-2b1/PHASE_2B1_BACKEND_INTEGRATION_NOTES.md)
- [2B.2](../phase-2b2/PHASE_2B2_BACKEND_INTEGRATION_NOTES.md)
- [2B Final](../phase-2b-final/PHASE_2B_FINAL_BACKEND_INTEGRATION_NOTES.md)
- [3B](../phase-3b/PHASE_3B_BACKEND_INTEGRATION_NOTES.md)

---

## 1. Where the new rules live

Every module below is plain JavaScript with no React, and is unit-tested in `test-final-phase.js`. Each can be replaced on its own.

| Module | Responsibility | What replaces it |
|---|---|---|
| `src/services/session.js` | Credential check, session restore (re-resolve by e-mail), demo registration, landing page after sign-in | The identity provider and session API. The live adapter (`authService.js`) already names `POST /api/v1/auth/token`, `POST /api/v1/auth/register`, `POST /api/v1/auth/forgot-password` and `GET /api/v1/auth/me`; they are unchanged |
| `src/services/demoStore.js` | Browser persistence, the tab-only session marker, and the second-tab rule (D-4) | Server sessions plus a token store. Remove it with the mock |
| `src/services/preparationPolicy.js` | Payment policy and preparation steps per provider and visit type; fee lookup; provider-settings validation | A provider settings service. **No documented contract** |
| `src/services/preparationService.js` | Creates the preparation record at confirmation; validates patient tasks; links documents to the visit | A server-side step inside appointment confirmation, plus a preparation-task API. **No documented contract** |
| `src/services/paymentSimulation.js` | Ledger of simulated attempts; payment status; behaviour after a reschedule or cancellation | A payment-provider adapter, **only if the team approves payments for V1** (see §6). **No documented contract** |
| `src/services/readiness.js` | Derived readiness, per-role views, the online-join gate | Can stay client-side as a pure view over server data, or move to the server unchanged |
| `src/services/notificationService.js` | Derived in-app notifications, now with preparation, readiness, reminder and payment items | The notification and delivery service (FR-17). Delivery states are not modelled |
| `src/data/mockPreparation.js` | Sample settings for pr1, pr3 and pr4 | Provider configuration data |

## 2. Shared state added (localStorage `medmind-demo-v5`, `seedRev '2bf-2'` unchanged)

| Field | Shape | Integration notes |
|---|---|---|
| `preparation{apptId}` | `{ apptId, patientId, providerId, visitKey: 'In-person'\|'Online'\|'Lab', determinedAt, source, payment: { policy, amount, currency }, items[{ id, type, level, … }], tasks{ itemId: { done, at, by, input } } }` | Fixed when the front desk confirms. A re-confirmation keeps it. The server should persist the record with the appointment and **snapshot** the provider settings in force at confirmation |
| `payments[]` | `{ id, apptId, patientId, providerId, amount, currency, outcome: 'succeeded'\|'failed', attemptNo, at, reference: 'SIM-…', simulated: true }` | Append-only. A real integration must store the provider's transaction reference and status instead, and must never store card data |
| `orgEdits{orgId}.preparation{visitKey}` | `{ payment, steps{ type: { level, text?, label? } } }` | Settings changed by the provider admin. Validated: own organisation only; required advance payment for Online only; lab prices are never payable |
| `credentials{email}` | `{ email, digest, patientId }` | Demo registration only. The digest (FNV-1a) is **not** a password hash. Remove it with the mock |
| `user` | A public account plus `ephemeral` (remember me off) | Re-resolved from accounts on load. The backend replaces this with a token and `GET /api/v1/auth/me` |

## 3. Mock operations → future integration points

All are in `context/DemoContext.jsx` and run through `mutate()`. "Server must check" lists what the backend has to enforce itself, whatever the frontend does.

| Operation | Who (demo) | Server must check |
|---|---|---|
| `loginWithCredentials(email, password, { onlyRole, remember })` | Anyone (`onlyRole` limits the admin portal to platform admins) | Credentials; account status; role and tenant from the account; rate limiting and lockout (not simulated) |
| `registerPatient(formData)` | Guest | Uniqueness of the e-mail; password policy (the demo uses at least 10 characters); verification process (DEC-03 / C-08 still open) |
| `logout()` | Signed-in user | Revoke the token or session |
| `confirmAppointment(id)` → `staffTransition(id, 'Confirmed')` (existing, extended) | The front desk of the booking's provider | Create the preparation record atomically with the confirmation, using the provider settings in force; idempotent on re-confirmation |
| `completePrepTask(apptId, itemId, input)` | The patient of the visit | Own visit; visit open (Confirmed or Checked In); step exists in the record; input validation (phone `^(\+?20\d{10}\|01\d{9})$`, companion yes/no, note ≤ 300 characters, acknowledgement checkbox) |
| `uploadReport(upload)` with a preparation link (existing, extended) | The patient of the visit | File type and size; link to appointment, step, patient and provider; never marked reviewed or verified; visible to the treating doctor only (the desk sees a count) |
| `simulatePrepPayment(apptId, outcome)` | The patient of the visit | Confirmed own visit; policy offers advance payment; amount from the provider fee schedule (never from the client); **idempotency key** so a double submit cannot charge twice; no payment while already paid |
| `savePrepSettings(visitKey, input)` | Provider admin, own organisation | Organisation scope; allowed policies per visit type; instruction text ≤ 400 characters and document label ≤ 80; audit entry |

## 4. Role visibility to enforce on the server

| Data | Patient | Front desk | Doctor | Lab | Provider admin | Platform admin |
|---|---|---|---|---|---|---|
| Preparation steps and own answers | Own visits | Status and counts only | Form answers and shared documents for own visits | Readiness as information only | Settings only | — |
| Shared documents | Own | Count only | Opens them (treating doctor) | — | Metadata only | — |
| Payment | Own attempts and status | Summary: paid in advance, not paid in advance, or pay at facility | **None** | **None** | Configures the policy; no patient payments | **None** |

`e2e_final.py` scenario J checks every cell above through the real UI.

## 5. Readiness and gating rules (keep them when integrating)

1. Readiness is **derived**, never stored: none, required, partial, ready, attention, awaiting-confirmation, closed.
2. Only a **mandatory advance payment** gates anything, and it gates only **joining an online consultation** whose provider requires it.
3. Check-in, urgent care, lab collection and clinical actions are **never** blocked by readiness. The desk and the lab see it as information.
4. A reschedule keeps the record and any payment. A cancellation closes the record, keeps the payment in history and makes **no automatic refund**.

## 6. Decisions the team must make before integration

| # | Decision | Prototype behaviour |
|---|---|---|
| 1 | Advance payment in V1 at all? GP §3.3.3 lists paying session fees. SRS has no FR, and handoff DEC-15 excludes payments (audit C-04) | Per-provider setting; the default is pay at the facility. The simulation is labelled and collects no card data |
| 2 | Refund and no-show rules for advance payments | "No automatic refund — contact the provider" |
| 3 | Patient-context preparation rules (GP §3.3.3) | Not modelled. Needs clinical policy |
| 4 | Notification channels (SMS, WhatsApp, e-mail) and delivery states (FR-17) | In-app only. Labelled as not sent |
| 5 | Registration and account verification (C-08) | Demo self-registration kept (approved decision 4) |

## 7. AI integration points (unchanged by this phase)

This phase added no AI behaviour.
- The GP describes a **Reservation and Reminder Agent** that decides preparation steps. In the prototype, deterministic provider and visit-type rules (`planFor`) play that part.
- If an agent is introduced, it should propose a plan that the provider's configuration constrains. The result must still be a stored `preparation` record, so readiness stays deterministic and auditable.
- The assistant, clinical drafting and teleconsultation integration points are documented in the Phase 2A and 3B notes. They are still simulated.

## 8. What the frontend does not prove

- **Tenant isolation.** All tenants share one browser storage, so isolation is tested only as UI behaviour (FR-03 stays a backend requirement).
- **Security.** Demo credentials, the registration digest and every role check run on the client.
- **Payments, messaging, video and AI.** All are simulated and labelled.
