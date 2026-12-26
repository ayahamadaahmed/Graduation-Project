# MedMind_Final_Workflow_Demo.mp4 — chapters

Duration **9:50** (589.9 s) · 1920 × 1080 · 25 fps · H.264. Every scene frame comes from the single headed live run (56 of 56 checks passed). Title cards, captions and the summary card are the only added images.

| Start | Chapter | Length | What is shown (step IDs from the acceptance report) |
|---|---|---|---|
| 0:00 | Intro | 4.5 s | Version, what is simulated, sample data only |
| 0:04 | Public website | 44.6 s | A1 Homepage sections and footer render; A3 Search counts and Show more; A8 Logout, wrong password, login |
| 0:49 | Patient | 98.7 s | B3 Visit type, date and time with day-part atmosphere; B4 Submit appointment request; B9 Upload a synthetic report; B11 Assistant answers appointment, results and find-care questions; B12 Assistant escalation to the front desk |
| 2:27 | Front desk (Receptionist) | 51.8 s | C2 Confirm the patient’s request; C2b Confirm the online request; preparation summary; C6 Handle the assistant escalation |
| 3:19 | Visit preparation & arrival | 99.1 s | P1 Confirmation notice and in-person visit preparation (pay at the facility); P2 Online consultation: required advance payment (simulated); B14 Video visit: consent states and demo controls at human pace (D-1 retest); C4 Check-in |
| 4:58 | Doctor | 85.2 s | D1 Doctor worklist; D3 Clinical note for the visit; D4 AI documentation review; D5 Doctor: pre-visit information and video visit |
| 6:23 | Laboratory | 89.5 s | E1 Lab desk confirms and checks in (preparation never blocks); E2 Specimen collection; E3 Result entry and submission; E4 Independent review and release |
| 7:53 | Provider admin | 26.9 s | F1 Provider admin pages; F4 Visit preparation settings |
| 8:20 | Platform admin | 39.7 s | G1 Platform admin pages; G3 Platform admin cannot read medical records |
| 9:00 | Cross-role verification | 20.8 s | H1 Patient sees both completed visits; H2 Patient sees the released lab result; H4 Patient sees the resolved escalation |
| 9:20 | Phone · Arabic | 19.1 s | I1 Phone layout in Arabic |
| 9:39 | Summary | 10.0 s | Results of this run (56/56) and of the supplementary checks (17/17); what is simulated |

## Verified in the live run but not shown in the video

Shown steps are limited so that the video stays under 10 minutes at the brief's pacing. These steps ran in the same live run, passed, and are reported with their outcomes in `FINAL_ACCEPTANCE_TEST_REPORT.md` §3:

- A2 · Header section links scroll to their sections — PASS
- A4 · Search by doctor name — PASS
- A5 · Arabic / English switch — PASS
- A6 · Public search hands booking to authentication — PASS
- A7 · Demo self-registration — PASS
- B1 · Patient dashboard — PASS
- B2 · Find care → facility → doctor — PASS
- B4b · Online consultation request — PASS
- B5 · Request visible with Pending status — PASS
- B6 · Cancellation and reschedule safeguards — PASS
- B7 · Lab test request — PASS
- B8 · Medical record and released reports — PASS
- B10 · Notification centre — PASS
- B13 · Conversation history — PASS
- C1 · Front-desk dashboard — PASS
- C3 · Patient search — PASS
- C5 · Walk-in registration — PASS
- C7 · Reception cannot open doctor workspace — PASS
- D2 · Doctor schedule — PASS
- D6 · Doctor cannot open admin console — PASS
- D7 · Desk completes the in-person visit — PASS
- F2 · Branch management — PASS
- F3 · Provider admin boundaries — PASS
- G2 · User suspension and reactivation — PASS
- H3 · Patient sees the released doctor note — PASS

## How the recording was edited

- Removed: every sign-in after the first (shown) one — a chapter card or caption names the account —, sign-out transitions, and the steps listed above.
- Interactions play at 1.3×: the recorded pointer glide of about 0.6 s becomes 0.46 s, the pre-click pause 0.65 s becomes 0.5 s, the after-click pause 1.3 s becomes 1.0 s, and typing 85 ms per character becomes 65 ms. All stay inside the pacing the brief asks for.
- Result pauses play at 1.1× (2.0–4.5 s on screen).
- Idle waits: where the screen does not change for longer than 1.3 s (the recorded after-click pause), the static remainder is removed. Nothing visible changes in a removed idle part.
- Two recorded captions were reworded because they overstated what the screen shows (listed in `evidence/video/edit_config.json`, `caption_fix`):
  - D1: "the checked-in patient (APT-20501) leads the worklist" → "checked-in patients lead the worklist — Marwan Mohamed (APT-20501, 17:30) is checked in, pre-visit steps ready". On screen, the first checked-in patient is the sample patient Amina El-Sayed (09:00). The previous video carried the original wording.
  - H1: "is now Completed, with its full history" → "both visits are now Completed — APT-20501 (in-person, completed by the front desk) and APT-20502 (online, ended by the doctor)". The step shows the Past tab, not a history.
- Timing per chapter: `evidence/video/edit_plan.json`. Contact sheets decoded from the MP4: `evidence/video/contact-sheets/`.
