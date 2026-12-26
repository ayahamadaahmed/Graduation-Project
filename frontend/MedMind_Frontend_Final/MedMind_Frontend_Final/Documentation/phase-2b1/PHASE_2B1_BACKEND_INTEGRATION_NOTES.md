# Phase 2B.1 — Backend Integration Notes

These notes describe the mock booking operations introduced in Phase 2B.1 and where real services will plug in. **No endpoint is defined or assumed here.** The handoff documents gaps (GAP-01, GAP-02, SCH-01, FR-12 – FR-16) but no confirmed booking API contract. Everything below runs in the browser on `localStorage` (`medmind-demo-v5`).

## 1. Service boundary

`src/services/bookingService.js` is plain JS with no React and no network. It holds every booking rule the screens use. A future adapter can keep the same function shapes and call the API instead. The screens call it in only two ways:

| Caller | Uses |
|---|---|
| Screens (`FindCarePages`, `PatientPages`, `TimePicker`, `ApptCards`) | `slotsFor`, `nextFree`, `groupSlots`, `saturdayWeeks`, `inRange`, `labTestsOf`, `isLabProvider`, `isHospital`, `patientGroups`, `upcomingFor`, `canPatientCancel`, `canPatientReschedule`, `CANCEL_REASONS`, `NOTES_MAX` |
| `DemoContext` actions | `buildRequest`, `applyCancel`, `applyReschedule`, `applyConfirm` |

`TimePicker` only receives `getSlots(date) → { all, free }`. Replacing the slot source does not change the component.

## 2. Mock operations to replace with real APIs

| Demo action (`DemoContext`) | What it does now | Real operation needed | Must be enforced server-side |
|---|---|---|---|
| `requestBooking(input)` | Validates, then appends a Pending record (validated again inside the state updater) | Create booking request | Slot still free (concurrency), within range, not past, patient clash, idempotency (duplicate submit), tenant scope |
| `cancelAppointment(id, reason, by)` | Status → Cancelled, `cancelReason`, history | Cancel / withdraw | Only the owner (or desk staff); allowed statuses; reason required (P-27). V1 may return a front-desk handoff instead (GAP-01). |
| `requestReschedule(id, date, time)` | Moves the record to the new time, status → Pending, `rescheduledFrom` | Reschedule request | Same doctor or test (P-28); SAME_SLOT / NEW_SLOT_UNAVAILABLE / PAST_NEW_SLOT errors (doc 17); GAP-02 |
| `confirmAppointment(id)` | Pending → Confirmed, history `by` = desk user | Front-desk confirm (F-10) | Desk role and tenant only; Pending only |
| `slotsFor(...)` / `nextFree(...)` | Computes doctor slots from `availability` and `blocked`, lab slots from the hours text | Availability / slots query (SCH-01) | Source of truth for offered and held slots, time zone Africa/Cairo |

`validateRequest`, `applyCancel`, `applyReschedule` and `applyConfirm` return error codes to the screens. These are local codes, **not** an API contract:

- `missing`, `missing-test`, `missing-doctor`;
- `lab-has-no-doctor`;
- `past-slot`, `slot-unavailable`;
- `duplicate` (returns `existing`);
- `patient-conflict` (returns `existing`);
- `same-slot`, `reason-required`, `not-cancellable`, `not-reschedulable`, `not-confirmable`.

## 3. Data shape: request record (demo)

```js
{
  id: 'APT-20501',            // local reference; the real id comes from the server
  kind: 'doctor' | 'lab',
  patientId, patientName, patientPhone,   // from the signed-in account (read-only in the UI)
  providerId, branch,
  doctorId,                   // null for lab
  specialty,                  // null for lab
  serviceName,                // lab test name; null for doctor visits
  visit: 'In-person' | 'Online',          // lab is always In-person
  date: 'YYYY-MM-DD', time: 'HH:MM',
  symptoms,                   // optional notes, ≤ 2000 chars
  status: 'Pending',          // doc 16 enum: Confirmed · Pending · Completed · Cancelled · No Show
  source: 'patient-app',
  requestedAt,                // ISO timestamp
  encounter: '#ENC-…',        // demo only
  teleconsultRoom,            // demo only, online visits
  cancelReason?, rescheduledFrom?: { date, time, status },
  history: [{ status, at, by, note }]
}
```

Seed appointments (`data/mockAppointments.js`) have no `kind` field and are treated as doctor visits.

## 4. Shared state changes

- `appointments[]` now also holds patient-app requests (`source: 'patient-app'`). Statuses used: Pending, Confirmed, Checked In, Completed, Cancelled.
- Pending holds a slot: `utils/slots.conflicts()`, `blockDate` and `slotsFor` all count it.
- Providers are merged with demo edits (`mergeOrgs`) inside the booking actions, so demo-created organisations validate the same way the patient sees them.
- The demo reset (cleared storage, or a new day's `seedDate`) restores the seed and removes demo requests.

## 5. Validation that must move to the server

1. Slot availability and holds, with real concurrency control. The browser check cannot stop two devices booking the same slot.
2. The 14-day range and past-time rules in Africa/Cairo.
3. Duplicate-submit idempotency (the UI guard is only a ref plus re-validation).
4. Permission rules: who may cancel, reschedule or confirm, and in which status.
5. Fee display: the UI shows `doctor.fee` / `onlineFee` from sample data. Lab prices are "confirmed by the lab". There is no payment flow.

## 6. Unresolved API dependencies

- A booking create / cancel / reschedule contract (GAP-01 / GAP-02). The handoff R0 says the V1 patient booking ends with a front-desk handoff. R1 adds P-21 → P-23 confirmed.
- A slots API (SCH-01) for doctors and lab branches. Lab slot length and capacity are unknown; the demo uses 30 minutes, one booking per branch slot.
- Front-desk request queue and confirm endpoint (F-10).
- Provider contact for the "What happens next" panel (GAP-05; the demo uses the directory phone and address).
- Notifications and reminders: none are built or claimed.
