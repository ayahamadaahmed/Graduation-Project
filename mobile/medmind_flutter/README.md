# MedMind Flutter (patient app + staff portals: doctor, front desk, laboratory)

Design: "Living Light" (tokens.json): limestone / forest / terracotta, Alexandria + Noto Sans Arabic / IBM Plex Sans + Mono. Arabic RTL first, EN switch on the welcome screen.

One build, two sides: the patient app (already delivered) and the professional app. S-03 "How will you use MedMind?" picks the side; the professional card opens staff sign-in, and the signed-in role decides which portal opens: the doctor app (0.2.0), the front desk (0.3.0) or the laboratory (0.3.0). The provider admin has no portal in the app and lands on ST-08, as before.

## First run
1. Unzip, then in this folder:
   flutter create . --project-name medmind_flutter --org com.medmind --platforms android,ios
2. Android: in android/app/src/main/AndroidManifest.xml
   - above <application>:  <uses-permission android:name="android.permission.INTERNET"/>
   - on <application ...>: android:usesCleartextTraffic="true"   (plain-http dev backend)
3. flutter pub get
4. flutter run
The android folder in this zip already carries steps 1 and 2 (INTERNET permission and cleartext allowed); re-check them if you regenerate it.
Fonts come from the google_fonts package (downloaded on first use, needs internet once). To self-host later, drop the font files in assets/fonts and register them in pubspec.

## Backend address: lib/core/config/app_config.dart (one place)
- Android emulator default: http://10.0.2.2:8000 (confirmed for this project)
- iOS simulator/desktop: http://127.0.0.1:8000
- Override: flutter run --dart-define=API_BASE_URL=http://192.168.1.20:8000
- _productionUrl in the same file is the empty TODO: drop the real URL there and it wins over the platform defaults.
- The OpenAPI spec declares no `servers` entry, so the base URL is entirely ours to set.

## Structure
lib/core            config, session (patient/staff), network (dio, tenant header, refresh per session kind),
                    storage (secure tokens + tenant + staff profile), prefs (language, first run),
                    theme (tokens.dart, app_theme.dart), l10n (AR/EN), widgets (shared components)
lib/features/shell  S-01 splash, S-02 welcome+language, S-03 choose experience, S-04 offline, S-05 server error, S-06 session ended, S-07 about/legal
lib/features/auth   data/ state/ UI/{screens,widgets}: P-01 sign in (+loading/error/locked), P-02 activate, P-03 verify code, P-04 account ready,
                    P-05 forgot password (+sent), P-06 reset (+done), P-46 new to MedMind
lib/features/home       P-07 Home (restricted card when identity is not verified)
lib/features/discovery  P-08..P-20 find care, results, doctor/provider/branch/department/lab test, slot picker
lib/features/booking    P-21..P-28 review, gate, confirmed, handoff, my appointments, cancel, reschedule
lib/features/records    P-29..P-35 timeline, reports, report detail, document, note, visit, notifications
lib/features/account    P-36..P-44 account, identity, contacts, notification prefs, emergency, consents, access, my data, settings
lib/features/shell      also the 5-tab shell (nested navigators)
lib/features/staff_auth ST-01 sign in, ST-02 two-step verification, ST-03 TOTP enrolment, ST-04 accept invitation,
                        ST-05 activation, ST-07 forgot password (guidance), ST-08 access denied
lib/features/doctor     D-01 today, D-02 appointment, D-03 patient lookup, D-04 chart, D-05 visits, D-06 reports,
                        D-07 clinical notes, D-08 note editor, D-09 encounter workspace, D-10 consultation/SOAP,
                        D-11 order and referral, D-12 referrals sent, D-13 my schedule, D-14 time off, D-15 break-glass
lib/features/reception  F-01 front desk home (day strip, board, escalations), F-10 booking details,
                        F-11 cancel with a coded reason, F-12 reschedule, F-04 walk-in, the request queue
                        (six views) and the escalation queue (assign, resolve with a note)
lib/features/lab        L-01 lab home (specimens and results), L-04/L-05 lab bookings and specimen collection,
                        L-06 result entry, L-07 report detail and lifecycle, L-08 report queue
lib/features/staff_auth also the account tab shared by the three portals and the sign-out dialog

## Patient side: real vs demo
Real: auth, /patients/me, search + public discovery, /patients/me/* records, notifications, all account endpoints.
Demo (labelled DemoBadge, flag DEMO_DATA, default true): appointments/book/cancel/reschedule (no patient API), departments, services, lab tests, branch hours/phone, and record/notification fallback when the backend errors or returns nothing.
With --dart-define=DEMO_DATA=false: no fake booking; P-24 handoff is shown instead.

## Doctor side: real vs demo
Staff sign-in uses the organisation code as X-Tenant-ID, then two-step verification. Both MFA handshakes are handled: a 200 with mfa_verified / mfa_enrollment_required flags, or a 401 that carries MFA_REQUIRED plus mfa_token.
Real: /auth/login, /auth/mfa/verify, /auth/mfa/totp/enroll + /confirm, /auth/refresh, /auth/logout, /auth/me, /invitations/accept,
/appointments/reference/{ref}, /appointments/patient/{id}, /staff/patients/lookup, /patients?q,
/staff/patients/{id}/medical-history, /visits, /reports, /reports/lab/{id}, /clinical-notes (list, create, sign),
/encounters (create, get), /vitals, /diagnoses, /medication-orders, /treatment-plans, /service-catalog,
/service-requests, /referrals (create, list), /break-glass (start, end, reviews), /doctors/{id}/availability,
/consultations + /generate-soap + /soap-drafts/{id}/submit.
Demo only (labelled, behind the same DEMO_DATA flag): D-01 the day list (no staff worklist route yet, GAP-07), the booked list on D-13 (GAP-09), D-14 time off (no route), and the inbox (staff notification scope is not documented).
Untyped in the spec, parsed defensively: the vitals, diagnoses, medication-orders, treatment-plans and history-entries lists come back as plain objects, so their cards show the fields that exist and keep the rest.
Role gate: doctor, receptionist and lab_staff each open their own portal; any other staff role (including the provider admin) lands on ST-08 with a sign-out.

## Front desk: real vs demo
All demo, labelled with the DemoBadge: the day board, the request queue, check-in / complete, cancel
(coded reason), reschedule, walk-in registration and the escalation queue. The backend has no front-desk
worklist, no check-in / complete contract and no escalation queue (GAP-07, GAP-08), so every rule lives in
`ReceptionRepository` and runs on the demo state in memory: Pending → Confirmed → Checked In → Completed,
cancelled with a reason, reschedule keeps the status, check-in only on the desk day (Fridays and Saturdays
are closed, so the desk day is the next clinic day). Nothing is sent anywhere and no notification is created.

## Laboratory: real vs demo
All demo, labelled with the DemoBadge: lab bookings, specimen collection (type + barcode required, barcode
unique), result entry (analyte rows typed exactly as issued — never pre-filled, never interpreted), the
report queue and the Draft → Under Review → Reviewed → Released lifecycle. Reviewing records the review;
releasing is a second, explicit step; and neither can be done by the person who entered or submitted the
result (four-eyes). The staff profile carries no reviewer flag yet, so the demo signs in as a diagnostic
reviewer. Appointment, specimen and report status are always shown as three separate things.

## Notes
- Back navigation returns to the root of the current stack (the tab root), not one page at a time, as he asked on Dec 2.
- Do not run `dart fix --apply` on a newer SDK that rewrites material.dart imports to material_ui; it breaks older SDKs.
- Verified with `flutter analyze` (0 errors, 0 warnings) and `flutter test`. Not run on a device or against a live backend.

## 0.4.1 — Preview build with a demo sign-in (off by default)

A preview build has to be walkable without a backend, because every portal sits
behind a login that calls the API. One compile-time flag adds a demo sign-in and
nothing else:

```
flutter build web --release --dart-define=DEMO_LOGIN=true
```

- `AppConfig.demoLogin` (`lib/core/config/app_config.dart`) is `bool.fromEnvironment('DEMO_LOGIN')`, so it is a compile-time `false` in every normal build.
- Patient: `AuthRepository.login` returns `AuthRepository.demoPatient` and stores no token, so a reload goes back to the sign-in screen.
- Staff: `StaffAuthRepository.login(demoRole: ...)` builds a `StaffSession` for the picked role; `StaffSignInScreen` shows a role picker (`Pill`s) and skips the field validation. Any credentials work.
- Assistant: `assistantGateway()` returns `DemoAssistantGateway` (a local keyword script in `lib/features/assistant/data/assistant_gateway.dart`) only when the flag is on **and** no `AGENT_BASE_URL` is configured. Every reply starts with `بيانات تجريبية —`. With a configured AI address the real `HttpAssistantGateway` is used, and with the flag off the honest `UnavailableGateway` stays exactly as it was.
- `DemoRibbon` (`lib/core/widgets/demo_ribbon.dart`) draws a strip above every screen when the flag is on, and is a pass-through otherwise.
- No network call is made behind any of this: the demo session and the demo replies are built on the device.

Tests cover both runs: `flutter test` (flag off: the demo flag must be false and
the unavailable gateway must be selected) and
`flutter test --dart-define=DEMO_LOGIN=true` (demo patient, staff roles, every
scripted reply marked, emergency card, fallback to a doctor).

## 0.4.0 — Video consultation, assistant chat, AI note review

The screens are built. The services behind them are not connected yet, so every
screen shows an honest "not available yet" state instead of pretending.

### Screens added

| Screen | File | Who |
| --- | --- | --- |
| Video visits hub | `lib/features/teleconsult/UI/screens/teleconsult_hub_screen.dart` | patient + doctor |
| Waiting room (permissions, consent) | `.../teleconsult/UI/screens/waiting_room_screen.dart` | patient + doctor |
| Live call | `.../teleconsult/UI/screens/call_screen.dart` | patient + doctor |
| Ask (assistant) tab | `lib/features/assistant/UI/screens/assistant_screen.dart` | patient |
| Note review list | `lib/features/ai_reports/UI/screens/ai_reports_list_screen.dart` | doctor |
| Note review detail (SOAP, approve/reject) | `.../ai_reports/UI/screens/ai_report_detail_screen.dart` | doctor |

Entry points: patient Home quick action "زيارة مرئية", the appointment detail
"ادخل غرفة الانتظار" on a confirmed online visit, the new "اسأل" tab (index 3),
and on the doctor's Today screen "مراجعة النوتات" + "زيارة مرئية".

### Endpoints used (all still to be confirmed with the team)

| Call | Route |
| --- | --- |
| Room token | `POST /api/v1/teleconsult/sessions/{appointment_id}/token` |
| Consent read / write | `GET`/`POST /api/v1/teleconsult/sessions/{appointment_id}/consent` |
| End the visit | `POST /api/v1/teleconsult/sessions/{appointment_id}/end` |
| AI drafts | `GET /api/v1/ai-reports?status=draft&mine=true` |
| One draft | `GET /api/v1/ai-reports/{id}` |
| Save SOAP | `PUT /api/v1/ai-reports/{id}/soap` |
| Approve / reject | `POST /api/v1/ai-reports/{id}/approve`, `.../reject` |
| Assistant | `AGENT_BASE_URL` + `/api/v1/assistant/conversations` and `/messages` |

Every one of these lives in a single constant in its repository, so repointing
is a one-line change.

### Configuration

```
flutter run --dart-define=AGENT_BASE_URL=https://ai.example      # assistant + notes
flutter run --dart-define=LIVEKIT_URL=wss://rtc.example          # fallback only
```

The app never holds an AI key or a LiveKit secret, never mints a LiveKit token
and never calls a model directly. The token always comes from our backend.

### States that show "not available"

- Room token 404/501/503 → "المكالمة المرئية غير مُفعّلة على السيرفر بعد", the Join
  button stays disabled and no room is opened.
- 409 (not confirmed / not an online visit) → "الزيارة غير مؤكَّدة بعد".
- Assistant without `AGENT_BASE_URL` → one empty state, no canned replies.
- AI reports 404/501/503 → "مراجعة النوتات غير مُفعّلة على السيرفر بعد".

Demo data (`DEMO_DATA=true`, the default) fills the visits hub and the drafts
list, and every such screen carries the "بيانات تجريبية" label.

### Screenshot harness

`tool/screenshot_main.dart` boots one screen at a time for capture:

```
flutter build web -t tool/screenshot_main.dart
# then open #teleconsult, #waiting, #notes, #note-detail, #assistant
```

It is a development tool, not part of the shipped app.
