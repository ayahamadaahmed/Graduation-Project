# MedMind frontend · Testing

This folder holds:
- the test reports, raw results and evidence for the frozen frontend (2026-12-25 20:13:04 UTC, 122 files);
- the scripts you need to run every test again from this package.

## 1. Contents

| Path | Contents |
|---|---|
| `FINAL_REGRESSION_TEST_REPORT.md` | Final regression results on the frozen version, and the verification of this delivery package |
| `run_browser_tests.py` | Launcher that runs the browser suites from this package (see §3) |
| `acceptance/` | **Final acceptance test.** `FINAL_ACCEPTANCE_TEST_REPORT.md` covers the headed, recorded walkthrough (56/56) and the supplementary checks X1–X17 (17/17). `CHAPTERS.md` lists the video chapters. `evidence/` holds the live results, event log and screenshots, rehearsal, supplementary results and screenshots, logs, the video edit configuration, contact sheets and script diffs. The video is `../MedMind_Final_Workflow_Demo.mp4` |
| `session-stability/evidence/` | **Session-stability patch evidence**: two-tab reproduction before and after the fix (`repro-*.json`), the source diff, negative controls, and the full regression run on the frozen version (`regression/`: `summary.log`, each suite's `run.log` and JSON report, scenario L screenshots) with X1–X17 (`extra-X1-X17/`) |
| `final-phase-evidence/` | Evidence cited by the final-phase reports: Arabic sweep (`arabic/`), code-quality outputs (`code-quality/`), the minimal corrections of older suites (`suite-corrections/*.diff`), the forged-identity probe (`b2-probe/`), the defect reproduction on the pre-final baseline (`baseline/`), and the previous freeze's visual-QA result (`visual-qa/`) |
| `visual-evidence/visual-qa-final-version/shots/` | 100 screenshots from the final version's visual-QA run: key screens of every role, English and Arabic, 360 to 1440 px. They come from the run whose `visual_qa.json` is in `session-stability/evidence/regression/visual_qa/` (byte-identical) |
| `package-verification/` | Results of the clean verification of this delivery package: install, unit tests, build, browser smoke test and the launcher run |
| `scripts/` | Every runnable test script and fixture, at its original workspace-relative path (see §3) |

## 2. Results of record (frozen version)

| Test | Result | Raw results |
|---|---|---|
| Unit and source checks (`npm test`) | **133 / 133** | `package-verification/` (run from this package) |
| Phase 2A browser suite | **16 / 16** | `session-stability/evidence/regression/phase2a/` |
| Phase 2B.1 browser suite | **20 / 20** | `…/regression/phase2b1/` |
| Phase 2B.2 browser suite | **21 / 22**. Check 7/21 fails by design | `…/regression/phase2b2/` |
| Phase 2B Final browser suite | **30 / 31**. Check B2 fails by design | `…/regression/phase2bfinal/` |
| Phase 3B browser suite | **20 / 20** | `…/regression/phase3b/` |
| Phase 4 browser suite | **17 / 17** | `…/regression/phase4/` |
| Original visual-QA smoke test | **20 / 20** | `…/regression/original/` |
| Final-phase end-to-end scenarios A–L | **121 / 121**, recorded on a Friday. On a Saturday, 3 date-sensitive checks report "attention" by design (§3.2) | `…/regression/e2e_final/` |
| Visual QA (English and Arabic, 7 widths) | **558 / 558** | `…/regression/visual_qa/` |
| Supplementary acceptance checks X1–X17 | **17 / 17** | `session-stability/evidence/extra-X1-X17/`, `acceptance/evidence/supplementary/` |
| Headed, recorded walkthrough | **56 / 56** | `acceptance/evidence/live/` |
| Production build | OK | `package-verification/` |

**The two by-design failures.**
- They inject a forged doctor identity into `localStorage`, which the hardened session restore correctly refuses.
- The same rules pass through a real doctor sign-in in end-to-end scenario K (8 checks).
- The suites were not changed.
- Details: `../Documentation/final-phase/FINAL_TEST_REPORT.md` §4.1.

No test was weakened or skipped.

## 3. Running the tests

### 3.1 Unit and source checks (Node only)

```bash
cd ../medmind-frontend
npm ci
npm test        # node test-suite.js → expects 133 passed, 0 failed
```

### 3.2 Browser suites (Python and Playwright)

The browser suites drive the real interface in Chromium. They sign in through the form, click and type, and read results from the screen. Some older suites also import `/src/...` modules through the Vite dev server to read sample data. So run them against `npm run dev`, not `npm run preview`.

**One-time setup:**

```bash
python -m pip install playwright        # verified with Playwright 1.65.3 on Python 3.13.3
python -m playwright install chromium
```

**Terminal 1**, the frontend under test:

```bash
cd ../medmind-frontend
npm run dev -- --port 5175 --strictPort
```

**Terminal 2**, from this `Testing/` folder:

```bash
python run_browser_tests.py --out ./results                    # every suite (about 30 minutes)
python run_browser_tests.py --out ./results --suites e2e_final,extra,repro
python run_browser_tests.py --out ./results --base http://localhost:5180   # another server address
```

**Why a launcher.**
- The scripts are kept as they ran during development. They find the frontend source relative to their own folder, using the development workspace layout (`<root>/frontend/medmind-frontend-v4/medmind-frontend/src`). Several scripts read the demo password from `src/data/mockAdmin.js` this way, at run time.
- The launcher copies `scripts/` and `../medmind-frontend/src` into a temporary folder with that layout and runs the suites there. It then writes each suite's `run.log` and report to `--out/<suite>/`, plus `summary.log` and `summary.json`. Finally it deletes the temporary folder.
- It compares every result with the documented result in §2 and exits with 0 only if all match.
- Nothing is written into this package.

**Suite names:**

| Name | What it covers |
|---|---|
| `phase2a`, `phase2b1`, `phase2b2`, `phase2bfinal`, `phase3b`, `phase4` | The earlier phase suites |
| `original` | The original visual-QA smoke test |
| `e2e_final` | Scenarios A–L |
| `visual_qa` | Visual QA |
| `extra` | X1–X17 |
| `repro` | The two-tab reproduction; it passes when no scenario reports `DEFECT` |
| `arabic` | The Arabic sweep report. Informational only, not part of `all` |

**Good to know:**
- Each suite starts its own Chromium with fresh profiles, so the sample data is fresh. Your own browser session does not matter.
- **The day you run on matters for three checks.** The sample data is anchored to today's date, and the clinic works Sunday to Thursday.
  - `e2e_final` books scenarios A–C on the desk day: today if today is a clinic day, otherwise the next clinic day. It then expects the readiness labels "required" or "partial".
  - The app deliberately shows "attention" for an open visit with unfinished steps that is due within one day (`src/services/readiness.js`).
  - So these three checks pass only when the desk day is two days away, which happens on Fridays:

    | Day of the run | `e2e_final` result | Source |
    |---|---|---|
    | Friday 25 December (the results of record) | 121/121 | the final regression run |
    | Saturday 26 December | 118/121; only those three checks report "attention" | this package's verification |
    | Saturday 26 December, browser clock set to Friday | 121/121 | this package's verification |

  - The launcher recognises this case and prints an explanation next to its verdict. Sunday to Thursday were not tried.
  - Every other suite gave its documented result on the Saturday too.
  - Details: `package-verification/README.md` §1.1.
- A run that differs from the documented result is reported as `DIFFERS FROM DOCUMENTED RESULT`. The failing step and its screenshot are in that suite's output folder.

### 3.3 Headed walkthrough and the video (run by hand)

`walkthrough_final_v2.py` is the recorded acceptance walkthrough. It runs headed, at presentation pace (about 20 minutes), and leaves the browser open at the end until you close the window, so it is not part of the launcher.

```bash
python run_browser_tests.py --make-mirror ../mm-test-workspace          # a persistent copy with the right layout
cd ../mm-test-workspace/artifacts/final-acceptance-testing/scripts
MM_BASE=http://localhost:5175 python walkthrough_final_v2.py ../../../run-live          # headed, recorded
MM_BASE=http://localhost:5175 python walkthrough_final_v2.py ../../../run-rehearse --rehearse   # headless, fast, no frames
```

**Video tools.** First install them with `python -m pip install av pillow`.

| Script | What it does |
|---|---|
| `make_video_v2.py <run_dir> <work_dir> <out.mp4> <edit_config.json> <extra_results.json>` | Edits a recorded run into the 1920 × 1080 H.264 video. The configuration used for the delivered video is `acceptance/evidence/video/edit_config.json` |
| `verify_video.py <mp4> <out_dir>` | Decodes every frame and writes `video_info.json` and contact sheets |

In PowerShell, set the server address with `$env:MM_BASE = "http://localhost:5175"` instead of the `MM_BASE=...` prefix.

### 3.4 Static code checks (Node, after `npm ci`)

```bash
node scripts/docs/product-experience-implementation/final-phase/evidence/undef_check.mjs ../medmind-frontend
node scripts/docs/product-experience-implementation/final-phase/evidence/nested_components.mjs ../medmind-frontend
```

They use the Babel parser that `@vitejs/plugin-react` already installs; no extra dependency is needed. At the freeze they reported **0** undeclared identifiers and **0** components defined inside components.

## 4. Fixtures

- `scripts/artifacts/final-acceptance-testing/evidence/synthetic_sample_report.pdf`: the upload used by the walkthrough and the end-to-end scenarios. It is marked "SYNTHETIC SAMPLE — NOT A REAL MEDICAL REPORT".
- The Phase 2B Final suite builds its own minimal PDF in memory.
- All other test data comes from the frontend's own sample data (`medmind-frontend/src/data/`).

## 5. Delivery copies of two scripts (the only differences from the development scripts)

In the development workspace, two older scripts held the shared demo password as a literal. This package does not distribute the password outside `medmind-frontend/`. Their delivery copies therefore read it from `src/data/mockAdmin.js` at run time, the same way `e2e_final.py` and `visual_qa.py` already did. Nothing else changed.

**`scripts/artifacts/visual-qa/tools/e2e.py`** (the original visual-QA smoke test)
- Change: 3 lines added after `BASE = …` define `DEMO_PW`. Two `.fill('<password>')` calls became `.fill(DEMO_PW)`.
- Original SHA-256: `020aed71f73a4e04af05038663459f79b45506f23fadb7cf98a17a87810f9f30`
- Delivery copy SHA-256: `7291d703d9fb37bd384d8968834a8a2b8cfda9e03a55bdde32903e87172191af`

**`scripts/docs/product-experience-implementation/phase-2b-final/evidence/phase2bfinal_e2e.py`**
- Change: the same 3 lines added after `BASE = …`. The default argument `ui_login(pg, email, password='<password>')` became `password=DEMO_PW`.
- Original SHA-256: `85a128ff54fa32e3fb2fc961913199c738023541a346aaa2c23b52a3c3eba141`
- Delivery copy SHA-256: `cdac38618b170cf64a5126e0ef9ad8e65e5acb5fcb2cede0cb641a431c14a9f4`

Reversing the edit reproduces each original byte for byte; this was checked when the package was built. Both copies were run from this package during its verification (`FINAL_REGRESSION_TEST_REPORT.md` §5). Every other file in `scripts/` is byte-identical to the development version that produced the results of record.

`acceptance/evidence/script-diffs/` and `final-phase-evidence/suite-corrections/` record the changes made to test scripts during development, as documented in the reports.
