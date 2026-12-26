# MedMind frontend · Final regression test report

**Version:** the frozen frontend of 2026-12-25 20:13:04 UTC (122 files, `../Documentation/final-phase/session-patch/FROZEN_MANIFEST.sha256`).

**About this report.** It brings together results already recorded in the session-stability patch report (§6.3) and its raw logs. Nothing in §1–§4 was re-measured. §5 adds the verification of this delivery package, which was run from the extracted ZIP.

## 1. Final regression run (frozen version)

**How it was run**
- Date: 2026-12-25 (Friday).
- Target: the frozen copy of the patched source, served by a Vite dev server.
- Exception: X1–X17 ran against the production build of the same copy.

**Raw results**
- Summary: `session-stability/evidence/regression/summary.log`.
- Per suite: `run.log` plus a JSON report in the same folder.

| Suite | Final result | Previous freeze (17:55:59 UTC) | Note |
|---|---|---|---|
| Unit (`test-final-phase.js` via `npm test`) | **133 / 133** | 130 / 130 | 3 new session tests; 1 expectation updated (patch report §6.1) |
| Phase 2A browser suite | **16 / 16** | 16 / 16 | The suite's console report: 16 total, 0 unexpected |
| Phase 2B.1 browser suite | **20 / 20** | 20 / 20 | |
| Phase 2B.2 browser suite | **21 / 22** | 21 / 22 | Check 7/21 fails by design (forged identity; see §2) |
| Phase 2B Final browser suite | **30 / 31** | 30 / 31 | Check B2 fails by design (same reason) |
| Phase 3B browser suite | **20 / 20** | 20 / 20 | |
| Phase 4 browser suite | **17 / 17** | 17 / 17 | |
| Original visual-QA smoke test | **20 / 20** | 20 / 20 | Run from a copy, so the historical folder was not overwritten |
| Final-phase end-to-end scenarios A–L | **121 / 121** | 107 / 107 (A–K) | +14 checks in the new scenario L (two tabs). Recorded on a Friday; three readiness checks depend on the weekday (§5) |
| Visual QA (EN/AR, 360–1440 px) | **558 / 558** | 558 / 558 | Screenshots: `visual-evidence/visual-qa-final-version/shots/` |
| Supplementary acceptance X1–X17 | **17 / 17** | 16 / 16 | +X17 (two-tab sign-out) |
| Headed walkthrough (recorded) | **56 / 56** | 56 / 56 | One live run of 1,222 s, the source of the video; `acceptance/FINAL_ACCEPTANCE_TEST_REPORT.md` |
| Production build | **OK** | OK | Entry JS 448.05 kB (gzip 142.15 kB), CSS 168.89 kB, unchanged |
| Static checks | **0 / 0** | 0 / 0 | Undeclared identifiers: 0 (93 files). Components defined inside components: 0 |

No test was weakened, skipped or removed.

## 2. The two by-design failures

- **What fails.** Phase 2B.2 check 7/21 and Phase 2B Final check B2. Both write a forged doctor identity into `localStorage` and expect the application to accept it. Since the final phase's session hardening (D-2/D-3), the application re-resolves a stored session against the accounts and refuses the forgery, which is the correct behaviour.
- **What covers the rule.** The rule those checks protect, a doctor seeing only their own patients, passes through a real doctor sign-in in end-to-end scenario K (8 checks).
- **Evidence:** `final-phase-evidence/b2-probe/`; `../Documentation/final-phase/FINAL_TEST_REPORT.md` §4.1.
- **History.** Both failures were already documented at the previous freeze. The suites were not edited to hide them.

## 3. Session-stability verification

| Evidence | Result |
|---|---|
| Two-tab reproduction before the fix (`session-stability/evidence/repro-before-fix.json`) | S1 sign-out resurrection, S2 newer session overwritten and S3 stale records overwritten: **defect in all three** |
| The same reproduction after the fix (`repro-after-fix.json`) | **No defect** in S1–S3 |
| Unit negative control (`unit-negative-control-pre-patch-code.txt`) | The new tests run on the code before the patch: 4 failed, 129 passed. The tests detect the defect |
| Scenario L negative control (`e2e-L-negative-control-pre-patch-build.txt`) | On the pre-patch build: 2 checks passed, then it failed waiting for the second tab to follow the first |
| Source change (`session-patch-source.diff`) | 5 files: `demoStore.js`, `DemoContext.jsx`, `PortalLayout.jsx`, `Auth.jsx`, `test-final-phase.js` |

## 4. Correspondence with the approved review package

All 188 files of the approved review package `medmind-session-patch-review-20261225-2328.zip` were compared by SHA-256 with the files of this delivery. **187 are present byte-identical.** The one missing is the review package's own `INDEX.md`; `../Documentation/README.md` and this folder's `README.md` replace it. Its paths pointed into the development workspace.

## 5. Verification of this delivery package

**How.** A candidate ZIP of this package was extracted into a new, empty folder outside the development workspace, and everything ran from that copy on Saturday 26 December 2026. Full details and files: `package-verification/README.md`.

| Check | Result |
|---|---|
| Structure | The extracted ZIP equals the delivery folder (465 files, compared by SHA-256) |
| Manifest | 122 / 122 source files match `FROZEN_MANIFEST.sha256`; no extra or missing file. Still matching after `npm ci` and the build |
| `npm ci` | OK (67 packages from the lockfile). npm's audit lists 5 advisories in locked versions (Vite/esbuild dev server; React Router; semver); see `package-verification/README.md` §2 |
| `npm test` | **133 / 133** |
| `npm run build` | **OK**; entry JS 448.05 kB (gzip 142.15 kB) and CSS 168.89 kB, identical to the freeze build |
| Static checks | 0 undeclared identifiers; 0 nested components |
| Browser smoke test (dev server and production preview of the extracted copy) | **15 / 15** (details below the table) |
| Full browser regression from the extracted package (launcher) | Every suite as documented: Phase 2A 16/16, 2B.1 20/20, 2B.2 21/22 (by design), 2B Final 30/31 (by design), 3B 20/20, Phase 4 17/17, original smoke 20/20, visual QA 558/558, X1–X17 17/17, two-tab reproduction: no defect. **Exception:** end-to-end A–L gave **118 / 121** |
| End-to-end A–L, explained | The 3 checks expect "required"/"partial" for a visit on the desk day. On a Saturday that day is tomorrow, and the app correctly shows "attention" for an open visit due within one day. The same script on the same day against the original development copy gave the same 118/121. With the browser clock set to Friday 25 December, the extracted package gave **121 / 121**. This is a date-sensitive test expectation, not a frontend or packaging defect. Nothing was changed (`package-verification/README.md` §1.1) |
| Video | SHA-256 equals the approved file. 589.88 s (9 min 50 s), H.264, 1920 × 1080, 25 fps. All 14,747 frames decoded |
| Independence | No absolute or machine-specific paths in the source or the build. No parent `node_modules`. Servers ran from the extracted folder |

**What the browser smoke test covered.**
- Styles and all four self-hosted font families loaded.
- Guest redirect, then a demo-card sign-in that returns to the requested page; reload keeps the session; sign-out.
- A patient booking request shown as Pending, and the front desk sees it.
- The simulated assistant reply.
- Arabic right-to-left.
- The dashboards of all six roles.
- The 390 px phone layout.
- The production build with a deep link.
- No failed request, HTTP error, console error or page error.

## 6. Limitations of the testing

- Only Chromium was tested. Firefox, Safari/WebKit and real phones were not; phone layouts were emulated.
- No real screen reader and no forced-colours mode were used.
- Two tabs saving at exactly the same moment still resolve as last writer wins for records. A backend replaces this.
- The browser suites test interface behaviour on sample data in one browser. They are not evidence of security, tenant isolation or production readiness.
- **Weekday.** Three checks in `e2e_final.py` (A, B and C readiness labels) pass only when the desk day is two days away, which happens on Fridays. They were verified on a Friday and, with a clock shift, on a Saturday. Sunday to Thursday were not tried. A future revision of the test could expect "attention" when the visit is due within one day.
- **Dependencies.** The locked dependencies carry known npm advisories: Vite/esbuild for the dev server, React Router for the client, and semver for tooling. Upgrading them is a task for the integration phase, followed by a full re-run of these suites.
