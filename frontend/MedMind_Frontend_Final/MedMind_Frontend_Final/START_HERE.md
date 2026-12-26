# MedMind frontend · Final delivery package

This package holds the approved, frozen MedMind frontend. It also holds the walkthrough video and the documentation and tests you need to run, understand, verify and continue it. It does not depend on the original development workspace.

> **Prototype notice.** MedMind is a frontend prototype running in the browser on sample data. No backend, AI model, payment provider, messaging channel or video infrastructure is connected. Simulated features are labelled as simulations in the interface. It is not a production medical system.

---

## 1. What is in this package

```text
MedMind_Frontend_Final/
├── START_HERE.md                     ← this file
├── MedMind_Final_Workflow_Demo.mp4   ← walkthrough video, 9 min 50 s, 1920 × 1080
├── medmind-frontend/                 ← the complete frozen frontend project (open this folder in VS Code)
├── Documentation/                    ← final reports; start with Documentation/README.md
└── Testing/                          ← acceptance and regression reports, raw results, evidence and runnable
                                        test scripts; start with Testing/README.md
```

## 2. The approved version

| | |
|---|---|
| Version | MedMind frontend v4.0.0, frozen **2026-12-25 20:13:04 UTC**, after the session-stability patch |
| Files | 122, excluding `node_modules` and `dist` |
| Manifest | `Documentation/final-phase/session-patch/FROZEN_MANIFEST.sha256` (SHA-256 of every file) |
| Origin of `medmind-frontend/` | Extracted unchanged from the approved archive `medmind-frontend-session-patch-freeze-20261225-2306.tar.gz` (SHA-256 `e542a8045a26fed591840e18a2396b86dc41806419a2f01642ce98e744d88e7c`) |
| Freeze recommendation | `Documentation/final-phase/session-patch/FRONTEND_FREEZE_RECOMMENDATION.md` |

The acceptance test, the full regression run, the production build and the video all used this same version.

To check the files against the manifest:

```bash
# Git Bash, macOS or Linux
cd medmind-frontend
sha256sum -c --quiet ../Documentation/final-phase/session-patch/FROZEN_MANIFEST.sha256 && echo "all 122 files match"
```

```powershell
# Windows PowerShell
cd medmind-frontend
$m = Get-Content ..\Documentation\final-phase\session-patch\FROZEN_MANIFEST.sha256 | Where-Object { $_ }
$bad = $m | Where-Object { $h, $p = $_ -split ' \*', 2; -not (Test-Path -LiteralPath $p) -or (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLower() -ne $h }
"$($m.Count) files listed, $(@($bad).Count) mismatches"
```

Run the check before `npm ci` or `npm run build`. Those create `node_modules/` and `dist/`, which are not part of the manifest; the listed files themselves are not changed by them.

## 3. Requirements

| Tool | Version |
|---|---|
| Node.js | Verified with **Node 22.14.0**. The lockfile's Vite 5.4.21 declares `^18.0.0 \|\| >=20.0.0`. Other versions in that range were not tested. |
| npm | Verified with **npm 10.9.2**. `package-lock.json` is lockfile version 3, so use npm 7 or newer; the lockfile's Rollup declares npm 8 or newer. |
| Browser | Tested in Chromium (Chrome and Edge use the same engine). Firefox and Safari were not tested. |
| Browser tests only | Python 3.10 or newer, with Playwright and its Chromium build (see `Testing/README.md`). Verified with Python 3.13.3 and Playwright 1.65.3. |

## 4. Install, run, test, build

The `package.json` scripts are `dev` (vite), `build` (vite build), `preview` (vite preview) and `test` (node test-suite.js).

```bash
cd medmind-frontend
npm ci            # installs the exact dependency versions from package-lock.json (needs internet access)
npm run dev       # development server; open the address it prints (Vite's default is http://localhost:5173)
npm test          # unit and source checks (node test-suite.js): 133 checks, all expected to pass
npm run build     # production build into dist/
npm run preview   # serves the production build (Vite's default is http://localhost:4173)
```

- **No `.env` file is needed.** Mock mode is the default (`USE_MOCK` is true unless `VITE_USE_MOCK=false`). `.env.example` lists the variables reserved for the backend phase. The frozen version was built and tested without a `.env` file. Setting `VITE_USE_MOCK=false` was not tested and needs the backend.
- **Port.** If 5173 is busy, Vite picks the next free port and prints it. For a fixed port, run `npm run dev -- --port 5175 --strictPort`. The browser tests default to 5175.
- **Production build.** This is a client-side-routed single-page application. A production host must serve `index.html` for unknown paths so deep links such as `/patient/appointments` work. `npm run preview` already does this.

## 5. Demo accounts and roles

1. Open `/login`.
2. Expand **Demo accounts** and click a card. The card fills the e-mail and password fields only.
3. Press **Sign in**.

All demo accounts share one synthetic password. It is written in `medmind-frontend/README.md` (section "Demo Access & Role Accounts") and defined in `medmind-frontend/src/data/mockAdmin.js`. It is sample data, not a real credential, and this package's documentation deliberately does not repeat it.

| Role | Account | Opens |
|---|---|---|
| Patient | `marwan@demo.med` (Marwan Mohamed) | `/patient` |
| Doctor | `salma@demo.med` (Dr. Salma Hassan, Al Salam Hospital) | `/doctor` |
| Front desk (receptionist) | `rec1@demo.med` (Dalia Nabil, Al Salam Hospital) | `/reception` |
| Laboratory staff | `lab2@demo.med` (Ahmed Rashed, Nile Diagnostic Labs) | `/lab` |
| Provider admin | `padmin@demo.med` (Karim Fouad, Al Salam Hospital) | `/provider` |
| Platform admin | `admin@demo.med` (System Supervisor). Use **Platform operator sign-in** (`/login?portal=admin`); the platform console accepts platform operators only. | `/admin` |
| Lab front desk (extra) | `labdesk@demo.med` (Mai Adel, lab) | `/reception` |
| Lab reviewer (extra) | `labreview@demo.med` (Dr. Nadia Samir, diagnostic reviewer) | `/lab` |
| Lab provider admin (extra) | `labadmin@demo.med` (Hesham Wahba) | `/provider` |

The public website is at `/`. A visitor can register a new patient at `/register`. The registration lasts in that browser until the end of the day; see §8.

## 6. Architecture overview

- **Stack:** React 18, React Router 6, Vite 5, lucide-react icons and plain CSS. There is no CSS framework and no state library. Route pages are lazy-loaded.
- **Source layout** (`medmind-frontend/src/`):

  | Folder | Contents |
  |---|---|
  | `pages/` | `public`, `auth`, `patient`, `doctor`, `receptionist`, `laboratory`, `provider`, `admin`, `teleconsult`, `analytics` |
  | `layouts/PortalLayout.jsx` | Portal shell, navigation and the route guard for all six portals |
  | `components/` | `common`, `navigation`, `chat` (assistant), `patient`, `preparation` |
  | `context/DemoContext.jsx` | The single state container. Every action runs through `mutate()` with a validated actor |
  | `services/` | Plain JavaScript domain and adapter modules, unit-tested. Examples: `session`, `demoStore`, `bookingService`, `appointmentLifecycle`, `labWorkflow`, `preparationPolicy`, `preparationService`, `paymentSimulation`, `readiness`, `notificationService`, `recordAccess`, `adminPolicy`, `assistantService`, `teleconsultService`, `apiClient` |
  | `data/` | Sample data (`mock*.js`), `permissionMatrix.js`, `seedDates.js` |
  | `utils/` | Dates, slots, labels, formatting, navigation |
  | `hooks/` | `useCurrentUser`, `useMedia`, `useAsync` |
  | `styles/` | The "Living Light, evolved" design system: `global.css` (tokens and base), `evolved.css` (atmosphere and motion), `refine.css`, `prepare.css`, `fonts.css` |
  | `assets/fonts/` | Self-hosted WOFF2 fonts with their OFL licences: Alexandria, IBM Plex Sans, IBM Plex Mono and Noto Sans Arabic. Nothing is loaded from a CDN |

- **Languages:** English and Arabic. Arabic switches the document to right-to-left. The language is chosen in the interface and kept across the daily reset.
- **Persistence:** browser `localStorage` (key `medmind-demo-v5`) holds one snapshot of the demo state. A `sessionStorage` marker supports "remember me" off. Open tabs follow each other through the browser `storage` event.
- **Tests:** `test-suite.js` and `test-final-phase.js` (run with `npm test`). The browser suites are in `Testing/`.
- **Details:**
  - `Documentation/final-phase/FINAL_ARCHITECTURE_AND_CODE_QUALITY_REPORT.md` has the diagram, data model and technical debt;
  - `Documentation/phase-2b-final/PHASE_2B_FINAL_PERMISSIONS_MATRIX.md` covers roles and permissions. The source of truth is `src/data/permissionMatrix.js`.

## 7. Simulated features and integration boundaries

| Capability | In this prototype | Later owner |
|---|---|---|
| Sign-in, sessions, registration | Checked in the browser against sample accounts. Not security | Identity provider and session API |
| Tenant isolation | Interface behaviour only; all tenants share one browser storage | Backend (FR-03) |
| Appointments, lab work, records, uploads | Shared demo state in the browser | Backend APIs and database |
| AI assistant | A mock reply engine (`services/assistantService.js`, rule-based, on sample data), labelled in the interface | AI orchestrator (SRS FR-06 to FR-11) |
| AI clinical drafting (SOAP) | Simulated drafts; the doctor approves | AI documentation service |
| Teleconsultation | Simulated room and consent flow. No camera, microphone or media is captured | WebRTC and signalling |
| Payments | Simulated success or decline. No card data is collected; references start with `SIM-` | Payment provider, only if the team approves payments for V1 |
| Notifications | In-app only, labelled as not sent | Notification and delivery service (FR-17) |

- Each service in `src/services/` maps to a future API boundary.
- No endpoint was invented. The only API paths are the ones that already existed in the service adapters.
- Start with `Documentation/final-phase/FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md`. It covers mock operations, the checks the server must enforce, shared state shapes and AI integration points. The earlier backend notes it links to are in `Documentation/phase-*/`.

## 8. Known limitations

- **Daily demo-data reset.** The sample data is anchored to today's date.
  - On the first page load of a new calendar day (local time), the stored snapshot is replaced by fresh sample data. Only the language is kept. Everything else starts again: appointments, registrations and their accounts, uploads, notes, lab results, conversations and admin edits.
  - Everyone is signed out.
  - A build that changes the seed revision (`SEED_REV`) does the same.
  - Both notices in the interface say this.
- **Local browser persistence.**
  - Data lives in one browser profile's `localStorage`. It is not shared between browsers, profiles or devices.
  - Clearing site data resets it.
  - Anyone using the browser can read or change it.
- **Several tabs.** Tabs follow each other: signing out in one signs out the others. Two saves at exactly the same moment resolve as last writer wins for records (no merge).
- **Clinic days.** The sample clinic works Sunday to Thursday, so on Fridays and Saturdays desk actions use the next clinic day.
- **Testing coverage.**
  - Only Chromium was tested.
  - Phone layouts were emulated, not tried on real devices.
  - A real screen reader and forced-colours mode were not tested.
- **Dependency advisories.** `npm ci` reports 5 known advisories in the locked versions (checked 26 December 2026):
  - Vite 5.4 and esbuild: development server only. Keep the dev server on localhost, which is the default; do not use `--host`.
  - React Router 6.30: ReDoS and open-redirect advisories affecting the shipped client.
  - semver: build tooling.

  The frozen lockfile was not changed. Plan the major upgrades (Vite 8, React Router 7) for the integration phase and re-run all tests. Details: `Testing/package-verification/README.md` §2.
- **A date-sensitive test.** Three readiness checks in the end-to-end suite pass only when the desk day is two days away, which happens on Fridays. On other days the app correctly shows "attention" for a visit due within a day. See `Testing/README.md` §3.2.
- **Technical debt (not blocking).** `DemoContext.jsx` is large (about 1,000 lines), some older pages use inline styles, and some unit checks match source text with regular expressions. See the architecture report, §5.
- **Original README.** `medmind-frontend/README.md` is the project's original README, frozen with the source. Where it differs from `Documentation/`, the final-phase documents describe the frozen version.

All limitations are collected, with their sources, in `Documentation/OPEN_DECISIONS_AND_LIMITATIONS.md`.

## 9. Decisions the team still has to make

1. Whether V1 includes any advance payment. GP §3.3.3 lists paying session fees; the SRS has no requirement for it, and handoff decision DEC-15 excludes payments. The prototype has a per-provider setting; the default is pay at the facility.
2. Refund and no-show policy for advance payments.
3. Patient-context preparation rules. This is clinical policy and was not invented.
4. Notification channels and delivery states (FR-17).
5. Registration and account verification policy (C-08), and production authentication.

## 10. Video, documentation and tests

| What | Where |
|---|---|
| Walkthrough video (public site, all six roles, preparation and payment simulation, cross-role checks, Arabic phone layout) | `MedMind_Final_Workflow_Demo.mp4`; chapters with timestamps in `Testing/acceptance/CHAPTERS.md` |
| Documentation index, which documents are current, and reading order | `Documentation/README.md` |
| Final acceptance test (56/56 headed walkthrough, 17/17 supplementary checks) | `Testing/acceptance/FINAL_ACCEPTANCE_TEST_REPORT.md` |
| Final regression results and how this package was verified (clean extraction: manifest 122/122, `npm ci`, `npm test` 133/133, build, browser smoke test 15/15, full browser regression, video decode) | `Testing/FINAL_REGRESSION_TEST_REPORT.md`, `Testing/package-verification/` |
| How to run every test | `Testing/README.md` |

## 11. Not included

- `node_modules/`, `dist/` and caches. `npm ci` and `npm run build` recreate them.
- Earlier frozen versions, earlier videos (including the older 5-minute one), backups and development snapshots.
- The development workspace and its scratch files.
- The official SRS, the GP report and the original Developer Handoff. The team already has them; this package does not modify or replace them.
- The original visual-QA smoke test, which contains the demo password as a literal. `Testing/` ships an equivalent copy that reads the password at run time; the change is explained in `Testing/README.md`.
