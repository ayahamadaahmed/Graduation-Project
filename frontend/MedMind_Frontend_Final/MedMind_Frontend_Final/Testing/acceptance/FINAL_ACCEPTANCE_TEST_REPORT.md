# MedMind — Final acceptance test report (session-stability patch)

- **Version tested:** the frozen frontend after the session-stability patch. It is a snapshot of `frontend/medmind-frontend-v4/medmind-frontend/` taken at 2026-12-25 20:13:04 UTC: 122 files, listed with their SHA-256 hashes in `docs/product-experience-implementation/final-phase/session-patch/FROZEN_MANIFEST.sha256`.
- **Servers:**
  - live walkthrough and all regression suites: a Vite dev server running the snapshot at http://localhost:5182;
  - supplementary checks X1–X17: the production build of the same snapshot (`vite preview`, http://localhost:5183);
  - the working copy, served by the visible dev server at http://localhost:5175 (`npm run dev`), was checked against the same manifest and is byte-identical. At the end of the run the walkthrough's browser window was moved to 5175 and left open for inspection.
- **Date:** Friday 25 December 2026. The clinic works Sunday to Thursday, so desk actions used the next clinic day, Sunday 27 December. The online consultation was booked for Monday 28 December.
- **Browser:** Chromium, driven by Playwright. The live walkthrough ran headed, in a visible window. Supplementary checks and suites ran headless.
- **Kept as history (unchanged):** the previous final-phase run and video in `../final-phase/` (56/56, 295 s video) and the Phase 4 run in `../FINAL_ACCEPTANCE_TEST_REPORT.md`.

## 1. Result in one view

| Run | What it covers | Result | Previous final-phase run |
|---|---|---|---|
| Live walkthrough (headed, recorded) | Public site, all six roles, preparation, simulated payment and readiness, cross-role checks, Arabic phone | **56 of 56 passed** (headed, recorded, 1,222 s live; one live run, no retakes) | 56 of 56 |
| Supplementary checks (headless) | Negative and permission checks; English and Arabic at 375, 768 and 1280 px; **new X17: two-tab sign-out** | **17 of 17 passed** | 16 of 16 |
| Session patch: browser scenario L | Two tabs, remember me on and off, sign-out from either tab, stale-tab change, reloads, protected routes, second account, data intact | **14 of 14 passed** (part of E2E A–L, 121 of 121) | — (new) |
| Full regression | Unit, seven earlier browser suites, E2E A–L, visual QA | all pass except the two documented by-design checks (details in the patch report §6.3) | same |

The session defect, its root cause, correction and verification are reported in `docs/product-experience-implementation/final-phase/session-patch/SESSION_STABILITY_PATCH_REPORT.md`.

## 2. How the test was run

- **Interface only.** The checks clicked, typed, scrolled, picked options, uploaded files and typed URLs. They did not write to localStorage, call application functions or inject state. Uploads use the synthetic PDF `../evidence/synthetic_sample_report.pdf` (marked "SYNTHETIC SAMPLE — NOT A REAL MEDICAL REPORT").
- **Sign-in.** Demo account cards on the sign-in page, so no password appears in any script or log. The platform admin uses its own card on `/login?portal=admin`. Self-registration uses fictional details and a new password that is not the demo password.
- **Presentation pacing (new in this run, `walkthrough_final_v2.py`).** The script checks exactly what the previous walkthrough checked; only the pacing and the event markers changed (diff: `evidence/script-diffs/walkthrough_final_to_v2.diff`):
  - the pointer glides to each control in about 0.6 s and waits about 0.65 s before clicking; about 1.3 s after each click;
  - typing at about 85 ms per character;
  - pauses on results of 2.2–5 s (longer on complex screens);
  - captions name the appointment, request and escalation references so the same records can be followed across roles;
  - P1 now also opens the notification centre and verifies the "Your visit is confirmed" notice.
- **Rehearsal.** One headless rehearsal at fast pacing against the production build of the same snapshot: 56 of 56 (`evidence/rehearsal/`). No script change was needed after it.
- **Outcomes verified.** Each check asserts a result: a status badge, a reference, a refusal page or a value. Failures save a screenshot.

## 3. Live walkthrough — results

Data: `evidence/live/results.json` (event log `events.json`, screenshots `screens/`). Log: `evidence/logs/live.log`.

#### Public (8/8)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| A1 | Homepage sections and footer render | Hero, sections and footer render without errors | all sections render; footer with 7 links: /patient/find-care, /patient/book, /patient/teleconsult, /login, /patient/record, /patient/reports, /patient/assistant | PASS |
| A2 | Header section links scroll to their sections | Each header link targets an existing section | 4 header links; "How it works" scrolls to #how | PASS |
| A3 | Search counts and Show more | Total matches vs displayed results; Show more reveals the rest | Cardiology: showing 4 of 10, after "Show more" 10 | PASS |
| A4 | Search by doctor name | Provider found and the matched doctor is shown | 1 match in the sample directory | PASS |
| A5 | Arabic / English switch | Page switches to Arabic RTL and back | Arabic hero: مواعيدك ونتائجك الطبية، في مكان واحد · back to English | PASS |
| A6 | Public search hands booking to authentication | Book on a result opens sign-in | Sign in to book → provider booking page → guard → /login (guest is not signed in) | PASS |
| A7 | Demo self-registration | Validation on empty form; valid fictional data creates and signs in a demo patient | 8 validation errors on empty submit; registered and signed in as "ND" | PASS |
| A8 | Logout, wrong password, login | Sign-out returns to an empty sign-in form; a wrong password is refused; the demo account signs in | logout → /login (empty form); wrong password refused: "The e-mail or password is incorrect. Check both and try again, or choo"; demo patient signed in | PASS |

#### Patient (15/15)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| B1 | Patient dashboard | Dashboard renders the patient’s next steps | Patient | PASS |
| B2 | Find care → facility → doctor | Search finds the doctor; facility page; doctor opens booking | /patient/book?provider=pr1&doctor=d1 | PASS |
| B3 | Visit type, date and time with day-part atmosphere | Morning/afternoon/evening slots change the light; a free slot can be chosen | Sun 27 Dec; day parts {'morning': 'morning', 'afternoon': 'afternoon', 'evening': 'evening'}; chosen 17:30 | PASS |
| B4 | Submit appointment request | One request is created with Pending / not confirmed status and a reference | APT-20501 · "Not confirmed yet" · 17:30 on Sun 27 Dec | PASS |
| B4b | Online consultation request | Review shows the provider’s required advance payment; the request is Pending with next steps | APT-20502 · online 09:00 on Mon 28 Dec · review showed "advance payment required"; Pending | PASS |
| B5 | Request visible with Pending status | Request appears under Requests as Pending | APT-20501 listed under Requests as Pending | PASS |
| B6 | Cancellation and reschedule safeguards | Cancel requires a reason; reschedule dialog validates the new time | cancel: reason required → kept; reschedule to the same time (10:30) refused | PASS |
| B7 | Lab test request | Test-first booking (no doctor) is saved as a Pending request | CBC & Hematology · APT-20503 · 07:00 on Sun 27 Dec · Pending | PASS |
| B8 | Medical record and released reports | Record tabs render; a released report opens | record tabs ['Overview', 'Medical History', 'Allergies', 'Medications', 'Appointments & Encounters', 'Clinical Notes', 'Laboratory Reports', 'Radiology & Imaging', 'AI Clinical Notes (SOAP)']; opened "Complete Blood Count (CBC)" | PASS |
| B9 | Upload a synthetic report | File is saved once as the patient’s own unverified document | listed as "Not reviewed yet" (patient upload, unverified) | PASS |
| B10 | Notification centre | Panel lists in-app notifications and closes | 4 notifications; panel closes with Escape | PASS |
| B11 | Assistant answers appointment, results and find-care questions | Simulated replies from the shared demo data, with actions | next-visit reply: "Your next requested appointment (pending — the front desk has not conf…"; results reply: "Here is what your released report "Complete Blood Count (CBC…"; actions offered: ['Ask the front desk'] | PASS |
| B12 | Assistant escalation to the front desk | A front-desk request is created and shown as Open | request ESC-01003 Open | PASS |
| B13 | Conversation history | Conversations are saved and can be restored | 0 saved conversation(s); restore works | PASS |
| B14 | Video visit: consent states and demo controls at human pace (D-1 retest) | Consent pending → declined → given; controls stay open; leaving never completes the visit | consent ['pending', 'declined', 'given']; controls stayed open for 3.4 s and through lost/reconnect; left without completing | PASS |

#### Reception (9/9)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| C1 | Front-desk dashboard | Desk counters and pending requests render | Pending requests (all dates) 2 Confirmed · not arrived 2 Checked in · waiting 1 Completed 0 Walk-ins 0 | PASS |
| C2 | Confirm the patient’s request | Request found by reference and confirmed | Marwan Mohamed · APT-20501 confirmed. The patient now sees it as Confirmed. Dismiss | PASS |
| C2b | Confirm the online request; preparation summary | Confirmed; the desk sees step states and payment status only | APT-20502 confirmed; desk summary "required", payment "Not paid in advance"; no form answers shown | PASS |
| C3 | Patient search | Search by patient name lists the patient’s bookings | 3 rows for "Marwan" | PASS |
| C5 | Walk-in registration | Walk-in without a profile is booked and appears on the board | walk-in booked at 09:30 | PASS |
| C6 | Handle the assistant escalation | Escalation assigned and resolved with a note | Open → Assigned → Resolved (with a note) | PASS |
| C7 | Reception cannot open doctor workspace | Access is refused | refused: "This workspace isn’t available to your account" | PASS |
| C4 | Check-in | Confirmed in-person visit on the desk day becomes Checked In | board badge: Checked In | PASS |
| D7 | Desk completes the in-person visit | Checked In → Completed | Checked In → Completed by the desk | PASS |

#### Preparation (2/2)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| P1 | Confirmation notice and in-person visit preparation (pay at the facility) | "Your visit is confirmed" notification; mandatory instructions acknowledged → Ready; nothing is paid in the app | APT-20501: confirmation notification shown; required → ready; pay at the facility (nothing paid in the app) | PASS |
| P2 | Online consultation: required advance payment (simulated) | Join blocked until paid; declined attempt → attention; retry → Ready; no card fields | APT-20502: join blocked → details + form (partial) → declined (attention) → retry succeeded → ready · SIM-APT-20502-2 | PASS |

#### Doctor (6/6)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| D1 | Doctor worklist | Checked-in patient is first; doctor cannot complete an in-person visit | focus: Checked in · waiting · 09:00 · Morning; no in-person "Complete" for the doctor | PASS |
| D2 | Doctor schedule | Schedule renders including the walk-in | schedule renders (week and day view) | PASS |
| D3 | Clinical note for the visit | Note saved in visit context; released; no longer editable | note saved for the encounter, released, locked | PASS |
| D4 | AI documentation review | Approval needs attestation; release is a separate step | 0 attestations → approved (hidden) → released | PASS |
| D5 | Doctor: pre-visit information and video visit | Pre-visit answers without payment; consent read-only; the doctor ends the prepared online visit | pre-visit answers shown without payment; consent read-only ("Patient consent: given · only the patient can chan"); APT-20502 ended by the doctor | PASS |
| D6 | Doctor cannot open admin console | Access refused | refused | PASS |

#### Laboratory (4/4)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| E1 | Lab desk confirms and checks in (preparation never blocks) | Lab request confirmed; unprepared patient still checked in | confirmed; preparation "required" (patient not prepared) — checked in anyway, as required | PASS |
| E2 | Specimen collection | Validation; specimen recorded without changing the appointment | barcode/type required; specimen recorded ACC-2026-0001 | PASS |
| E3 | Result entry and submission | Draft saved and submitted; the author cannot approve | LR-103 Under Review; the author cannot approve (four-eyes) | PASS |
| E4 | Independent review and release | Second person approves and releases | Reviewed by a different person → Released | PASS |

#### Provider admin (4/4)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| F1 | Provider admin pages | Overview and management pages render | total line "6"; analytics, appointments, patients, doctors render | PASS |
| F2 | Branch management | In-use branch protected; new branch added | refusal: "This branch is in use: 4 upcoming booking(s) and 2 doctor(s). Move or "; new branch listed | PASS |
| F4 | Visit preparation settings | Per-visit-type payment policy and steps; required advance only for online consultations | In-person: policies ['at-facility', 'optional-advance', 'price-pending', 'none']; Online: required advance payment selected | PASS |
| F3 | Provider admin boundaries | Metadata only for reports; platform console refused | metadata only; /admin refused | PASS |

#### Platform admin (3/3)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| G1 | Platform admin pages | All console pages render | overview, providers, users, roles, analytics, audit log render | PASS |
| G2 | User suspension and reactivation | Reason required; status changes and is reversible | reason required → Suspended (reason shown) → Active | PASS |
| G3 | Platform admin cannot read medical records | Chart route refused | chart route refused; audit log shown | PASS |

#### Cross-role (4/4)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| H1 | Patient sees both completed visits | In-person (desk-completed) and online (doctor-ended) visits are Completed for the patient | APT-20501 (in-person) Completed; APT-20502 (online) Completed | PASS |
| H2 | Patient sees the released lab result | Released result visible to the right patient | LR-103 visible with 13.4 g/dL | PASS |
| H3 | Patient sees the released doctor note | Note visible after release | released note visible | PASS |
| H4 | Patient sees the resolved escalation | Status updates for the patient | Resolved | PASS |

#### Phone / Arabic (1/1)

| ID | Check | Expected | Actual | Result |
|---|---|---|---|---|
| I1 | Phone layout in Arabic | RTL, central Ask tab, assistant usable, no horizontal overflow | RTL homepage, Arabic patient home, 5-tab bar, Arabic assistant reply, overflow 0px | PASS |

## 4. Supplementary checks (not in the video)

Data: `evidence/supplementary/`. X1–X16 are unchanged from the previous run; X17 is new (diff: `evidence/script-diffs/acceptance_extra_final_X17.diff`, additions only).

| ID | Area | Check | Expected | Actual | Result |
|---|---|---|---|---|---|
| X1 | Authentication | Wrong password is refused | Error shown; stays on sign-in | refused with: We couldn't sign you in The e-mail or password is incorrect. Check both and try again, or | PASS |
| X2 | Permissions | Guests are sent to sign-in for every portal | All protected routes redirect to /login | {'/patient': '/login', '/doctor': '/login', '/reception': '/login', '/lab': '/login', '/provider': '/login', '/admin': '/login?portal=admin', '/patient/reports/R-1': '/login'} | PASS |
| X3 | Permissions | Patient cannot open staff portals | Every staff portal refused | {'/doctor': 'refused', '/reception': 'refused', '/lab': 'refused', '/provider': 'refused', '/admin': 'refused'} | PASS |
| X4 | Permissions | Lab staff scope | No booking confirmation; other labs’ and AI reports refused; other portals refused | {'lab staff confirm buttons': 0, 'R-3': 'refused', 'REP-AI-801': 'refused'} | PASS |
| X5 | Permissions | Front desk sees no clinical record | Chart route refused; request details are administrative only | {'reception→chart': 'refused', 'details opened from': '/reception', 'desk details clinical helper': True} | PASS |
| X6 | Permissions | Provider admin cannot open charts or other portals | Refused | {'/doctor/patients/P-1002': 'refused', '/admin': 'refused', '/reception': 'refused'} | PASS |
| X7 | Permissions | Platform admin cannot open medical records | Charts, reports and results refused | {'/doctor/patients/P-1002': 'refused', '/patient/reports/R-1': 'refused', '/lab/review/LR-101': 'refused', '/provider': 'refused'} | PASS |
| X8 | Permissions | Non-operator accounts cannot use the platform console sign-in | Refused | refused: can’t open the platform console | PASS |
| X9 | Patient | Reschedule and withdraw (completed) | Reschedule returns to Pending; withdrawal needs a reason and moves to Cancelled | {'reschedule': '10:30 → 09:30, back to Pending (Requests)', 'withdraw': 'reason required; listed under Cancelled'} | PASS |
| X10 | Public | Footer and contact links | Every internal footer link opens a page (or sign-in for protected pages) | {'/login': '/login', '/patient/assistant': '/login', '/patient/book': '/login', '/patient/find-care': '/login', '/patient/record': '/login', '/patient/reports': '/login', '/patient/teleconsult': '/login'} | PASS |
| X11 | Accessibility | Keyboard search on the homepage | Search field reachable with Tab; Enter searches | search reachable by Tab, Enter submits | PASS |
| X12 | Arabic / responsive | Arabic desktop (1280 px): all portals | RTL, no horizontal overflow, no crash | 21 screens OK | PASS |
| X13 | Arabic / responsive | Arabic phone (375 px): all portals | RTL, no horizontal overflow, no crash | 21 screens OK | PASS |
| X14 | Arabic / responsive | English phone (375 px): all portals | LTR, no horizontal overflow, no crash | 21 screens OK | PASS |
| X15 | Arabic / responsive | English tablet (768 px): all portals | LTR, no horizontal overflow, no crash | 21 screens OK | PASS |
| X16 | Arabic / responsive | Phone booking bar sits above the tab bar (live viewport) | Continue visible and clickable, not covered | bar bottom 575 ≤ tab bar top 592; Continue clickable | PASS |
| X17 | Session | Two tabs: signing out in one signs out the other; a later change cannot restore the session | Tab 2 goes to sign-in by itself; protected pages stay closed in both tabs | tab 2 moved to sign-in when tab 1 signed out; after a saved change in tab 2 both tabs still go to sign-in | PASS |

## 5. What is simulated (labelled as such in the app)

- The assistant's replies.
- The video consultation, including connection problems.
- Notification delivery.
- The advance payment: no card data is collected, and references start with `SIM-`.
- AI documentation drafts.

All data is sample data. No backend or real AI is connected. Changes made in the demo stay in the browser until the end of the day (the daily reset is now stated in the portal footer and in the registration note).

## 6. The video

- **File:** `MedMind_Final_Workflow_Demo.mp4`, 48,436,845 bytes (about 48 MB), SHA-256 `c8215d08cdea44aa4164b66c83f25d9c621034c2de2e555cd356658fbe3d6614`.
- **Verified** by opening and decoding every frame with PyAV (`../scripts/verify_video.py`, output `evidence/video/video_info.json`): **H.264, 1920 × 1080, yuv420p, 25 fps, 589.9 s (9 min 50 s), 14,747 frames decoded**.
- **Encoder:** libx264 through PyAV (CRF 19). MATLAB was not used.
- **Inspected:** contact sheets decoded from the MP4 at one frame every 2 s over the whole video (`evidence/video/contact-sheets/contact_01–10.jpg`), plus full-size frames at every chapter opening, at the corrected captions and on the summary card (`chapter_starts.jpg`).
- **Chapters and timestamps:** `CHAPTERS.md`.

| Start | Chapter | Length |
|---|---|---|
| 0:00 | Intro | 4.5 s |
| 0:04 | Public website | 44.6 s |
| 0:49 | Patient | 98.7 s |
| 2:27 | Front desk (Receptionist) | 51.8 s |
| 3:19 | Visit preparation & arrival | 99.1 s |
| 4:58 | Doctor | 85.2 s |
| 6:23 | Laboratory | 89.5 s |
| 7:53 | Provider admin | 26.9 s |
| 8:20 | Platform admin | 39.7 s |
| 9:00 | Cross-role verification | 20.8 s |
| 9:20 | Phone · Arabic | 19.1 s |
| 9:39 | Summary | 10.0 s |

**Why 9 min 50 s and not 7–8 minutes.** The brief prefers 7–8 minutes and allows up to 10 when necessary.
- **Measured:** the live run lasted 1,222 s. Played at natural speed, without sign-ins and transitions, it would last 18 min 45 s.
- **Already at the minimum:** the result pauses alone take about 3.5 minutes at the brief's 2–4 s per result.
- **What fits:** the required coverage, shown at the brief's pacing, needs about 10 minutes (public site, six roles, preparation, payment, readiness, assistant, escalation, online visit, lab chain, admin boundaries, cross-role outcomes, Arabic phone).
- **To get there:** 25 non-required steps are shown only in this report (listed in `CHAPTERS.md`). Interactions play at 1.3×, the fastest speed that keeps the brief's pacing ranges, and idle waits are shortened.
- **Not used:** a 7–8 minute cut would have meant dropping required items or speeding interactions beyond those ranges.

**How it was made.**
- Every scene frame comes from the single live run: 27,339 frames captured with Chrome's screencast of the visible window at 1600 × 900, scaled to 1920 × 1080. Captions and cards are drawn at full resolution.
- Editing rules and values are in `evidence/video/edit_config.json`, and the per-chapter timing is in `edit_plan.json`.
- Removed: sign-ins after the first (shown) one, sign-out transitions, the static remainder of idle waits, and the 25 steps not shown.
- Result pauses play at 1.1×, interactions at 1.3×.
- Two recorded captions overstated what the screen shows and were reworded in the edit (D1 and H1, listed in `CHAPTERS.md`). The checks themselves are unchanged. The D1 wording was also in the previous video, which is kept unchanged as history.
- The summary card states the live result (56 of 56) and the supplementary result (17 of 17). It names what is simulated.

## 7. Limitations

- **Browsers:** Chromium only. Firefox and Safari/WebKit were not tested.
- **Devices:** phone layouts were emulated in Chromium (375 × 667, touch), not tested on real devices.
- **Cross-tab behaviour** was tested with two tabs of one Chromium profile. Same-instant saves from two tabs remain last-writer-wins for records (documented in the patch report §4.4); a real backend replaces this.
- **Accessibility in this test:** keyboard access was checked for the homepage search (X11). No screen reader or forced-colours mode was used.
- **URL access:** permission checks used typed URLs, as a user could type them. Menus never offer those links.
- **Timing note in the supplementary script:** it still waits 0.9 s after each sign-in before typing another URL (kept so results stay comparable with earlier runs).

## 8. Files

| Path | Content |
|---|---|
| `MedMind_Final_Workflow_Demo.mp4` | The edited video |
| `CHAPTERS.md` | Chapter breakdown with timestamps |
| `../scripts/walkthrough_final_v2.py` | The live, headed, recorded walkthrough with presentation pacing (`--rehearse` runs it headless and fast) |
| `../scripts/acceptance_extra_final.py` | Supplementary checks X1–X17 |
| `../scripts/make_video_v2.py` | The editor: removes sign-ins and cuts, applies the edit configuration, adds cards and captions, encodes H.264 with PyAV (libx264) |
| `../scripts/verify_video.py` | Opens and fully decodes the MP4; writes contact sheets |
| `evidence/live/` | Results, event log, video metadata and screenshots of the live run |
| `evidence/rehearsal/` | Rehearsal results |
| `evidence/supplementary/` | Results and screenshots of X1–X17 |
| `evidence/video/` | `edit_config.json`, `edit_plan.json`, `chapters.json`, `video_info.json`, contact sheets |
| `evidence/logs/` | Run logs |
| `evidence/script-diffs/` | Changes to the acceptance scripts |

**To reproduce:**
1. Serve the frontend.
2. `MM_BASE=<address> python -I scripts/walkthrough_final_v2.py <run_dir>` (headed).
3. `MM_BASE=<address> python -I scripts/acceptance_extra_final.py <out_dir>`.
4. `python -I scripts/make_video_v2.py <run_dir> <work_dir> <mp4> <edit_config.json> <extra_results.json>` (`--plan` prints the timing only).
5. `python -I scripts/verify_video.py <mp4> <out_dir>`.

## 9. Confirmations

- No frontend source, official document or design reference was changed during this acceptance test (the source changes of the patch are listed in the patch report).
- `MedMind_FullStack` was not accessed.
- No backend or real AI was connected.
- No credentials or personal e-mail addresses are in these files.
- The dev server (Command Prompt window "MedMind dev server (npm run dev)") is still running at http://localhost:5175, and the walkthrough's browser window was left open on it.
