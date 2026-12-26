# MedMind final frontend phase · Requirements traceability

**Date:** 25 December 2026 · **Version traced:** final frozen snapshot (manifest `evidence/FROZEN_MANIFEST.sha256`)

## How to read this

This document links each requirement to three things:
- the implementation that serves it;
- the tests that prove it;
- its status in this frontend prototype.

**Status values**

| Status | Meaning |
|---|---|
| **Implemented** | Works end to end in the browser on shared demo state, through the real interface |
| **Simulated** | The interaction exists and is labelled as a simulation (payment, delivery, media). Nothing real happens |
| **Backend** | Needs a server, channel or service that this phase must not connect |
| **Decision** | A product or policy question for the team; the prototype does not decide it |
| **Out of scope** | Excluded by the project documents or by this brief |

**Test references**

| Reference | What it is |
|---|---|
| `unit:` | A check in `test-final-phase.js`, run by `node test-suite.js` (130 checks in all: 112 earlier + 18 final-phase) |
| `e2e:X` | A scenario in `evidence/e2e_final.py`, run headless through the real UI |
| `walk:` | A step of the headed, recorded acceptance walkthrough. See `artifacts/final-acceptance-testing/final-phase/FINAL_ACCEPTANCE_TEST_REPORT.md` |
| `vqa:` | The responsive and accessibility run, `evidence/visual_qa.py` |

---

## 1. Defects

| ID | Defect | Root cause | Fix | Evidence | Status |
|---|---|---|---|---|---|
| D-1 | In-call demo controls closed by themselves after about 1 s | `SimControls` was declared inside the `TeleconsultRoom` render. Each call-timer tick gave React a new component type, so the panel remounted and lost its open state | Hoisted to module scope with explicit props. Two more inner components with the same pattern (`EscCard`, `Stat`) were hoisted too. A Babel AST check now reports any component declared inside another one and rendered as an element | `unit: UI wiring: D-1 component identity` · `e2e:I` (open 3.5 s, reconnect, chat) · `walk: B14` (open 3.4 s at human pace, no shortened timer) · `evidence/code-quality/nested_components.*.txt` (baseline 3 → final 0) | Implemented |
| D-2 | Every fresh browser was signed in as the demo patient | The seed state contained `user: marwan`, and any stored user was trusted | Seed has no user. `restoreSessionUser` re-resolves a stored session by e-mail against the demo and registered accounts. Ids, role and tenant come from the account, never from storage. Legacy auto-signed-in snapshots keep their data but lose the session (AUTH_REV 2) | `unit: guest start`, `session restore` · `e2e:G` (fresh browser, guest redirect, reload, new tab, logout) · supplementary `X2` | Implemented |
| D-3 | Any password of 8+ characters signed in to any demo account | Login checked password length only | `checkCredentials` requires the demo password for demo accounts and the stored digest for registered accounts. Wrong password and unknown account give the same message. The digest is FNV-1a, a demo device and not security; the UI and docs say so | `unit: credentials` · `e2e:G` · supplementary `X1` · `walk: A8` | Implemented (simulation, not production security) |
| D-4 (new) | With "remember me" off, opening a second tab signed the first tab out | The new tab loaded as a guest and saved `user: null` over the shared storage | `saveDemoState` keeps another tab's ephemeral session when a guest tab saves. It reads the stored value at save time, so a real sign-out is never undone | `unit: "remember me" off …` · `e2e:G` (original tab stays signed in across reload) | Implemented |
| A11Y-1 (pre-existing) | Checkboxes and radios had no keyboard focus indicator (WCAG 2.4.7) | Global `input:focus { outline: none }` plus a `box-shadow: none` rule for checkboxes and radios | `:focus-visible` outline for checkboxes and radios, with a variant for dark focus panels | `unit: a11y: checkboxes and radios …` · `vqa:` focus checks (EN and AR) | Implemented |
| AR-1 (pre-existing) | Arabic text in tags, codes and dates rendered in stretched monospaced letterforms | `--font-mono` had no Arabic face | Self-hosted Noto Sans Arabic added after IBM Plex Mono; no letter-spacing on Arabic tags | `unit: Arabic: text in the mono face …` · `evidence/arabic/mono-arabic-*.png` | Implemented |

## 2. SRS · Appointment and reminder management (FR-12 to FR-18, all "Must")

| FR | Requirement (short) | Implementation in the prototype | Evidence | Status |
|---|---|---|---|---|
| FR-12 | Retrieve available slots for provider, service and date range | Unchanged from earlier phases. The wizard shows open slots by day part and never offers unavailable times | Phase 2B.1 suite · original suite `P-20` · `e2e:A–D` bookings | Implemented on sample availability. Real schedules: Backend |
| FR-13 | Validate the slot against the latest schedule before booking | Unchanged. The slot is re-validated on submit; a taken slot is refused with alternatives | Phase 2B.1 and 2B.2 suites · unit checks in `test-suite.js` | Implemented (local). Server validation: Backend |
| FR-14 | Create an appointment only after the checks succeed | The request is created as **Pending** with a reference. It becomes **Confirmed** only when the front desk confirms it, which is the V1 front-desk handoff (P-24) | `e2e:A–D` · `walk: B4, B4b, B5, B7, C2, C2b` | Implemented |
| FR-15 | Prevent conflicting bookings | Unchanged. Confirmation refuses a slot already taken | `test-suite.js` conflict checks · Phase 2B.2 suite | Implemented (single browser). Concurrency: Backend |
| FR-16 | Reschedule or cancel according to provider policy | Unchanged rules, extended in this phase: preparation and payment records stay with the booking. A reschedule returns the visit to Pending, and re-confirmation keeps the completed steps. No second payment, no automatic refund; the patient is told so | `unit: cancel and reschedule keep preparation and payments` · `e2e:H` · `walk: B6` (cancellation and reschedule safeguards) | Implemented. Refund policy: Decision |
| FR-17 | Send or queue confirmations and reminders and record delivery status | In-app notifications for confirmation, preparation, readiness, reminders and payment outcomes. Stable ids, no duplicates, and a link to the details. The notification centre states that nothing is sent by SMS, e-mail or push. Queued versus delivered is **not** modelled, because there is no channel | `unit: notifications …` · `walk: B10` | Implemented in-app. Channels and delivery state: Backend |
| FR-18 | Retrieve current and previous appointments | Unchanged. Appointments has Requests, Upcoming and Past. Tenant scoping was re-verified this phase | `walk: H1` · `e2e:J` | Implemented |

## 3. GP report · Pre-session preparation (§3.3.3) and requirements completion (§3.3.4)

| GP item | What the GP describes | Implementation | Evidence | Status |
|---|---|---|---|---|
| §3.3.3 start | The preparation workflow starts once an appointment is confirmed | `determinePreparation()` runs inside the front-desk confirmation. It is idempotent: a re-confirmation keeps the existing record. Pending requests, walk-ins and seeded legacy visits get none | `unit: preparation is set at confirmation, idempotently` · `e2e:A` ("preparation opens only after the desk confirms") | Implemented |
| §3.3.3 steps "by appointment type, provider requirements and patient context" | The Reservation and Reminder Agent decides the steps | Deterministic rules per **provider** and **visit type** (In-person, Online, Lab). Settings are kept in `PREP_CONFIG` and can be changed by the provider admin. **Patient context** (for example, age- or condition-specific steps) is not modelled. That needs clinical policy and must not be invented | `unit: payment policy …`, `provider settings …` · `e2e:E` | Implemented (provider and visit type). Patient context: Decision. Agent: Backend/AI |
| §3.3.3.2 patient notification | Notify the patient (SMS, WhatsApp, …) | In-app notification and a dashboard card ("Prepare for your visit") | `unit: notifications …` · `walk: P1` | Implemented in-app. Channels: Backend |
| §3.3.3.3 tasks | Instructions (for example fasting), documents, forms, paying session fees | Four step types plus payment: **instructions acknowledgement**, **administrative form** (phone check, companion, ≤ 300-character note), **document upload** linked to the appointment, **confirm information**, and a **simulated advance payment** where the provider's policy offers one. Instruction texts are administrative samples with no clinical values | `unit: preparation tasks …`, `document step …`, `simulated payment …` · `e2e:A, B, C, D, F` · `walk: P1, P2` | Implemented. Payment: Simulated |
| §3.3.3.4 validation and readiness | Check payment and task status, derive readiness, alert if unmet | `readinessOf()` derives the state from the record and never stores it. States: none, required, partial, ready, attention, awaiting-confirmation, closed. Unmet steps appear on the dashboard card and in notifications | `unit: readiness …` · `e2e:B, D` · `walk: P2` | Implemented |
| §3.3.3.5 reminders and follow-up | Reminders before the session | In-app reminder items for visits with open steps | `unit: notifications …` | Implemented in-app. Scheduled sending: Backend |
| §3.3.4.1 requirements completion | Collect the provider's requirements between confirmation and the session; the clinician sees the completed intake | The treating doctor sees the form answers and the documents shared for the visit, with no payment data. The front desk sees counts and a payment summary only | `e2e:B, F, J` · `walk: D5` | Implemented |
| §3.3.4.2 triage | Urgency classification | Not implemented | Audit conflict C-10 | Out of scope |

## 4. This brief, §5 to §11

### §5 · Booking

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| Keep the 3–5 step wizard | Unchanged steps. A policy preview was added to the review step | Phase 2B.1 suite · `walk: B2–B4` | Implemented |
| Copy after submitting: submitted, not confirmed, reference, what is reviewed, who confirms, where to track, next steps | The "Booking request saved" screen has all of these: the "Not confirmed yet — status: Pending" notice, the request reference, what the desk checks, who confirms, Appointments → Requests, what happens after confirmation, the desk phone, and the payment policy for this visit | `e2e:A` · `walk: B4` | Implemented |

### §6 · Prepare for your visit

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| Entry points: confirmed details, upcoming appointments, dashboard card, notifications, teleconsult | Every one links to `/patient/prepare/:id` | `walk: P1` (dashboard → Appointments → prepare) · `walk: P2` and `e2e:B` (room → prepare) · `unit: notifications …` (details links) | Implemented |
| Step types | Instructions acknowledgement, administrative form, document upload, confirm information, simulated advance payment | `e2e:A–D, F` | Implemented |
| No requirements → ready | "Ready · nothing to prepare" | `e2e:E` | Implemented |
| Minimal provider-admin configuration | `/provider/preparation`: payment policy and each step set to off, recommended or mandatory, per visit type, for the admin's own organisation only. Lab prices can never be made payable. Required advance payment is offered for Online visits only | `unit: provider settings …` · `e2e:E` · `walk: F4` | Implemented |
| No invented clinical instructions | Sample texts are administrative. The lab text tells the patient to follow their doctor's or the lab's instructions | `src/data/mockPreparation.js` header | Implemented |

### §7 · Payment

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| Policies: pay at facility, optional advance, required advance (online consultation), price pending, no payment | `PAYMENT_POLICY`, resolved per provider and visit type. Providers without settings keep the earlier behaviour: pay at the facility, and lab prices confirmed by the lab | `unit: payment policy …` · `e2e:A, B, C, E` | Implemented |
| Labelled simulation: success, failure, retry | Simulation sheet with "Simulate success" and "Simulate a declined payment". No card or bank fields. Every attempt is recorded with a `SIM-…` reference and `simulated: true` | `unit: simulated payment …` · `e2e:B, D` · `walk: P2` · `vqa:` dialog focus | Simulated |
| Duplicate-safe | A paid visit refuses further attempts. A double click records one success | `unit:` · `e2e:D` | Implemented |
| No fabricated fees | Amounts come only from the directory fee. Unknown prices (lab) are never payable | `unit: payment policy …` | Implemented |
| Cancel and reschedule: no duplicate payment, no automatic refund | Payment is kept with the booking. A cancelled paid visit shows "no automatic refund — contact the provider" | `unit:` · `e2e:H` | Implemented. Refund process: Decision |
| Who sees what | Reception: a summary (paid / not paid in advance / pay at facility). Doctor and lab: no finance data. Provider admin: configures the policy. Platform admin: no patient payment access | `e2e:J` · `walk: C2b, D5` | Implemented |
| GP versus SRS | No universal policy is imposed: payment is a per-provider setting, and the default is unchanged. DEC-15 (payments excluded from V1) and GP §3.3.3 still conflict | Audit C-04 | Decision |

### §8 · Readiness

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| Derived, never stored | `readinessOf()` and per-role views (`patientPrepView`, `receptionPrepSummary`, `doctorPrepView`, `labPrepSummary`) | `unit: readiness …` | Implemented |
| Mandatory advance payment gates only joining a configured online consultation | `joinCheck()` is used by the teleconsult room only | `e2e:B` · `walk: P2` | Implemented |
| Never blocks in-person check-in, urgent care, lab or clinical actions | The desk and the lab see readiness as information and can check in anyway | `e2e:A, C` · `walk: C4, E1` | Implemented |

### §10 and §11 · Authentication and session

| Item | Evidence | Status |
|---|---|---|
| Fresh browser is a guest; guest redirect with notice; return to the requested page | `e2e:G` | Implemented |
| Wrong password and unknown account refused alike; empty form | `e2e:G` · `walk: A8` | Implemented |
| Reload, new tab, remember me on and off, logout everywhere | `e2e:G` · `unit:` | Implemented |
| Registration: minimum 10 characters, duplicate e-mails refused, digest stored, can sign in again | `unit: registration …` · `e2e:G` | Implemented (demo only, stored in this browser) |
| Role and tenant boundaries | `e2e:G, J, K` | Implemented |
| No arbitrary waits used to hide session problems | The session is written synchronously at sign-in (`saveSessionNow`) | `unit: sign-in landing and immediate session write` | Implemented |

### §13 · Localisation

332 untranslated interface strings were found in the baseline. 113 remain, and each one is a documented exception. Examples: brand, sample clinical text, units, file names, codes and audit-log entries. See `evidence/arabic/arabic-sweep-final.txt` and the visual QA report.

---

## 5. Open decisions (not decided by the prototype)

| # | Decision | Why it is open |
|---|---|---|
| 1 | Does V1 include any advance payment? | GP §3.3.3 lists paying session fees. SRS has no FR, and handoff DEC-15 excludes payments (audit C-04). The prototype supports both with a per-provider setting; the default is pay at the facility |
| 2 | Refund and no-show policy for advance payments | No source defines it. The prototype shows "no automatic refund — contact the provider" |
| 3 | Patient-context preparation rules (§3.3.3) | Clinical policy is needed; the prototype must not invent it |
| 4 | Notification channels and delivery states (FR-17) | They need a channel provider and a backend |
| 5 | Production authentication | The demo credential check is not security. The backend must own identity, sessions and tenancy |
