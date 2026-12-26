# MedMind frontend · Documentation index

These documents describe the frozen MedMind frontend: version of **2026-12-25 20:13:04 UTC**, 122 files, `final-phase/session-patch/FROZEN_MANIFEST.sha256`. They were written in the development workspace and are copied here unchanged, except for the two new documents marked "new".

## 1. Status of each document

**Authoritative for the frozen version.** Where any other document differs, these two win.

| Document | What it is |
|---|---|
| [`final-phase/session-patch/FRONTEND_FREEZE_RECOMMENDATION.md`](final-phase/session-patch/FRONTEND_FREEZE_RECOMMENDATION.md) | The final freeze recommendation: criteria, evidence, remaining limitations and deliverables |
| [`final-phase/session-patch/SESSION_STABILITY_PATCH_REPORT.md`](final-phase/session-patch/SESSION_STABILITY_PATCH_REPORT.md) | The last change made to the frontend: the cross-tab session defect (root cause, fix, verification), the daily demo reset, and the final regression results (§6.3) |
| [`final-phase/session-patch/FROZEN_MANIFEST.sha256`](final-phase/session-patch/FROZEN_MANIFEST.sha256), [`FROZEN_AT.txt`](final-phase/session-patch/FROZEN_AT.txt) | SHA-256 of each of the 122 files, and the freeze time |

**Current.** These describe the frozen version together with the session-patch report above.
- They were written for the previous freeze (17:55:59 UTC). The session patch then changed 5 files, listed in the freeze recommendation.
- Where these reports describe browser persistence, such as the "second-tab rule (D-4)" of `demoStore.js`, the session-patch report supersedes them.
- Their test numbers are those of the previous freeze. The final numbers are in `../Testing/FINAL_REGRESSION_TEST_REPORT.md`.

| Document | What it is |
|---|---|
| [`final-phase/FINAL_IMPLEMENTATION_REPORT.md`](final-phase/FINAL_IMPLEMENTATION_REPORT.md) | Final implementation report: work packages, files, decisions, remaining limitations |
| [`final-phase/FINAL_ARCHITECTURE_AND_CODE_QUALITY_REPORT.md`](final-phase/FINAL_ARCHITECTURE_AND_CODE_QUALITY_REPORT.md) | Architecture diagram, data model, defect root causes, code review, technical debt, bundle sizes, integration seams |
| [`final-phase/FINAL_REQUIREMENTS_TRACEABILITY.md`](final-phase/FINAL_REQUIREMENTS_TRACEABILITY.md) | SRS and GP requirements traced to implementation and tests; open decisions |
| [`final-phase/FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md`](final-phase/FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md) | Backend and AI handover: mock operations, server-side checks, shared state, role visibility, AI integration points |
| [`final-phase/FINAL_VISUAL_QA_REPORT.md`](final-phase/FINAL_VISUAL_QA_REPORT.md) | Responsive, Arabic and accessibility QA (558 checks at 7 widths in both languages) |
| [`OPEN_DECISIONS_AND_LIMITATIONS.md`](OPEN_DECISIONS_AND_LIMITATIONS.md) (**new**) | Every open team decision and known limitation in one place, each with its source |

**Kept for reference. Parts are superseded.**

| Document | Superseded part | Still useful for |
|---|---|---|
| [`final-phase/FRONTEND_FREEZE_REPORT.md`](final-phase/FRONTEND_FREEZE_REPORT.md) | The recommendation and the numbers (previous freeze: 130 unit checks, E2E A–K 107) | The 18 criteria of the final phase; "What is and is not frozen"; "Decisions the team must make" |
| [`final-phase/FINAL_TEST_REPORT.md`](final-phase/FINAL_TEST_REPORT.md) | The numbers (previous freeze) | What each new test covers; why two older suite checks fail by design; the minimal suite corrections. Final numbers: `../Testing/FINAL_REGRESSION_TEST_REPORT.md` |

**Supporting reference from earlier phases.** These are kept at the same relative place, so links from the final reports work. Where they differ from the final-phase documents, the final-phase documents apply.

| Folder | Documents |
|---|---|
| [`phase-2a/`](phase-2a/) | Backend integration notes: assistant, escalation, mock services |
| [`phase-2b1/`](phase-2b1/) | Backend integration notes; patient journey |
| [`phase-2b2/`](phase-2b2/) | Backend integration notes; cross-role journeys: patient, front desk, doctor |
| [`phase-2b-final/`](phase-2b-final/) | Backend integration notes; permissions matrix. The source of truth for permissions is `medmind-frontend/src/data/permissionMatrix.js` |
| [`phase-3a/`](phase-3a/) | Unified creative direction; motion and interaction specification |
| [`phase-3b/`](phase-3b/) | Backend integration notes; design system report ("Living Light, evolved"). The source of truth for the design system is `medmind-frontend/src/styles/` |

## 2. Suggested reading order

1. `../START_HERE.md`: run the app and meet the roles.
2. `final-phase/session-patch/FRONTEND_FREEZE_RECOMMENDATION.md`: what was approved and why.
3. `final-phase/FINAL_ARCHITECTURE_AND_CODE_QUALITY_REPORT.md`: how the code is organised.
4. `final-phase/FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md`, then the `phase-*/` backend notes: what the backend and AI phase must replace and enforce.
5. `OPEN_DECISIONS_AND_LIMITATIONS.md`: what is still open.
6. `../Testing/README.md`: how to re-run the tests.

## 3. Where the paths in the reports are in this package

The reports quote paths of the development workspace. They map as follows.

| Path written in the reports | In this package |
|---|---|
| `frontend/medmind-frontend-v4/medmind-frontend/` | `medmind-frontend/` |
| `docs/product-experience-implementation/final-phase/*.md` | `Documentation/final-phase/` |
| `docs/product-experience-implementation/final-phase/session-patch/*.md`, manifest | `Documentation/final-phase/session-patch/` |
| `…/final-phase/session-patch/evidence/` (reproduction, negative controls, source diff, full regression, X1–X17) | `Testing/session-stability/evidence/` |
| `…/final-phase/evidence/arabic/`, `code-quality/`, `suite-corrections/`, `b2-probe/` | `Testing/final-phase-evidence/` (same sub-folder names) |
| `…/final-phase/evidence/baseline/repro.json` and its screenshots | `Testing/final-phase-evidence/baseline/` |
| `…/final-phase/evidence/visual-qa/` (`visual_qa.json`, log) | `Testing/final-phase-evidence/visual-qa/`. The screenshots of the same 100 views, captured on the **final** version, are in `Testing/visual-evidence/visual-qa-final-version/shots/` |
| `…/final-phase/evidence/*.py`, `*.mjs` (test tools) | `Testing/scripts/docs/product-experience-implementation/final-phase/evidence/` |
| `…/phase-xx/evidence/phaseXX_e2e.py` (earlier browser suites) | `Testing/scripts/docs/product-experience-implementation/phase-xx/evidence/` |
| `artifacts/final-acceptance-testing/session-patch/` | `Testing/acceptance/`. The video is at the package root |
| `artifacts/final-acceptance-testing/scripts/` | `Testing/scripts/artifacts/final-acceptance-testing/scripts/` |
| `artifacts/final-acceptance-testing/evidence/synthetic_sample_report.pdf` | `Testing/scripts/artifacts/final-acceptance-testing/evidence/` |
| `artifacts/visual-qa/tools/e2e.py` | `Testing/scripts/artifacts/visual-qa/tools/e2e.py` (delivery copy; see `Testing/README.md` §5) |
| `docs/product-experience-implementation/phase-xx/*.md` | `Documentation/phase-xx/` (the documents listed above) |
| `artifacts/backup/…tar.gz`, review ZIPs | Not included. `medmind-frontend/` is the extracted approved archive |

## 4. Not included, and why

| Item | Reason |
|---|---|
| Earlier frozen versions, backups, the previous acceptance run and its 5-minute video, the Phase 4 acceptance run | Superseded history. The previous freeze is described in `final-phase/FRONTEND_FREEZE_REPORT.md` |
| `…/final-phase/evidence/e2e-final/`, `suites-final/`, `suites-run1-first-freeze/`, `suites-run2-partial/`, `baseline/suites/` (65 MB) | Test runs on earlier versions. The final run on the frozen version is in `Testing/session-stability/evidence/regression/` |
| `…/final-phase/evidence/FROZEN_MANIFEST.sha256` | The previous freeze's manifest. The current one is in `final-phase/session-patch/` |
| Screenshots of the previous freeze's visual-QA run | Replaced by the same 100 views from the final version (see §3) |
| Phase 1 product-experience audit; Phase 2A–4 implementation, test and visual-QA reports; Phase 3A concept gallery | Historical phase records. The final-phase documents supersede them. One audit document and the Phase 2B Final cross-role journeys contain the demo password as a literal, so they are not distributed here |
| Official SRS, GP report, original Developer Handoff | Official project sources the team already holds. Not modified or copied |
| The review package's own `INDEX.md` | Replaced by this index and `../Testing/README.md`. Every other file of the approved review package is in this package (see `../Testing/FINAL_REGRESSION_TEST_REPORT.md` §4) |
