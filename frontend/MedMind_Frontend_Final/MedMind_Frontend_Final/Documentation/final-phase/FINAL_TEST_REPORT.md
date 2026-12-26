# MedMind final frontend phase · Test report

**Date:** 25 December 2026

**Version tested.**
- All final runs target the **frozen snapshot** (manifest `evidence/FROZEN_MANIFEST.sha256`, frozen at 2026-12-25 17:55:59 UTC).
- The snapshot is served by its own Vite server on port 5182, so later edits to the working copy could not leak into the results.
- **Browser:** Chromium through Playwright, except where stated.

## 1. Summary

| Suite | Baseline (Phase 4, before this phase) | Final (frozen snapshot) |
|---|---|---|
| Unit checks (`node test-suite.js`) | 112 / 112 | **130 / 130** (18 new) |
| Original visual-QA E2E (`artifacts/visual-qa/tools/e2e.py`, run from a scratch copy) | 20 / 20 | 20 / 20 (ST-09 setup corrected, §4.2; the first attempt failed on my own correction, §4.3) |
| Phase 2A suite | 16 / 16 | 16 / 16 |
| Phase 2B.1 suite | 20 / 20 | 20 / 20 |
| Phase 2B.2 suite | 22 / 22 | 21 / 22 · the 1 failure is check 7/21, an obsolete forged-identity fixture (§4.1) |
| Phase 2B Final suite | 31 / 31 | 30 / 31 · the 1 failure is B2, an obsolete forged-identity fixture (§4.1) |
| Phase 3B suite | 20 / 20 | 20 / 20 (H1 selector corrected, §4.2) |
| Phase 4 suite | 17 / 17 | 17 / 17 (S1 selector corrected, §4.2) |
| **New** final-phase E2E scenarios A–K (`evidence/e2e_final.py`) | — | **107 / 107** |
| Visual and accessibility QA (`evidence/visual_qa.py`) | — | 558 / 558 |
| Headed recorded acceptance walkthrough (`walkthrough_final.py`) | 50 / 51 (B14 failed, D-1) | **56 of 56 passed** (headed, recorded, 598 s live) |
| Supplementary acceptance checks (`acceptance_extra.py`, final run with the corrected copy `acceptance_extra_final.py`) | 14 / 16 (X1 → D-3, X2 → D-2) | **16 of 16 passed** (second attempt; see §4.2) |
| Production build | OK | OK |

**No test was removed, skipped or weakened.** Every difference from the baseline is explained in §4.

## 2. Defect verification

| Defect | Reproduced on the baseline (`evidence/baseline/repro.json`) | Verified fixed on the final snapshot |
|---|---|---|
| D-2 · fresh browser signed in | `/patient` opened, stored user `marwan@…` | E2E G "a fresh browser … is not treated as signed in"; supplementary X2 X2 **PASS**: every protected route went to `/login` (the platform console to `/login?portal=admin`); unit `guest start` |
| D-3 · wrong password accepted | Known account plus wrong password → `/doctor` | E2E G wrong password / unknown account; walkthrough A8 **PASS**; supplementary X1 X1 **PASS**: refused with “The e-mail or password is incorrect…”; unit `credentials` |
| D-1 · demo controls closing | Open right after the click; closed after 2.5 s | E2E I (open 3.5 s, through reconnect and chat); walkthrough B14 **PASS**: consent pending → declined → given; controls stayed open for 3.4 s and through the simulated loss and reconnection (3.4 s at human pace, no workaround wait); AST check 3 → 0 |
| D-4 · second tab signs the first one out (found this phase) | Found by E2E G in Gate 5 | E2E G (both tabs); unit `"remember me" off …` |
| A11Y-1 · no checkbox/radio focus cue (pre-existing) | Visual QA run on the live server: 2 failures | Visual QA focus checks pass; unit check |
| AR-1 · Arabic in the mono font fallback (pre-existing) | Probe: 5 element types in the baseline | Before/after crops; unit check |

## 3. New tests

### Unit (18 new, in `test-final-phase.js`)

| Area | Checks |
|---|---|
| Session | guest start · session restore · credentials (D-3) · registration · sign-in landing and immediate write · remember me off across tabs (D-4) |
| Preparation | payment policy · provider settings · set at confirmation (idempotent) · tasks · document step |
| Payment | simulated payment (success, failure, retry, no duplicate, unknown price) · cancel and reschedule (no refund, no second payment) |
| Readiness | states and the online-join gate |
| Notifications | preparation, readiness, reminder and payment items |
| UI wiring | D-1 component identity; join checked against readiness; payment simulation labelled, no card fields |
| Accessibility and Arabic | checkbox/radio focus outline; Arabic face in the mono stack |

### End-to-end scenarios A–K (headless, real UI)

Every step goes through the visible interface: sign-in through the form, clicks and typing. There are **no localStorage or sessionStorage writes** and no calls into the application. Each group runs in a fresh browser context.

| Scenario | What it proves | Result |
|---|---|---|
| A | In-person visit, pay at the facility: confirmed → instructions acknowledged → ready → check-in → completed | 10 / 10 |
| B | Online consultation with required advance payment: join blocked → details and form → document → simulated payment → ready → join → consent → doctor ends | 14 / 14 |
| C | Lab test, price confirmed by the lab: lab desk → collection → results → four-eyes review → release → patient | 11 / 11 |
| D | Payment declined → attention → retry (double click) → exactly one success | 6 / 6 |
| E | Provider admin turns everything off → "Ready · nothing to prepare"; a visit confirmed earlier keeps its steps | 9 / 9 |
| F | Shared document: treating doctor opens it; front desk sees a count; provider admin sees metadata | 6 / 6 |
| G | Authentication and session (20 checks) | 20 / 20 |
| H | Reschedule and cancel with preparation and payment: nothing paid twice; no automatic refund | 9 / 9 |
| I | Consultation demo controls at human pace (D-1) | 4 / 4 |
| J | Tenant and resource isolation, and who sees payment data | 9 / 9 |
| K | Care-relationship boundary through a real doctor login (replaces two forged-identity fixtures) | 8 / 8 |

## 4. Differences from the baseline, explained

### 4.1 Expected failures: obsolete forged-identity fixtures (suites unchanged)

| Check | Why it fails now | Where the rule is still verified |
|---|---|---|
| Phase 2B.2 · 7/21 "another doctor of the same provider does not see the visit" | The suite writes a doctor user with another `staffId` into localStorage. The hardened restore re-resolves the session from the account (D-2), so the forged `staffId` is ignored and the "other doctor" is the real demo doctor | E2E K (the visit of another pr1 doctor, APT-20471 for d3, is not on Dr. Salma's schedule or patient list; charts and reports of unrelated patients are refused); unit chart-context checks in `test-suite.js` |
| Phase 2B Final · B2 "a doctor without a care relationship cannot open the AI note or the lab result" | The suite injects an invented account (`other-doc@…`) into localStorage. That account does not exist, so the session is dropped and the doctor pages redirect to sign-in. The check then times out waiting for `<main>`. Probe that repeats the fixture's injection on the final snapshot: `evidence/b2-probe/` (both doctor pages → `/login`, stored user cleared) | E2E K; unit tamper checks (`test-final-phase.js`: tampered patient or organisation and role escalation are not trusted) |

Both suites were left exactly as they were. Making them pass would mean re-enabling identity forgery, which the brief's D-2/D-3 requirements forbid.

### 4.2 Outdated expectations, corrected minimally (diffs in `evidence/suite-corrections/`)

| Check | Outdated expectation | Correction | Original intent kept |
|---|---|---|---|
| Phase 3B · H1 | "Sign in to book" link is exactly `/login` | Link must be `home-result-book` to `/patient/providers/…` with the text "Sign in to book" | The test still clicks it, lands on `/login`, and the guest is not signed in |
| Phase 4 · S1 | Same selector | Same correction | Every result offers booking through sign-in |
| Supplementary acceptance checks · X7, X8, X12–X15 (platform admin part) | The platform sign-in form started pre-filled with the operator account | In a new copy, `acceptance_extra_final.py`, pick the platform operator's demo card first (the original script is kept unchanged as Phase 4 evidence). Attempt 1 without the correction: 11/16, all 5 failures at the platform sign-in (`artifacts/final-acceptance-testing/final-phase/evidence/supplementary-attempt1/`) | Each check is unchanged after sign-in. X8 is now refused for the stated reason ("can’t open the platform console") instead of for an empty password |
| Original visual-QA E2E · "Sign-in validates e-mail and shows the ST-09-error banner" | The password field was pre-filled with the demo password | Type a non-demo password before submitting the unknown e-mail | The ST-09 banner for an unknown account is unchanged |

### 4.3 Earlier final-phase runs (kept as evidence)

| Run | Snapshot | Result | What happened |
|---|---|---|---|
| 1 | First freeze | 2A 16/0 · 2B.1 16/4 · 2B.2 21/1 · 2B-F 30/1 · 3B 19/1 · P4 16/1 · original 19/1 | 2B.1: the lab-request "Fee" row wording had changed, which cascaded into 3 later checks. The original wording was restored in the source. 3B H1, P4 S1 and original ST-09 led to the corrections in §4.2 (`evidence/suites-run1-first-freeze/`) |
| 2 | Second freeze | 2A 16/0 · 2B.1 20/0 · 2B.2 21/1 · 2B-F 30/1, then stopped | Stopped on purpose because the Arabic font fix (AR-1) followed (`evidence/suites-run2-partial/`) |
| 3 | **Final freeze** | See §1 | The original visual-QA suite ran twice in run 3. Attempt 1 (19/1) used my first correction, which found the password field by its label. The label wraps the show/hide button, so the field's accessible name is "Password Show password" and the exact-label lookup found nothing. The correction was changed to select `input[autocomplete="current-password"]`. Attempt 2 passed 20/0 with no app change. Both logs are in `evidence/suites-final/original/` |

## 5. Code-quality checks (final snapshot)

| Check | Result |
|---|---|
| Components declared inside components and rendered as elements (`evidence/nested_components.mjs`) | 0 (baseline 3) |
| Undeclared identifiers (`evidence/undef_check.mjs`) | 0 in 93 files |
| `!important` | 26 (baseline 26) |
| Line endings | Edited files match the baseline (CRLF/LF) |
| Build | Entry JS 447.21 kB (gzip 141.81) vs 419.17 kB (132.30); CSS 168.89 kB (32.29) vs 168.48 kB (32.24) |
| Console | No unexpected page or console errors in any final run (Phase 2A deliberately triggers 16 in its error-boundary test) |

## 6. Evidence

| What | Where |
|---|---|
| Unit output | `evidence/code-quality/unit-final.txt` |
| Suite logs and JSON reports, run 3 | `evidence/suites-final/` |
| E2E A–K | `evidence/e2e-final/e2e_final.json`, `run.log`, `shots/` |
| Visual QA | `evidence/visual-qa/` (JSON, log, 100 screenshots) |
| Baseline reproduction | `evidence/baseline/` |
| Forged-identity probe (Phase 2B Final B2) | `evidence/b2-probe/` |
| Acceptance walkthrough, supplementary checks, video | `artifacts/final-acceptance-testing/final-phase/` |

## 7. Limitations

- Only Chromium was tested. No Firefox, WebKit or real devices.
- No real screen reader and no forced-colours mode.
- Every test runs against browser storage on one machine. Concurrency, tenant isolation and security are verified as UI behaviour only.
