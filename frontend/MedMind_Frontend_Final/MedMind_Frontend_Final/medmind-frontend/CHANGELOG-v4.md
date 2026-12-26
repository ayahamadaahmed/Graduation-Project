# MedMind frontend v4.0 — changelog

Fixes applied on top of v3.5 (the UI the user approved). No visual design changes: same spacing,
colours, typography and layout. `npm install`, `npm run build` and `npm test` all pass.

## 1. Frozen time — everything now derives from the real current date

| File | What changed | Why |
|---|---|---|
| `src/utils/dates.js` (new) | Local date helpers: `todayISO()`, `shiftISO()`, `isWorkday()`, `workdaysAfter/Before()`, `rangeISO()` | One place computes dates from `new Date()` |
| `src/data/seedDates.js` (new) | Seed anchor = today (or the next clinic day), plus relative visit/report dates | Seed stays true on any day it is opened |
| `src/utils/slots.js` | `TODAY` = `todayISO()` instead of `'2026-10-09'`; `dow`/`addDays` delegate to `dates.js` | "Today's appointments", `conflicts()` and booking all keyed off a frozen date |
| `src/data/mockAppointments.js` | Dates from `seedDates`; the 10:15 online visit moved to 10:30 | 10:15 was never a slot the availability rules offered |
| `src/data/mockProviders.js` | Booking `dates` = next 14 days from today | Booking used to offer October days that had already passed |
| `src/data/mockReports.js` | Report dates and approval timestamps relative to the anchor | Reports now stay recent and match the visits |
| `src/data/mockPatients.js` | Recent history entries relative; `ME` export removed | Same coherence; removes the hardcoded identity |
| `src/pages/doctor/SchedulePage.jsx` | Default view day = `TODAY` (was `'2026-10-12'`) | Schedule opened on a fixed October week |
| `src/pages/receptionist/ReceptionPages.jsx` | Reschedule date and walk-in date = `TODAY` | Same |
| `src/pages/laboratory/LabPages.jsx` | New report date = `todayISO()` | Same |
| `src/context/DemoContext.jsx` | Registration history + clinical note dates = today; storage key `medmind-demo-v5`; stored `seedDate` re-seeds demo data on a new day | Prevents a stale v4 snapshot (frozen on 2026-10-09) from being reused |
| `src/components/patient/PatientProfile.jsx` | History timeline built from the patient's own reports, visits and history (5 newest) instead of four hardcoded dated rows | The timeline said 08 Oct / 26 Sep next to reports dated 07 Dec |
| `src/components/common/AppFooter.jsx` | Copyright year from the clock | Stale "2026" |

## 2. Hardcoded identity — a real `useCurrentUser()`

| File | What changed | Why |
|---|---|---|
| `src/utils/identity.js` (new) | `resolveIdentity(user)` → `{ patientId, staffId, doctorId, orgId, isPatient, isDoctor }` | Pure, testable resolution from the session user |
| `src/hooks/useCurrentUser.js` (new) | Hook wrapper over `resolveIdentity` | Pages stop importing a constant |
| `src/data/identity.js` (new) | The only hardcoded ids left (`P-1002`, `d1`, `pr1`), used as demo fallback | Kept in one place, clearly labelled |
| `src/data/mockAdmin.js` | Every demo account carries `patientId` / `staffId` / `orgId` | The session now knows who it is |
| `src/context/DemoContext.jsx` | `registerPatient` sets `patientId` on the new session user; `book()` falls back to `DEMO_PATIENT_ID` | A new patient opens their own record |
| `src/pages/patient/PatientPages.jsx`, `RecordPages.jsx`, `components/patient/UploadReportModal.jsx`, `components/chat/AIChatInterface.jsx` | `ME` → `useCurrentUser().patientId` | Patient portal follows the session |
| `src/pages/doctor/DoctorPages.jsx` | `DOC = 'd1'` removed; dashboard/patients/chart use `staffId`; header derived from the doctor record | A doctor sees their own schedule, not another doctor's |
| `src/pages/doctor/SchedulePage.jsx`, `StaffReport.jsx`, `DoctorAIReports.jsx`, `pages/analytics/AnalyticsPages.jsx` | `DOC`/`'d1'` → `staffId`; AI report list filtered to the signed-in doctor | Same |
| `src/pages/teleconsult/TeleconsultPages.jsx` | `ME` / `'d1'` → `patientId` / `staffId` | Same |
| `src/pages/provider/ProviderPages.jsx`, `pages/analytics/AnalyticsPages.jsx`, `pages/receptionist/ReceptionPages.jsx`, `pages/laboratory/LabPages.jsx` | `ORG = 'pr1'`, `'pr4'`, `'d1'` → `orgId` / staff ids from the session | Tenant scope comes from the session |
| `src/components/patient/PatientProfile.jsx` | No fallback to `patients[1]`; missing record shows a notice; insurance line read from the record | Never render another patient's chart |

## 3. Broken service imports

| File | What changed | Why |
|---|---|---|
| `src/services/appointmentService.js` | Real adapter: `listAppointments`, `getAppointment`, `createAppointment`, `updateAppointmentStatus`, `rescheduleAppointment` (mock reads seed, live hits the proposed endpoints) | Imported `{ mockOnly }`, which `apiClient` never exported |
| `src/services/patientService.js` | Real adapter: `getMyProfile`, `getPatient`, `listPatientReports`, `listPatientAppointments` | Same broken import |
| `src/services/authService.js` | `login` writes the token via `setToken`; `sessionUser()` normalises `patient_id`/`staff_id`/`org_id`; `logout()` clears it | Token used to be created and never stored where it is read |

## 4. `apiClient`

| File | What changed | Why |
|---|---|---|
| `src/services/apiClient.js` | `getToken`/`setToken` (single storage key, safe without `localStorage`); `setUnauthorizedHandler`; on 401/403 clears the token and hands off to logout + redirect; errors surface the API's `{ detail }` (string or FastAPI validation array); `AbortController` timeout (`REQUEST_TIMEOUT_MS`, default 15 s); `apiPatch` / `apiDelete`; `camelize` / `snakeize` mapping applied to every response and request body | Token was read from a key nothing wrote; errors were a bare status; no PATCH/DELETE; no timeout; per-page mapping |
| `src/context/DemoContext.jsx` | Registers the 401/403 handler (logout + `/login?reason=session-expired`); keeps `localStorage` token in step with state | Wiring for the above |
| `src/services/providerService.js`, `reportService.js`, `aiDocumentationService.js`, `teleconsultService.js` | Import paths given explicit `.js`; comments updated | Modules load identically under Node (tests) and Vite |

## 5. Fake claims removed

| File | What changed |
|---|---|
| `src/pages/teleconsult/TeleconsultPages.jsx` | "HIPAA security rules" → PDPL 151/2020; "Encrypted WebRTC", "Encrypted peer-to-peer", "WebRTC Encrypted", chat "Encrypted" → demo wording; "1080p / 30fps camera", "1080p Secure Audio/Video" → camera placeholder / no live media; "Ping: 34ms", "Bandwidth: Optimal" → "not measured"; "Encrypted Audio Extraction" → "Audio Extraction (planned)"; "96% Confidence" → illustrative |
| `src/pages/patient/PatientPages.jsx` | "HIPAA-compliant communication" → illustrative messaging screen |
| `src/components/patient/PatientProfile.jsx` | "Encrypted Longitudinal EHR" → "Role-Scoped Longitudinal EHR" |
| `src/components/common/AppFooter.jsx` | "Encrypted Health Records" → "Role-Scoped Health Records"; "HIPAA Data Security" → PDPL 151/2020 |
| `src/pages/admin/AdminPages.jsx` | "encrypted to authorized clinical care teams" → "readable only by the authorized clinical care team" |
| `src/pages/analytics/AnalyticsPages.jsx` | "99.98% uptime", "96.4% AI accuracy", "1.42 s STT latency", "98.2% intent match", "94.8% approval", "-24.3% no-show", "4.8/5 satisfaction", "14 min duration", "68% charting reduction", "11 min waiting time", "75%/25% branch split" replaced with counts derived from the demo data, or stated as not measured |
| `src/pages/doctor/DoctorAIReports.jsx` | Confidence figures labelled illustrative |
| `README.md` | Prototype notice; encrypted/1080p/34ms/68%/96%/accuracy claims removed |
| `src/pages/analytics/AnalyticsPages.jsx` | "Live Telemetry Synchronized" badge → "Demo data · not measured telemetry" |
| `src/pages/teleconsult/TeleconsultPages.jsx` | "AI Clinical Documentation Engine Active" → "(planned)", with an explicit line that the demo captures no audio and runs no model |
| `src/pages/patient/PatientPages.jsx` | "Care Team Messaging Channel Active / currently synchronized with Dr. Salma Hassan" → "not connected"; the page says nothing is sent |
| `src/pages/doctor/DoctorPages.jsx` | "Review Whisper STT transcripts … before patient EHR synchronization" → review-and-sign wording; the save toast no longer claims EHR sync |

## 6. Test suite and duplicate routes

| File | What changed | Why |
|---|---|---|
| `test-suite.js` | Rewritten as a real runner: 29 assertions (catalogue, identity resolution, date coherence, slot maths, seed conflicts, apiClient exports + mapping, service imports, route duplicates, sidebar links). Prints FAIL and exits 1 on any failure | Old suite printed PASS unconditionally |
| `src/App.jsx` | Removed `/reception/checkin` (alias of `/reception`) and `/lab/upload` (alias of `/lab/queue`) | Duplicate routes |
| `src/utils/nav.js` | Removed the two sidebar entries that pointed at those aliases | They would have 404'd |

## Verification

- `npm install` → 68 packages, no errors
- `npm run build` → success
- `npm test` → 29/29 checks pass; the suite was confirmed to fail (and exit non-zero) when a seed date was deliberately broken
- Screenshots (headless Chrome, production build): home, patient dashboard, patient record, doctor dashboard, doctor schedule, and a freshly registered patient's dashboard
- Every portal route visited as its own role: no page errors and no app console errors. The single 404 is the browser's automatic /favicon.ico request (the app declares no favicon); pre-existing, left alone to keep the change set small
