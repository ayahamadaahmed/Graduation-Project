# Phase 2B.2 — Backend Integration Notes

**Purpose.** This document lists what Phase 2B.2 simulates in the frontend and what a real backend will have to provide and enforce.

**What it is not.** These are not API specifications. No official endpoint, payload or contract is invented or changed here. Where the handoff names an error code, it is quoted. Everything else is described as *behaviour* the server must guarantee.

**Related:**
- [PHASE_2B1_BACKEND_INTEGRATION_NOTES.md](../phase-2b1/PHASE_2B1_BACKEND_INTEGRATION_NOTES.md), for booking requests;
- [PHASE_2A_BACKEND_INTEGRATION_NOTES.md](../phase-2a/PHASE_2A_BACKEND_INTEGRATION_NOTES.md), for escalations and AI drafts.

---

## 1. Mock operations added or modified

All operations live in `src/context/DemoContext.jsx`. Each one validates against the current state, then validates again inside the state update, and writes an audit-log entry with `log()`. The rules themselves are pure functions in `src/services/appointmentLifecycle.js`.

| Operation (DemoContext) | Rule function | Replaces / changes | Handoff frame |
|---|---|---|---|
| `confirmAppointment(id)` | `applyTransition(a, 'Confirmed', actor)` | Previously `applyConfirm` with no role or tenant check | F-10 · error `APPOINTMENT_NOT_CONFIRMABLE` |
| `staffTransition(id, to)` | `applyTransition` | New. Check-in, complete, and doctor video completion | GAP-08 (no contract) |
| `staffCancel(id, code, text)` | `applyStaffCancel` | Replaces `setStatus(id,'Cancelled')` from the desk | F-11 (coded reason + text ≤ 500) |
| `staffReschedule(id, date, time, reason)` | `applyStaffReschedule` (uses 2B.1 `validateRequest`) | Replaces the unvalidated `rescheduleAppointment` from the desk | F-12 · `SAME_SLOT`, `NEW_SLOT_UNAVAILABLE`, `PAST_NEW_SLOT`, `RESCHEDULE_CONFLICT` |
| `registerWalkIn(input)` | `buildWalkIn` (uses 2B.1 `buildRequest`) | Replaces `s.book()` from the desk, which filed walk-ins under P-1002 | F-04 → F-08 → F-09 adaptation; F-16 / GAP-14 |
| `cancelAppointment(id, reason, 'Patient')` | 2B.1 `applyCancel` + **new** ownership check | Rejects another patient's appointment | P-27 |
| `requestReschedule(id, date, time)` | 2B.1 `applyReschedule` + **new** ownership check | Same | P-28 |
| `saveNote(note)` | **new** `noteEncounterOk` check | Rejects a note whose encounter is not a checked-in or completed visit of this patient with this doctor (`encounter-mismatch`) | D-chart (no contract listed) |
| Teleconsult `handleEndCall` | `staffTransition(appt.id, 'Completed')`, doctor only | Previously `setStatus(..., 'Completed')` for any role | GAP-08 |

**Read-side helpers** (pure, frontend):

| Helper | Use |
|---|---|
| `deskQueue` | Front-desk request queue: views, date, target, search, past |
| `orgAppointments` | Provider scope |
| `doctorDay` | Doctor worklist for one day |
| `doctorVisitsWith` | Care relationship (visits, not requests) |
| `chartContext` | Validates `?appt=` |
| `noteEncounters` | Encounters a note may attach to |
| `adminView` | Administrative field whitelist |

**Unchanged:**
- `book`, `setStatus` (still used by other demo pages) and `rescheduleAppointment` (no longer called by the desk);
- `addRule`, `updateRule`, `removeRule` and `blockDate` (existing `tryChange` / active-appointment guards).

---

## 2. Shared state structure (demo)

`localStorage['medmind-demo-v5']` is re-seeded when `seedDate !== TODAY`. The appointment record, with the fields added in 2B.2 marked:

```js
{
  id: 'APT-20501',            // reference read to the patient (F-09)
  encounter: '#ENC-1101',     // encounter id used by notes and AI drafts
  kind: 'doctor' | 'lab',
  patientId: 'P-1002' | 'WI-0001',   // 2B.2: WI-#### = walk-in without a MedMind profile
  patientName, patientPhone,          // copied for walk-ins / display
  providerId: 'pr1', branch,          // tenant + branch
  doctorId: 'd1' | null, specialty, serviceName,
  visit: 'In-person' | 'Online',
  date: 'YYYY-MM-DD', time: 'HH:MM',
  status: 'Pending' | 'Confirmed' | 'Checked In' | 'Completed' | 'Cancelled' | 'No Show',
  source: 'patient-app' | 'front-desk',
  symptoms,                           // patient's visit note — clinician only, never shown to the desk
  walkIn: true, unregistered: true,   // 2B.2 (walk-ins)
  rescheduledFrom: { date, time, status },            // 2B.1/2B.2
  cancelReason, cancelNote, cancelledBy: 'front-desk',// 2B.2 staff cancel (cancelNote is internal)
  history: [{ status, at /* ISO UTC */, by, role /* 2B.2 */, note }]
}
```

**Clinical note** (`notes[]`): `{ id, date, patientId, doctorId, providerId, encounter, apptId /* 2B.2 */, reason, observations, assessment, plan, medications, followup }`.

**Actor** (derived in the frontend from the signed-in demo account through `resolveIdentity`): `{ role, orgId, staffId, patientId, name }`. On a server, the actor must come from the authenticated session, never from the client.

---

## 3. Expected future integration points

These describe behaviour, not endpoint names.

| Frontend place | Needs from the backend | Handoff gap |
|---|---|---|
| Front-desk request queue (`/reception/requests`) | A provider-scoped list of appointments and requests, filterable by status, date, doctor or service, and searchable by patient name, ID, phone and reference, with paging | GAP-07 (worklist) |
| Desk dashboard counters | Either server aggregates for the desk day, or the same list API. Counters must match the list | GAP-07 |
| Confirm / cancel / reschedule (desk) | The F-10 / F-11 / F-12 operations with the documented error codes | F-10–F-12 |
| Check-in / complete / no-show | **A contract does not exist** | **GAP-08** (decisions U1, U2, U4) |
| Walk-in | Find a patient (F-02) and register a known patient at the provider (F-07) + book (F-08) | GAP-14 / F-16 for creating new patients |
| Doctor worklist (`/doctor`) | Own appointments for a day, own provider, with statuses | GAP-07 |
| Chart access | A server-side care-relationship check: patient ↔ doctor visit, not a pending request | — |
| Clinical notes | Create and update a note bound to an encounter (and appointment) id; server validates ownership | — |
| AI draft by encounter | Draft lookup by encounter; the review gate stays server-enforced | 2A notes |
| Video room | Room access only for the visit's own patient and doctor, confirmed, online. Completion event from the session end | Teleconsult scope |
| Doctor schedule | Availability rules and blocked dates with conflict rejection | GAP-09 (doctor time-off), D-13/D-14 |
| Patient views | The same appointment record (status, history, reason labels) | 2B.1 notes |
| Notifications | Confirm, reschedule and cancel notifications. **Not implemented**; the UI says nothing is sent | FR-17 |

---

## 4. Server-side validation requirements

The frontend performs every check below for demonstration. **The server must repeat all of them**, because a client can be modified.

1. **Transition validity.** Only the transitions in the cross-role table (§1 of the journeys document). Final statuses are immutable. Reject an unchanged status (`already`).
2. **Confirm.** Pending only. Otherwise `APPOINTMENT_NOT_CONFIRMABLE` (F-10).
3. **Cancel.** A coded reason is required, with text ≤ 500 (F-11). The slot is released atomically.
4. **Reschedule.**
   - Reason required.
   - New slot offered by the doctor's or lab's availability, free (excluding the appointment itself), not in the past, and no clash with the patient's other active appointments.
   - Same slot refused.
   - Status kept for staff and reset to Pending for the patient.
   - Codes: `SAME_SLOT`, `NEW_SLOT_UNAVAILABLE`, `PAST_NEW_SLOT`, `RESCHEDULE_CONFLICT` (F-12).
5. **Check-in.** Confirmed, in-person doctor visit; date rules per the decision on U1. Lab and online visits are excluded.
6. **Completion.** Per the decision on U2/U3. Video completion only for the visit's own doctor.
7. **Walk-in.** Own provider's doctor, free slot, desk-day rules. Never attach to another patient. Patient creation per GAP-14.
8. **Notes.** The encounter must belong to the same patient and doctor and have taken place. Editing must not move a note to another encounter.
9. **Concurrency.**
   - Two desks or tabs confirming or cancelling the same request.
   - Two bookings racing for one slot.
   - These need atomic checks (e.g. a unique slot constraint or row-level locking) and an idempotency key for repeated submissions. The demo only prevents double clicks within one tab.
10. **Schedule changes.** Reject rule or block changes that would leave Pending, Confirmed or Checked In appointments without a slot (the demo's `tryChange` and `blockDate` behaviour). Never silently cancel.

---

## 5. Role and tenant authorisation requirements

The demo enforces these in the browser only. The UI labels it "checked against the demo role, provider and status rules in this browser only". **None of it is production authorisation or tenant isolation.**

| Rule | Demo enforcement | Server requirement |
|---|---|---|
| Front-desk staff act only on their provider's appointments | `a.providerId === actor.orgId` | Tenant derived from the session; every query filtered by tenant (FR-03, NFR-01) |
| Front desk sees administrative fields only | `adminView` whitelist; `symptoms` never rendered | Field-level projection on the server: no visit notes, clinical records, results or drafts in front-desk responses |
| Doctor sees and acts only on own appointments within own provider | `doctorId === staffId` and `providerId === orgId` | Same, plus a care-relationship check before any chart data is returned |
| Pending request ≠ care relationship | `VISIT_STATUSES` excludes Pending | Chart access needs a confirmed or attended visit (or another documented basis) |
| Patient acts only on own appointments | `patientId === actor.patientId` (cancel, reschedule) | Same, from the session |
| Video room access | own visit + Confirmed / Checked In + Online | Room tokens issued only to the visit's patient and doctor |
| Escalations | provider queue only; resolving changes no appointment | Same; appointment changes only through appointment operations |
| Audit | `log()` entries in local state | Server audit trail for every status change (FR-04, FR-32, NFR-03) |

---

## 6. Pending API dependencies (unresolved)

| Dependency | Blocks | Notes |
|---|---|---|
| **GAP-07** worklist and day list | Real desk board, counters, doctor worklist | Currently built from local state |
| **GAP-08** check-in / complete / no-show | Arrival, completion, no-show | Needs team decisions U1, U2, U4 first |
| **GAP-09** doctor time-off / schedule editing | Doctor schedule page | Handoff says hours are admin-managed |
| **GAP-14 / F-16** front-desk patient creation | Walk-ins without a profile | Demo uses a local `WI-####` |
| **FR-17** notifications | Telling the patient about confirm, reschedule or cancel | UI states nothing is sent |
| Note / encounter API | Persisting clinical notes with `apptId` | No contract listed in the handoff |
| Teleconsult session events | Completion on call end | Real media is out of scope |
| Reviewed vs Released (lab reports) | Phase 2B.3 | Carried over |

---

## 7. Replacing the mock later

1. Keep `appointmentLifecycle.js` as the **client-side pre-check and the source of UI copy for error codes**. Map server error codes onto the same `ERR` keys in `DeskDialogs.jsx`.
2. Replace each `DemoContext` operation body with a service call. Keep the `{ ok, error, record }` result shape so the pages need no changes.
3. Replace the read helpers (`deskQueue`, `doctorDay`) with server queries using the same filters, and keep URL parameters as the query state.
4. Remove the `WI-####` local id once F-16 / GAP-14 is resolved.
