# Clean-package verification of this delivery

**What was verified.**
- A candidate ZIP of this delivery folder, built before this `package-verification/` folder and the final wording of a few documents were added (see §3).
- It was extracted into a new, empty folder on a Windows 11 machine, outside the development workspace. No `node_modules` and no `package.json` were present in any parent folder, so nothing could resolve outside the package.
- Everything below ran from that extracted copy.

**When:** 26 December 2026, a Saturday in local time (UTC+2). **Tools:** Node 22.14.0, npm 10.9.2, Python 3.13.3, Playwright 1.65.3 (Chromium).

## 1. Steps and results

| # | Step | Result | Files |
|---|---|---|---|
| 1 | Structure and manifest | The extracted ZIP was identical to the delivery folder (465 files, compared by SHA-256). In `medmind-frontend/`, all 122 files matched `FROZEN_MANIFEST.sha256`, with no extra or missing file. The manifest is the approved one, and the video's SHA-256 equals the approved video | `structure-and-manifest.txt` |
| 2 | `npm ci` | Exit 0; 67 packages installed from `package-lock.json`. npm's audit reports 5 known advisories (§2) | `npm-ci.log`, `npm-audit.json` |
| 3 | `npm test` | **133 / 133** checks passed | `npm-test.log` |
| 4 | `npm run build` | **OK**: 1,675 modules. Entry JS 448.05 kB (gzip 142.15 kB) and CSS 168.89 kB (gzip 32.29 kB), the same sizes as the freeze build. All 10 self-hosted WOFF2 fonts bundled. After `npm ci` and the build, the 122 source files still matched the manifest | `npm-build.log` |
| 5 | Static code checks | 0 undeclared identifiers and 0 components defined inside components (93 files), the same as at the freeze | `undef_check.txt`, `nested_components.txt` |
| 6 | Servers from the extracted copy | `npm run dev -- --port 5191 --strictPort` and `npm run preview -- --port 5192 --strictPort`. Both processes ran Vite from the extracted folder's own `node_modules`, listening on localhost only | `dev-server.log`, `preview-server.log` |
| 7 | Browser smoke test (`smoke_package.py`, headless Chromium) | **15 / 15** (details below the table) | `browser-smoke.log`, `browser-smoke/` |
| 8 | Full browser regression (`run_browser_tests.py --suites all`, launched from the extracted `Testing/` folder against the extracted dev server) | All suites **as documented**, including the two by-design failures, except end-to-end A–L at **118 / 121** (see 9) | `browser-suites/`, `browser-suites.log` |
| 9 | Diagnosis of the 3 end-to-end differences | Caused by the calendar day, not the package (§1.1) | `e2e_final-date-diagnostic/` |
| 10 | Launcher final check | Two output-only changes were then made to `run_browser_tests.py`: UTF-8 logs, and an explanation line for the case in 9. The final launcher was run from the delivery folder: `original` 20/20, `e2e_final` 118/121 with the explanation printed, `repro` no defect | `launcher-final-check/` |
| 11 | Video | SHA-256 equals the approved file. 589.88 s (9 min 50 s), H.264 High, 1920 × 1080, yuv420p, 25 fps, no audio track. **All 14,747 frames decoded**. Contact sheets show the walkthrough throughout | `video-verify/`, `video-verify.log` |
| 12 | Independence from the development machine | No absolute or machine-specific path in the frontend source or the build. The launcher builds its temporary workspace from this package's own files | `structure-and-manifest.txt` |

**What the smoke test in step 7 covered.**
- The homepage, with design tokens and all four self-hosted font families loaded.
- A guest opening a protected page is sent to sign-in. After a demo-card sign-in, the app returns to the requested page, and a reload keeps the session.
- A patient booking request is listed under My appointments → Requests as Pending.
- The simulated assistant reply.
- Arabic switches to right-to-left with the Arabic font.
- Sign-out.
- The dashboards of the front desk (which shows the new request), doctor, laboratory, provider admin and platform admin.
- The 390 px phone layout with no horizontal overflow.
- The production build: render, fonts, a deep link, and sign-in.
- Over the whole run: 1,181 responses, with no failed request, no HTTP error, no console error and no page error.

**The smoke test's first attempt** scored 13/16. All three failures were errors in the smoke script, not in the application:
- P3 expected `/patient`, but the app correctly returned to the page the guest had requested.
- P4 looked for the new request on the Upcoming tab instead of Requests.
- B1 passed, then crashed while printing "→" to the Windows console.

The corrected script is the one included. The first attempt's output is in `browser-smoke-run1-script-errors/`.

### 1.1 End-to-end A–L: 118 / 121 on a Saturday, 121 / 121 on a Friday

**What failed.** The three differing checks are:
- `[A] A starts "required"`;
- `[B] … required payment still open (partial)`;
- `[C] lab: mandatory instructions first`.

**Why.** The script books these visits on the desk day: today if today is a clinic day, otherwise the next clinic day (Sunday to Thursday). It then expects the readiness label "required" or "partial". The application shows **"attention"** instead when an open visit with unfinished required steps is due within one day (`src/services/readiness.js`, `soon = visit date <= today + 1`). That rule is intended and covered by the unit tests.
- On Friday 25 December the desk day was Sunday, two days away, so the documented run recorded 121/121.
- On Saturday 26 December the desk day is Sunday, one day away, so the app rightly shows "attention".

**How this was confirmed** (`e2e_final-date-diagnostic/`):
- The unchanged script, run the same day against the original development copy (byte-identical source), gave the same 118/121 with the same three checks.
- The unchanged script, run against this package's extracted copy with only the browser's clock set to Friday 25 December 14:00 (`clock_shift_run.py`, a diagnostic wrapper, not a delivered test), gave **121/121**.

**What it means.**
- This is a date-sensitive expectation in the test, not a frontend defect and not a packaging problem. Neither the test nor the frontend was changed.
- Other weekdays (Sunday to Thursday) were not tried. On those days the desk day is today, so at least these three checks will show "attention" too.

## 2. Dependency audit (npm, at verification time)

These advisories concern the dependency versions locked in the frozen `package-lock.json`. They were not changed, because changing them would change the approved source. Severity is as reported by npm.

| Package (locked) | Severity | Advisories, in short | Affects | Fix offered by npm |
|---|---|---|---|---|
| `vite` 5.4.21 (with `esbuild` 0.21.5) | critical (vite), moderate (esbuild) | Dev-server issues: remote code execution when the dev server is exposed on the network, path-traversal and `server.fs` bypasses, `launch-editor` issues on Windows; esbuild dev server readable by other websites | The development server only. Not shipped in `dist/` | Vite 8 (major upgrade) |
| `react-router` / `react-router-dom` 6.30.6 | high (react-router), moderate (react-router-dom) | ReDoS in `matchPath`/`matchRoutes`; open-redirect variants; SSR-hydration issue (the app does not use SSR) | The shipped application (client routing) | React Router 7 (major upgrade) |
| `semver` 6.3.1 (build tooling) | moderate | ReDoS in range parsing | Build tooling only | Non-major update available |

**Until the team upgrades:** run the dev server on localhost only, which is Vite's default; do not add `--host`. Plan the Vite and React Router upgrades for the integration phase, and re-run all suites afterwards. Full report: `npm-audit.json`.

## 3. What changed between the verified candidate and the final ZIP

- **New:** this folder (`Testing/package-verification/`).
- **Documentation text only:**
  - the final wording of `START_HERE.md`, `Documentation/OPEN_DECISIONS_AND_LIMITATIONS.md`, `Testing/README.md` and `Testing/FINAL_REGRESSION_TEST_REPORT.md` (the results above, the dependency audit, the date note);
  - `Testing/run_browser_tests.py` (the two output-only changes, re-checked in step 10).
- **Unchanged:** `medmind-frontend/`, the video and every other file.
- The final ZIP was extracted and checked again (manifest, file comparison with this candidate, install, tests, build and a browser run). A ZIP cannot contain its own verification, so that last check is recorded outside the package.

## 4. Notes

- In these logs, local folder names were replaced by `<verification-dir>` and `<user-home>`. Three evidence files copied unchanged from the approved review package still show local paths of the development machine: `acceptance/evidence/logs/video-render.log`, `acceptance/evidence/video/video_info.json` and `session-stability/evidence/e2e-L-negative-control-pre-patch-build.txt`. These are records only; nothing depends on them.
- Per-suite screenshot folders of step 8 were not copied, to keep the package small. Failure screenshots were copied.
- The smoke test signs in with the sign-in page's demo cards and never types or prints the demo password.
