# MedMind final frontend phase · Architecture and code quality

**Date:** 25 December 2026 · **Scope:** `frontend/medmind-frontend-v4/medmind-frontend/` · **Baseline:** the approved Phase 4 frontend (backup `artifacts/backup/medmind-frontend-pre-final-20261225-1735.tar.gz`)

## 1. Summary

- The frontend keeps its existing architecture: React 18, Vite 5, react-router 6, plain CSS, and one demo-state container. No dependency was added or upgraded.
- New behaviour lives in **pure domain modules** that hold no React state and are unit-tested directly. Pages only render what those modules return.
- **Change size:** 13 new files (2,277 lines including tests) and 37 modified files. No file was removed.

| Rule from the brief (§4) | How it is met |
|---|---|
| Layer separation | Data (`src/data`), pure domain services (`src/services`), one state container (`DemoContext`), presentation (`pages`, `components`) |
| Single source of truth | Each fact is stored once: the appointment, the preparation record, the payment ledger, the account. Readiness, role views and notifications are **derived** and never stored |
| Validated transitions | Every change goes through `mutate(compute, apply)`. `compute` validates the actor resolved from the account (never from storage), and a refusal is written to the audit log |
| Compatible migration | Stored state from Phase 4 loads unchanged; new fields default from the seed. Auto-signed-in snapshots keep their data but lose the session (`AUTH_REV 2`) |
| No components inside components | 3 found in the baseline (`SimControls` caused D-1; `EscCard`; `Stat`), 0 now. Checked by an AST script |
| No `!important` stacking | 26 occurrences before and after; none added |

## 2. Architecture

```mermaid
flowchart TB
  subgraph Presentation["Presentation · React (route chunks are lazy-loaded)"]
    P1[Patient pages<br/>PreparePage · FindCare · Appointments]
    P2[Reception · Lab desk]
    P3[Doctor · Teleconsult room]
    P4[Provider admin<br/>PreparationSettings]
    P5[Platform admin]
    PC[components/preparation<br/>PrepParts · prepCopy]
  end
  subgraph State["State container · context/DemoContext.jsx"]
    M["mutate(compute, apply)<br/>actorOf(user) → validated actor<br/>refuse() → audit log"]
  end
  subgraph Domain["Pure domain services · src/services (unit-tested, no React)"]
    S1[session.js<br/>credentials · restore · registration · landing]
    S2[preparationPolicy.js<br/>policy per provider and visit type · fees · settings]
    S3[preparationService.js<br/>determine at confirmation · tasks · documents]
    S4[paymentSimulation.js<br/>attempt ledger · status · after change]
    S5[readiness.js<br/>derived readiness · per-role views · join check]
    S6[notificationService.js<br/>derived notifications]
  end
  subgraph Data["Sample data · src/data"]
    D1[mockAppointments · mockProviders · mockAdmin]
    D2[mockPreparation · PREP_CONFIG]
  end
  subgraph Persist["Browser persistence · services/demoStore.js"]
    L1[(localStorage<br/>medmind-demo-v5)]
    L2[(sessionStorage<br/>tab-session marker)]
  end
  Presentation -->|reads derived views| Domain
  Presentation -->|actions| M
  M -->|compute: validate| Domain
  Domain --> Data
  M -->|apply: new state| L1
  S1 -.->|remember me off| L2
```

### Preparation lifecycle (derived readiness)

```mermaid
stateDiagram-v2
  [*] --> Pending: patient submits a request
  Pending --> Confirmed: front desk confirms → PrepRecord fixed (policy + steps)
  Confirmed --> none: no steps and nothing to pay
  Confirmed --> required: mandatory steps open
  required --> partial: some mandatory steps done
  partial --> ready: all mandatory steps done (and a required payment succeeded)
  partial --> attention: simulated payment declined
  attention --> ready: retry succeeds (one success only)
  ready --> awaiting_confirmation: patient reschedules → back to Pending, record kept
  awaiting_confirmation --> ready: desk re-confirms (no second payment)
  ready --> closed: cancelled (payment kept, no automatic refund) or completed
```

Readiness is computed by `readinessOf(appointment, state)` each time it is shown. Only `joinCheck()` uses it as a gate, and only for joining an online consultation whose provider requires an advance payment. Check-in, lab work and clinical actions show readiness as information only.

## 3. Data model added (stored)

| Key | Shape | Written by | Notes |
|---|---|---|---|
| `s.preparation[apptId]` | `{ apptId, patientId, providerId, visitKey, determinedAt, source, payment: { policy, amount, currency }, items[], tasks{} }` | `determinePreparation()` at confirmation; `applyPrepTask()` | Fixed when the visit is confirmed. Later settings changes do not rewrite it (verified in e2e E) |
| `s.payments[]` | `{ id, apptId, patientId, providerId, amount, currency, outcome, attemptNo, at, reference: 'SIM-…', simulated: true }` | `simulatePayment()` | An append-only ledger. No card data, because no field collects any |
| `s.orgEdits[orgId].preparation` | Per visit type: `{ payment, steps }` | `validatePrepSettings()` (provider admin, own organisation only) | Overrides `PREP_CONFIG` |
| `s.user` | The public account only (no password) plus `ephemeral` | Sign-in | Re-resolved from the account on every load |
| `s.credentials[email]` | `{ email, digest, patientId }` | Registration | `digest` is a demo FNV-1a hash, **not** security |

## 4. Defect root causes and engineering fixes

- **D-1, controls closing.** A component type created during render remounts on every parent render. The fix is structural (module-scope components with props), not a timing change. `evidence/nested_components.mjs` parses every `.jsx` file with Babel and reports any capitalised function that is declared inside another component and used as `<Name>`.
  - Final run: 0.
  - Two render helpers remain, `PatientProfile` `R` and `AdminProviderNew` `F`. They are called as plain functions (`R(...)`), so they never remount.
- **D-2 and D-3, session trust and credentials.**
  - All session logic moved out of the UI into `services/session.js`.
  - The stored session is treated as a hint: it is re-resolved by e-mail against known accounts, and identity, role and tenant always come from the account.
  - The password is checked for every account type.
  - The sign-in form starts empty, and the demo-accounts panel fills it only when a person chooses an account.
- **D-4, second tab signing the first one out.** Fixed at the storage boundary (`saveDemoState`) rather than in the UI. The stored value is read at save time, so a real sign-out in another tab always wins.
- **Session race.** The session is written synchronously at sign-in (`saveSessionNow`) before navigation. Tests therefore need no waits to "let the session settle".

## 5. Final code review

The review covered every new file and every changed hunk in the 37 modified files. It used the diff against the frozen baseline copy, AST checks, a production build and the full test and E2E runs.

| Area | Finding | Action |
|---|---|---|
| Component identity | 3 nested components (D-1 class) | Fixed. 0 remain; the AST check is kept as evidence |
| Undeclared identifiers | `evidence/undef_check.mjs` over 93 files | 0 |
| CSS | New styles in `styles/prepare.css`, loaded with the preparation chunk. No new `!important`. Two global fixes: a focus outline for checkboxes and radios, and the Arabic face added to the mono font stack (AR-1). Noto Sans Arabic loads only for Arabic characters (`unicode-range`), so English pages download nothing extra | Kept |
| Strings | All new interface text is bilingual through `L(en, ar)`, and English output is byte-identical. Enum values are translated in `utils/labels.js` | 332 untranslated baseline strings reduced to 113 documented exceptions |
| Line endings | The repository mixes CRLF and LF. Edited files keep their original line endings (21 files were restored after an editor normalised them) | Verified: 0 differences against the baseline |
| Console | No unexpected page or console errors in any final E2E, suite or visual QA run. The Phase 2A suite logs 16 errors on purpose; they come from its controlled-crash test of the error boundary, as in the baseline | — |
| Security honesty | The demo digest and credential check are labelled as a simulation. No real credentials, card numbers or bank data are collected | — |
| Accidental overwrite | `utils/labels.js` was once overwritten during the phase. It was restored byte-identical from the frozen baseline, and the new maps were appended | Verified by diff |

### Known technical debt (not blocking the freeze)

1. `context/DemoContext.jsx` is about 1,000 lines. During backend integration, its actions should be split per domain (booking, desk, lab, preparation, admin) behind the same hook.
2. `pages/patient/PreparePage.jsx` (423 lines) holds four step editors. They could move into `components/preparation/` when the real API shapes are known.
3. Several older pages still use inline styles. They were left as they were to avoid visual regressions.
4. Some unit checks in `test-suite.js` match source text with regular expressions. One was made whitespace-tolerant this phase. Such checks are brittle by nature, and DOM tests should replace them over time.
5. The entry chunk grew because the new domain services are needed by the global state container (see §6).

## 6. Bundle and performance

Same command (`vite build`) on the Phase 4 baseline and on the final frozen snapshot:

| Asset | Phase 4 | Final | Change |
|---|---|---|---|
| Entry JS | 419.17 kB (gzip 132.30) | 447.21 kB (gzip 141.81) | +28.04 kB (+9.51 gzip) |
| Entry CSS | 168.48 kB (gzip 32.24) | 168.89 kB (gzip 32.29) | +0.41 kB |
| New lazy chunks | — | PreparePage 20.48 kB · PrepParts 8.51 kB · PreparationSettings 8.31 kB · prepare (CSS 6.01 kB + JS 6.76 kB) | Loaded only on those routes |

- Route-level code splitting is unchanged: every portal page is still a lazy chunk.
- The entry growth is the session, policy, preparation, payment and readiness services and their sample configuration. `DemoContext` needs them to validate actions and derive notifications on every page.
- No new fonts, images or dependencies were added.

## 7. Integration seams for the backend phase

Each pure service maps one-to-one to a future API boundary. The pages would not need to change.

| Service | Future owner |
|---|---|
| `session.js` | Identity provider and session API |
| `preparationService.determinePreparation` | Server-side step at confirmation |
| `preparationPolicy` | Provider settings API |
| `paymentSimulation` | Payment provider adapter, if the team approves payments |
| `readiness` | Can stay client-side as a derived view |
| `notificationService` | Notification and delivery service |

Details are in `FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md`.
