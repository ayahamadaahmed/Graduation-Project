# Phase 2B.1 — Updated Patient Journey

Legend:
- ✅ completed frontend workflow (works end to end on demo data);
- 🧪 simulated operation (local state only, nothing sent);
- 🔌 pending backend integration;
- ➡️ connection to finish in the receptionist/doctor phase (2B.2).

## 1. Main journey

```mermaid
flowchart TD
  D["✅ Dashboard /patient<br/>next item from shared state<br/>'Waiting on the front desk'"] --> FC["✅ Find care<br/>URL-kept filters · typed cards"]
  D --> BK
  D --> AP
  AI["✅ AI assistant (demo)<br/>Find care · Book · Appointments"] --> FC
  AI --> BK
  AI --> AP
  FC --> PR["✅ Provider profile<br/>Doctors tab · or Tests tab (labs)"]
  PR -- "doctor card / Book a visit" --> BK
  PR -- "test row / Book a test" --> BK
  BK["✅ Booking wizard (≤5 steps)<br/>context pre-filled & skipped"] --> RV["✅ Review<br/>Change per row · What happens next"]
  RV -- "Send booking request 🧪" --> RS["✅ Result: Pending · reference<br/>'No message is sent'"]
  RS --> AP["✅ Appointments<br/>Upcoming · Requests · Past · Cancelled"]
  AP --> DT["✅ Details + history"]
  DT --> RE["✅ Reschedule… 🧪<br/>same doctor/test · back to Pending"]
  DT --> CA["✅ Cancel / Withdraw… 🧪<br/>reason required"]
  AP -- "Confirmed online only" --> TC["✅ Teleconsult preview (unchanged)"]
  RS -. "shared demo state" .-> RC["✅ Reception (same provider)<br/>Confirm request 🧪"]
  RC -. "status → Confirmed" .-> AP
  RC -. "➡️ dedicated request queue, doctor/lab views" .-> NEXT["2B.2"]
  RS -. "🔌 real create-booking API" .-> BE["Backend"]
```

## 2. Booking wizard paths

```mermaid
flowchart LR
  S((Entry)) -->|"no context"| P[Provider]
  S -->|"?provider=clinic/hospital"| DR
  S -->|"?doctor="| V
  S -->|"?provider=lab&test="| T2
  P -->|clinic| DR["Doctor"]
  P -->|"hospital"| DEP["Department chips"] --> DR
  P -->|lab| TS["Test (one)"]
  DR --> V{"Provider offers<br/>>1 visit type?"}
  V -->|yes| VT[Visit type] --> T[Date & time]
  V -->|no| T
  TS --> T2["Date & time + branch"]
  T --> R[Review]
  T2 --> R
  R --> X[Pending request]
```

## 3. Request lifecycle

```mermaid
stateDiagram-v2
  [*] --> Pending: patient sends request 🧪
  Pending --> Confirmed: front desk "Confirm request" 🧪
  Pending --> Cancelled: patient withdraws (reason) / desk cancels
  Confirmed --> Pending: patient reschedules (new time awaits desk) 🧪
  Confirmed --> Cancelled: patient cancels (reason) / desk cancels
  Confirmed --> CheckedIn: desk check-in (existing)
  CheckedIn --> Completed: desk complete (existing)
  Completed --> [*]
  Cancelled --> [*]
```

## 4. Status summary

| Step | Frontend | Simulated | Backend later | 2B.2 |
|---|---|---|---|---|
| Dashboard next item, pending count, front-desk request status | ✅ | — | 🔌 appointments and escalation reads | — |
| Find care search, filters, provider profile | ✅ | sample directory | 🔌 provider / doctor / service catalogue | — |
| Availability, slots, lab hours | ✅ | 🧪 computed locally | 🔌 slots API (SCH-01: "slots come from the API") | — |
| Submit request (Pending, reference) | ✅ | 🧪 localStorage | 🔌 create booking + server-side conflict check | — |
| Requests tab, details, history | ✅ | 🧪 | 🔌 | — |
| Cancel / withdraw with reason | ✅ | 🧪 | 🔌 GAP-01 (V1 backend answers with a handoff) | — |
| Reschedule (back to Pending) | ✅ | 🧪 | 🔌 GAP-02 | — |
| Front desk confirms Pending | ✅ minimal | 🧪 | 🔌 | ➡️ request queue, notifications, desk reschedule of Pending |
| Doctor sees confirmed visits | existing | 🧪 | 🔌 | ➡️ doctor schedule treatment of Pending requests |
| Lab sees test bookings | — | — | 🔌 | ➡️ lab portal booking queue |
| Reminders and notifications | not built (stated in the UI) | — | 🔌 | — |
