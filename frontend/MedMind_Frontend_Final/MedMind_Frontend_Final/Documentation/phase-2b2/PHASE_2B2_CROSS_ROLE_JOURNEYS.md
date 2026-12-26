# Phase 2B.2 — Cross-Role Journeys

This document shows how the Patient, Front-desk and Doctor portals share one appointment record in the demo.

- **Shared store.** All three portals read and write the same demo state (`localStorage` key `medmind-demo-v5`). Every change goes through `src/services/appointmentLifecycle.js` via `DemoContext`.
- **Demo rules only.** Every rule below is a frontend demo rule. A real backend must enforce it server-side.

**Legend** for the "Basis" column:
- ✅ **Documented**: stated in the Developer Handoff (doc 16 / doc 17 frame) or the SRS.
- 🟡 **Existing demo behaviour**: present before 2B.2 and preserved; no documented contract.
- ❓ **Unresolved**: needs a team decision (see the implementation report §6).

---

## 1. Appointment status transitions — who may do what

```mermaid
stateDiagram-v2
    [*] --> Pending: patient books (patient app)
    [*] --> Confirmed: front desk walk-in
    Pending --> Confirmed: front desk · Confirm (F-10)
    Pending --> Cancelled: patient (own) · front desk (coded reason)
    Pending --> Pending: reschedule · patient or front desk
    Confirmed --> Pending: patient reschedule (P-28)
    Confirmed --> Confirmed: front-desk reschedule (F-12, status kept)
    Confirmed --> CheckedIn: front desk · in-person · desk day
    Confirmed --> Cancelled: patient (own) · front desk
    Confirmed --> Completed: doctor · own ONLINE visit · ends video call
    CheckedIn --> Completed: front desk (in-person)
    CheckedIn --> Cancelled: front desk
    CheckedIn: Checked In
    Completed --> [*]
    Cancelled --> [*]
    NoShow --> [*]
    NoShow: No Show (no actor in this demo)
```

| From → To | Patient | Front desk | Doctor | Extra rules | Basis |
|---|---|---|---|---|---|
| (new) → Pending | ✔ own | — | — | 2B.1 validation (slot offered, free, not past, no patient clash) | ✅ P-20/P-21 |
| (new) → Confirmed (walk-in) | — | ✔ own provider's doctors | — | Desk day, free slot. No profile → `WI-####` | 🟡 F-04→F-09 adaptation; GAP-14 |
| Pending → Confirmed | ✖ | ✔ | ✖ | Own provider; not cancelled or already confirmed | ✅ F-10 "Confirm (pending only)" |
| Pending / Confirmed → Cancelled | ✔ own | ✔ coded reason (+ note ≤ 500) | ✖ | Not a past date (patient) | ✅ P-27, F-11 |
| Reschedule (Pending / Confirmed) | ✔ → back to Pending | ✔ status kept, reason required | ✖ | 2B.1 slot validation; same slot refused | ✅ P-28, F-12 |
| Confirmed → Checked In | ✖ | ✔ | ✖ | In-person doctor visit; desk day only; not lab; not online | 🟡 / ❓ U1 (doc 16 has no "arrived"; GAP-08) |
| Checked In → Completed | ✖ | ✔ | ✖ | — | 🟡 / ❓ U2 (GAP-08) |
| Confirmed / Checked In → Completed (video) | ✖ (ending the call does nothing) | — | ✔ own Online visit | Ending the call in the room | 🟡 narrowed (U3) |
| Checked In → Cancelled | ✖ | ✔ | ✖ | — | 🟡 / ❓ U5 |
| → No Show | ✖ | ✖ | ✖ | Not settable | ❓ U4 |
| Completed / Cancelled / No Show → any | ✖ | ✖ | ✖ | Final | ✅ doc 16 |

Error codes returned by the rules:
- `not-found`, `already`, `final-status`, `invalid-transition`, `role-not-allowed`;
- `not-your-appointment`, `other-provider`, `not-your-patient`;
- `lab-not-checked-in-here`, `online-no-check-in`, `not-desk-day`, `in-person-completed-at-desk`;
- `reason-required`, `text-too-long`, `same-slot`, `slot-unavailable`, `patient-conflict`, `not-reschedulable`.

---

## 2. Main journey: Patient → Front desk → Doctor → Patient

```mermaid
sequenceDiagram
    autonumber
    actor P as Patient
    participant S as Shared demo state
    actor R as Front desk (same provider)
    actor D as Doctor (assigned)
    P->>S: Book d1 · time · notes (wizard Review → Send request)
    S-->>P: Request APT-… Pending ("not confirmed yet")
    R->>S: Requests queue → Pending view (all dates)
    R->>S: Confirm request
    S-->>P: Appointments → Confirmed
    S-->>D: Today / Upcoming → Confirmed visit
    R->>S: (optional) Reschedule with reason → still Confirmed
    S-->>P: New time + "Previous time"
    S-->>D: New time
    Note over R,S: Desk day, patient arrives
    R->>S: Check in
    S-->>D: Worklist leads with "Checked in · waiting"
    D->>S: Open chart (?appt=) → Write a note for this visit
    S-->>D: Note stored with encounter + apptId
    R->>S: Complete (in-person)
    S-->>P: Past tab → Completed, full history
```

**What each role sees at each status:**

| Status | Patient | Front desk | Doctor |
|---|---|---|---|
| Pending | Requests tab, "Not confirmed yet"; dashboard "waiting on the front desk" | Pending queue, desk-pending notice, board "Pending" + "Patient app" | "Requests not confirmed yet" list only; chart closed; not a visit |
| Confirmed | Upcoming tab, Confirmed | Confirmed view; board actions Check in (desk day), Reschedule, Cancel… | Worklist (confirmed · expected), Upcoming; chart opens; note waits for check-in |
| Checked In | Upcoming (status shown) | Checked-in view; board Complete, Cancel… | Worklist first, "Write note" |
| Completed | Past tab | Completed view; no actions | Completed on the worklist; note allowed |
| Cancelled | Cancelled tab with the reason ("cancelled by the front desk" if staff) | Cancelled view; no Confirm | Removed; counted in "N cancelled (not shown)" |

**Verified** by the browser checks #5–#15 (test report §3.2).

---

## 3. Rescheduling and cancellation

```mermaid
flowchart TD
    A[Appointment Pending or Confirmed] --> B{Who changes it?}
    B -->|Patient| C[Reschedule… P-28<br/>2B.1 slot picker]
    C --> C1{Valid free slot?<br/>not same / not past / no clash}
    C1 -->|no| C2[Error, nothing changes]
    C1 -->|yes| C3[New time · status back to Pending<br/>front desk must confirm again]
    B -->|Front desk| D[Reschedule F-12<br/>reason required]
    D --> D1{Valid free slot?}
    D1 -->|no| D2[Field error, nothing changes]
    D1 -->|yes| D3[New time · status kept<br/>rescheduledFrom + history]
    B -->|Patient cancel| E[Confirm dialog P-27 · reason list from 2B.1] --> F[Cancelled · slot released]
    B -->|Front-desk cancel| G[Dialog names patient F-11<br/>coded reason required · note ≤ 500] --> F
    F --> H[Leaves all active lists<br/>patient sees reason · doctor no longer sees it]
```

**Confirmed rules:**
- F-11 requires a coded reason.
- F-12 requires a reason, refuses the same slot, an unavailable new slot, a past new slot and conflicts, and keeps the status.
- P-28 (2B.1) returns a patient reschedule to Pending.

**Unresolved:** none specific to this flow. Notifying the patient (FR-17) is not implemented, and the UI says nothing is sent.

---

## 4. Patient arrival and check-in

```mermaid
flowchart LR
    A[Confirmed in-person doctor visit] --> B{Date = desk day?<br/>today, or next clinic day when closed}
    B -->|no| X[No Check in button<br/>rule: not-desk-day]
    B -->|yes| C[Front desk · Check in]
    C --> D[Status Checked In · history 'Patient arrived']
    D --> E[Doctor worklist: Checked in · waiting<br/>focus panel + Write note]
    A2[Online visit] --> X2[No check-in · rule online-no-check-in<br/>video room instead]
    A3[Lab request] --> X3[No clinic check-in · lab-not-checked-in-here<br/>lab desk flow is Phase 2B.3]
```

**Basis:** 🟡 existing demo behaviour. ❓ U1: the backend enum (doc 16) has no arrived status, and GAP-08 has no contract.

---

## 5. Consultation completion

```mermaid
flowchart TD
    A[Checked In · in-person] -->|Front desk · Complete| C[Completed]
    B[Confirmed / Checked In · Online] -->|Doctor ends the call in the video room| C
    B -->|Patient ends the call| B2[No status change]
    P[Pending online visit] -->|Open room| R[Room closed notice<br/>'not confirmed yet']
    O[Someone else's visit] -->|Open room| R2[Room closed notice<br/>'not your appointment']
    C --> H[Patient Past tab · history<br/>Doctor worklist 'Completed']
```

**Rules:**
- The doctor never completes an in-person visit from their screens (`in-person-completed-at-desk`).
- The patient never completes a visit.
- ❓ U2: who should complete in-person visits is a team decision.

---

## 6. AI Assistant escalation (Phase 2A, preserved)

```mermaid
sequenceDiagram
    actor P as Patient
    participant A as Demo assistant
    participant S as Shared state
    actor R as Front desk (provider of the request)
    P->>A: "Ask the front desk for help" → topic + note
    A->>S: Escalation ESC-… Open (one active per patient/provider)
    S-->>R: Dashboard panel + Escalations queue
    R->>S: Assign to me → Assigned
    R->>S: View → "This patient's upcoming bookings here" → Open booking
    Note over R,S: Any appointment change is made in the request queue<br/>(Reschedule / Cancel) — a separate, validated operation
    R->>S: Resolve with a note for the patient → Resolved
    S-->>P: Assistant page "My requests" → Resolved + note
    Note over S: Resolving changes NO appointment (verified: appointments identical before/after)
```

**Confirmed:**
- Open → Assigned → Resolved; a note is required to resolve.
- The request goes to its provider's queue only.
- No transcript or clinical data reaches the desk.

**Unresolved:** none new. Real messaging is out of scope.

---

## 7. Clinical documentation handoff

```mermaid
flowchart TD
    W[Doctor worklist row / focus panel] -->|Open chart ?appt=APT-…| C{chartContext valid?<br/>own doctor · own provider · same patient · a real visit}
    C -->|no| N[Context ignored + warning<br/>chart still requires a visit with this doctor]
    C -->|yes| V[Visit banner: encounter, time, status]
    V --> Q{Status Checked In or Completed?}
    Q -->|no| Q1[Write note disabled<br/>'once the patient is checked in']
    Q -->|yes| F[Write a note for this visit → form pre-selects this encounter]
    F --> S[saveNote: encounter must be a checked-in/completed visit<br/>of this patient with this doctor → else encounter-mismatch]
    S --> K[Note stored: patientId, doctorId, encounter, apptId, providerId]
    V --> AI{AI draft with the same encounter?}
    AI -->|yes| AD[Link 'AI draft for this visit' · status<br/>'not part of the record until you approve' · patients don't see it]
    AD --> G[2A review gate: 4 section checks + attestation, reject needs a reason]
```

**Rules:**
- Pending requests never open the chart.
- The note form is never pre-filled on load; the doctor clicks to choose the visit.
- Drafts are never auto-generated or released.
- The front desk never sees notes, drafts or the visit note text.

---

## 8. Confirmed rules vs unresolved decisions (summary)

| Topic | Status |
|---|---|
| Confirm only Pending, front desk only | ✅ Confirmed (F-10) |
| Staff cancel with coded reason, staff reschedule with reason and status kept | ✅ Confirmed (F-11, F-12) |
| Patient reschedule returns to Pending | ✅ Confirmed (P-28, 2B.1) |
| Escalation Open → Assigned → Resolved; resolving does not change appointments | ✅ Confirmed (2A design) |
| AI draft review gate | ✅ Confirmed (2A) |
| "Checked In" status and who checks in | ❓ U1 |
| Who completes in-person visits | ❓ U2 |
| Doctor completes own video visit by ending the call | 🟡 / ❓ U3 |
| No Show actor | ❓ U4 |
| Cancelling a checked-in visit | 🟡 / ❓ U5 |
| Front-desk patient creation | ❓ U6 (GAP-14, blocked in V1) |
| Doctor edits own schedule | 🟡 / ❓ U7 (GAP-09) |
