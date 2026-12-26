# MedMind frontend · Open decisions and known limitations

**Applies to:** the frozen frontend of 2026-12-25 20:13:04 UTC (122 files).

This document collects every open team decision and known limitation recorded in the final reports, each with its source. It adds no new decisions and changes none. Paths are relative to `Documentation/` unless stated otherwise.

## 1. Decisions the team must make

None of these is a frontend defect. The prototype either offers a configurable default or deliberately does not invent a policy.

| # | Decision | What the prototype does now | Source |
|---|---|---|---|
| 1 | Does V1 include any advance payment? GP §3.3.3 lists paying session fees. The SRS has no functional requirement for it, and handoff decision DEC-15 excludes payments (audit item C-04) | Per-provider setting; the default is pay at the facility. The payment is a labelled simulation and collects no card data | `final-phase/FRONTEND_FREEZE_REPORT.md` ("Decisions the team must make" 1); `final-phase/FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md` §6; `final-phase/FINAL_REQUIREMENTS_TRACEABILITY.md` §5 |
| 2 | Refund and no-show policy for advance payments | Shows "No automatic refund — contact the provider" | Same sources, item 2 |
| 3 | Patient-context preparation rules (GP §3.3.3) | Not modelled; needs clinical policy. Preparation steps come from provider and visit-type settings only | Same sources, item 3 |
| 4 | Notification channels (SMS, WhatsApp, e-mail) and delivery states (FR-17) | In-app notifications only, labelled as not sent | Same sources, item 4 |
| 5 | Registration and account verification policy (C-08) | Demo self-registration kept (an approved earlier decision) | Freeze report item 5; handover §6 item 5 |
| 6 | Production authentication | The demo credential check is not security. The backend must own identity, sessions and tenancy | `final-phase/FINAL_REQUIREMENTS_TRACEABILITY.md` §5 item 5 |

The session-stability patch did not touch these decisions (`final-phase/session-patch/FRONTEND_FREEZE_RECOMMENDATION.md`, "Remaining limitations").

## 2. Simulated by design (labelled in the interface)

| Capability | Prototype behaviour | Source |
|---|---|---|
| Assistant replies | Mock reply engine on sample data | Acceptance report §5 (`../Testing/acceptance/FINAL_ACCEPTANCE_TEST_REPORT.md`) |
| AI documentation drafts | Simulated drafts; the doctor approves | Acceptance report §5; `phase-2a/` notes §4 |
| Video consultation | Simulated room, consent flow and connection problems. No media is captured | Acceptance report §5; `phase-3b/` notes |
| Advance payment | Simulated success or decline; references start with `SIM-`; no card data | Acceptance report §5; handover §2 |
| Notification delivery | In-app only; "not sent" | Acceptance report §5; handover §1 |
| Authentication, sessions, tenant isolation | Run in the browser on sample accounts. Not a security boundary | Handover §8; `final-phase/FRONTEND_FREEZE_REPORT.md` ("What is and is not frozen") |

## 3. Data and persistence limitations

| Limitation | Detail | Source |
|---|---|---|
| Daily demo-data reset | The sample data is anchored to today's date. On the first page load of a new calendar day (local time), or after a build that changes `SEED_REV`, the stored snapshot is replaced by fresh sample data. **Only the language is kept.** Appointments, requests, preparation answers, simulated payments, registered accounts, users, uploads, clinical notes, lab results, escalations, conversations, notifications seen, audit log and provider edits all start again, and everyone is signed out. The portal footer and the registration note say so | `final-phase/session-patch/SESSION_STABILITY_PATCH_REPORT.md` §5 |
| Local browser persistence | One snapshot in `localStorage` (`medmind-demo-v5`) per browser profile. It is not shared between browsers, profiles or devices; clearing site data resets it; anyone with access to the browser can read or change it | Freeze recommendation, "Remaining limitations"; patch report §4.3 |
| Same-instant saves from two tabs | Records resolve as last writer wins; there is no merge. Tabs otherwise follow each other within milliseconds | Patch report §4.4 |
| "Remember me" off with a second sign-in | If another tab signs in while this tab owns a "remember me off" marker, this tab shows the new identity too. The browser never shows two identities at once | Patch report §4.4 |
| Demo reset in one tab | The other tabs follow and are signed out | Patch report §4.4 |
| A tab left open past midnight | Keeps working on its loaded data, but can no longer overwrite the new day's snapshot. Its next reload starts fresh | Patch report §5 |
| Clinic days | The sample clinic works Sunday to Thursday, so on Fridays and Saturdays desk actions use the next clinic day | Acceptance report, header |
| Tenant isolation | All tenants share one browser storage, so isolation is shown as interface behaviour only (FR-03 stays a backend requirement) | Handover §8 |

## 4. Verification limits

| Not verified | Source |
|---|---|
| Firefox and Safari/WebKit. Only Chromium (Playwright) was tested | Freeze report "Limitations"; acceptance report §7 |
| Real iOS or Android devices. Phone layouts were emulated in Chromium (375 × 667, touch) | Acceptance report §7; `final-phase/FINAL_VISUAL_QA_REPORT.md` §5 |
| A real screen reader (NVDA, JAWS or VoiceOver). Roles, names and focus order were checked in the DOM only | Visual QA report §5 |
| Windows High Contrast / forced-colours mode | Visual QA report §5 |
| Real zoom on a device. 200 % was emulated with a 640 × 450 viewport | Visual QA report §5 |
| Running with `VITE_USE_MOCK=false` (needs the backend) | Not part of any test run; mock mode is the default |
| End-to-end readiness checks A, B and C on Sunday to Thursday. They pass when the desk day is two days away (Fridays). On a Saturday they report "attention" by design. Other days were not tried | `../Testing/package-verification/README.md` §1.1 |

## 5. Older browser-suite checks that fail by design

- **The checks.** Phase 2B.2 check 7/21 and Phase 2B Final check B2.
- **Why they fail.** They forge a doctor identity in `localStorage`, and the hardened session restore rightly refuses it.
- **Where the rules are covered instead.** The same rules pass through a real doctor sign-in in end-to-end scenario K (8 checks) and in unit checks. The suites were not changed.
- **Sources:** `final-phase/FINAL_TEST_REPORT.md` §4.1; patch report §6.3.

## 6. Known technical debt (not blocking)

1. `context/DemoContext.jsx` has about 1,000 lines. During backend integration, split its actions per domain (booking, desk, lab, preparation, admin) behind the same hook.
2. `pages/patient/PreparePage.jsx` (423 lines) holds four step editors. They could move into `components/preparation/` once the API shapes are known.
3. Several older pages still use inline styles. They were left as they were to avoid visual regressions.
4. Some unit checks match source text with regular expressions. These are brittle and should become DOM tests over time.
5. The entry chunk grew because the domain services are needed by the global state container.

Source: `final-phase/FINAL_ARCHITECTURE_AND_CODE_QUALITY_REPORT.md` §5 ("Known technical debt") and §6.

## 7. Dependency advisories (found while verifying this package)

`npm audit` on 26 December 2026 lists 5 advisories in the versions locked by the frozen `package-lock.json`. They are documented here, not fixed: fixing them would change the approved source.

| Package | Severity (npm) | Affects | Suggested action in the integration phase |
|---|---|---|---|
| `vite` 5.4.21, `esbuild` 0.21.5 | critical, moderate | The development server, especially when exposed on a network | Keep the dev server on localhost (the default). Upgrade to Vite 8 (major) |
| `react-router` / `react-router-dom` 6.30.6 | high, moderate | Client routing in the shipped app (ReDoS, open-redirect variants) | Upgrade to React Router 7 (major) and re-test all routes |
| `semver` 6.3.1 | moderate | Build tooling | Non-major update |

Source: `../Testing/package-verification/README.md` §2 and `npm-audit.json`.

## 8. Localisation exceptions

The Arabic sweep at the freeze lists **113 interface strings** that still contain English words (down from 332). Sample data is excluded from that count. Each is a documented exception:
- the brand ("Med", "Mind");
- sample clinical text, units and reference ranges;
- file names and MIME types;
- codes such as tenant ids, report ids and `DEC-14`;
- sample durations;
- audit-log sample entries and actor names;
- developer references on the read-only permission matrix.

The list is in `../Testing/final-phase-evidence/arabic/arabic-sweep-final.txt`. Sources: freeze report, criterion 11; `final-phase/FINAL_VISUAL_QA_REPORT.md` §3.

## 9. Packaging notes (this delivery)

- **Demo password.** `medmind-frontend/README.md` and `medmind-frontend/src/data/mockAdmin.js` contain the shared demo password, as every earlier archive did. It is synthetic sample data that the prototype needs. No other file in this package contains it.
- **Delivery copies of two test scripts.** Two older test scripts held the password as a literal. Their delivery copies read it from `mockAdmin.js` at run time instead (`../Testing/README.md` §5). The frontend source was not changed.
- **Local paths in evidence.** Three evidence files, copied unchanged from the approved review package, record local file paths of the development machine (listed in `../Testing/package-verification/README.md` §4). They are records only; the package does not depend on them.
