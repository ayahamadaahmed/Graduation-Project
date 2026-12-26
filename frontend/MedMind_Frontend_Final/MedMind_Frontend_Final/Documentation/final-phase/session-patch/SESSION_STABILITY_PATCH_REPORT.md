# MedMind — Session Stability Patch (cross-tab) · Report

**Date:** 2026-12-25 · **Baseline:** frozen frontend of 2026-12-25T17:55:59Z (122 files) · **New freeze:** 2026-12-25T20:13:04Z (122 files, 5 changed)
**Scope:** targeted correction of the cross-tab session defect reported by the independent review, plus documentation of the daily demo reset. No new features, no redesign, no backend or AI, `MedMind_FullStack` untouched.
**Backup taken before any change:** `artifacts/backup/medmind-frontend-pre-session-patch-20261225-2200.tar.gz` (122 files; equal to the previous frozen manifest).

---

## 1. Summary

| | |
|---|---|
| Defect | A tab holding an outdated session in memory wrote that session back to browser storage when it saved any unrelated change. Confirmed in a real browser with two tabs, in three forms (S1–S3 below). |
| Root cause | The whole in-memory demo state, **including the session**, was written to storage after every change, by every open tab, and open tabs never re-read storage. The last tab to save won, session included. |
| Correction | The stored session is authoritative. Only the session operations (sign-in, registration, sign-out, session expiry, profile phone) change it; the ordinary save writes records and keeps whatever session is stored. Open tabs follow storage changes through the browser `storage` event, using the same rules as a page reload. |
| Files changed | `src/services/demoStore.js`, `src/context/DemoContext.jsx`, `src/layouts/PortalLayout.jsx` (footer note), `src/pages/auth/Auth.jsx` (registration note), `test-final-phase.js` (3 new tests, 1 updated expectation). Diff: `evidence/session-patch-source.diff`. |
| Dependencies | None added. |
| Verification | Real two-tab reproduction before and after; 3 new unit tests (133/133); new browser scenario L (14 checks) and supplementary check X17; all existing suites re-run (section 6). Negative controls show the new tests fail on the old code. |

---

## 2. Reproduction in a real browser (before the fix)

Script: `evidence/repro_cross_tab.py` (Playwright, two tabs of one browser profile; signs in through the form, reads storage only to report, never writes it). Run against the frozen build before the change → `evidence/repro-before-fix.json`; against the patched build → `evidence/repro-after-fix.json`.

| # | Scenario | Before the fix | After the fix |
|---|---|---|---|
| S1 | Sign in (remember me), open tab 2, sign out in tab 1. Tab 2 then changes the language from the account menu. | Tab 2 still showed the patient workspace after the sign-out. Its language change wrote `marwan@demo.med` back into storage; tab 1 then reopened `/patient` **signed in**. **Defect.** | Tab 2 moved to `/login` by itself when tab 1 signed out. Storage stayed signed out; tab 1 opening `/patient` goes to `/login`. |
| S2 | Tab 1 is a guest on the sign-in page; tab 2 signs in. Tab 1 then switches the sign-in page to Arabic. | Tab 1's save erased tab 2's newer session; tab 2 was at `/login` after reload. **Defect.** | Stored session kept; tab 2 stays signed in after reload. |
| S3 | Tab 1 asks the assistant a question (a saved conversation). Tab 2, open since before, makes an unrelated change. | Tab 2's save overwrote the conversation (stored count 1 → 0). **Defect.** | Tab 2 had already taken over tab 1's record; count stays 1. |

S3 is a records problem rather than a session problem, but it has the same cause and the same correction, so it is fixed here too.

---

## 3. Root cause

`DemoContext` kept the whole demo (records, session, language) in one React state and saved it with:

```js
useEffect(() => { saveDemoState(s, { tabSession: tabSessionAlive() }) }, [s])
```

1. **Every save carried the session.** `saveDemoState` serialised `s` as is, so `user` and `token` were rewritten on every change to anything (a language switch, a booking, a message).
2. **Tabs never re-read storage.** There was no `storage` listener, so each tab kept the session (and records) it had loaded at start-up or set itself.
3. Together: **the last tab to save won**. A stale tab restored a signed-out session (S1), a guest tab erased a newer sign-in (S2), and a stale tab erased another tab's records (S3).

The earlier D-4 correction (final phase) only protected the narrow "remember me off" case (a guest tab did not erase another tab's session if that tab's marker said so); it did not address the general rule.

---

## 4. Correction

### 4.1 One owner for the stored session (`src/services/demoStore.js`)

- `saveSessionNow(user, token)` already wrote the session synchronously on sign-in, registration and sign-out (D-2). It is now the **only** writer of the stored session. `updateUserProfile` (phone change) also uses it.
- `saveDemoState(s)` reads the stored snapshot at save time and:
  - same seed day and revision → writes `s` but keeps the stored `user`, `token` and `authRev` (the session in memory is ignored);
  - nothing stored (first visit, after a demo reset) → writes `s` as is;
  - stored snapshot from an **earlier** day or another seed revision → replaced by `s` (the existing daily re-seed);
  - stored snapshot from a **later** day → nothing written (this tab was opened before midnight and holds yesterday's sample data; its next reload re-seeds it).
- The former `otherTabSession` workaround is removed; the general rule covers it. The old `tabSession` option is accepted and ignored, so no caller breaks.

### 4.2 Open tabs follow each other (`src/context/DemoContext.jsx`)

- A `storage` event listener re-reads the snapshot with `loadDemoState` — **the same function and rules as a page reload**: today's records are taken over and the stored session is re-resolved for this tab (an account that no longer exists is dropped; a "remember me off" session is restored only in the tab that owns the marker).
- Snapshots from another day or seed revision, and unreadable ones, are not taken over.
- The state taken over is not written back (it came from storage). This prevents two tabs from echoing each other.
- When the session taken over is empty, the existing route guard (`PortalLayout`) sends the tab to `/login`. No extra navigation code, no timers and no forced reloads were added.

### 4.3 What was deliberately not done

- No timeouts, polling, forced reloads, duplicated session logic or UI workarounds (as the brief required).
- No change to the persistence model (one key, one snapshot), to the authentication rules or to any page.
- It remains a **frontend simulation**: storage is readable and editable by anyone using the browser. The real protection is server-side sessions with tokens that are invalidated on sign-out (section 8).

### 4.4 Behaviour that remains by design (documented, not defects)

- **Same-instant writes:** two tabs saving within the same moment still resolve as last writer wins for records; there is no merge. With the takeover in 4.2 this needs two saves inside the time a `storage` event takes to arrive (milliseconds). A real backend replaces this.
- **"Remember me" off and a second sign-in:** if another tab signs in (remember me off) while this tab still owns a marker, this tab shows the new identity too. The browser always shows a single identity, never two contradictory ones.
- **Demo reset in one tab:** the other tabs follow when the fresh sample data is written, and are signed out.

---

## 5. Daily demo reset — investigation

| Question | Finding |
|---|---|
| Why it exists | The sample data is anchored on the real current date (`TODAY = todayISO()` in `src/utils/slots.js`, computed when the page loads). Appointments "today", "tomorrow", desk days and lab bookings are generated relative to it. A snapshot from yesterday would show yesterday's "today", with past appointments still waiting. So `loadDemoState` replaces a snapshot whose `seedDate` is not today, or whose seed revision (`SEED_REV`) changed, with a fresh seed. |
| What is kept | The language only. |
| What is reset | Everything else: appointments and requests, preparation answers, simulated payments, registered accounts and their credentials, new patients (registration, walk-ins), users, uploaded reports, clinical notes, lab results, escalations, assistant conversations, notifications seen, audit log, provider and organisation edits, and the session (everyone signs in again). |
| When | On the first page load of a new calendar day (local time), or after a build that bumps `SEED_REV`. A tab left open past midnight keeps working on its loaded data; with this patch it can no longer overwrite the new day's snapshot, and its next reload starts fresh. |
| Was it described | Before this patch only in the developer notes (`PHASE_2B2_BACKEND_INTEGRATION_NOTES.md`, `PHASE_2B_FINAL_*`) and a developer-console message. Users were not told. |
| Change made | Unobtrusive notices only, no behaviour change. Portal footer: "changes stay in this browser until the end of the day" (Arabic: "تبقى التغييرات في هذا المتصفح حتى نهاية اليوم"). Registration demo note: "The record and the account stay in this browser until the end of the day, when the sample data starts fresh." (Arabic provided). |
| Backend replacement | Records live in the database and persist; the seed and daily reset disappear. Dates come from the server. Demo or staging environments that need a clean dataset should reset it on the server (e.g. a scheduled job), not in the browser. |

---

## 6. Verification

### 6.1 New and updated tests

| Test | Where | What it proves | Result |
|---|---|---|---|
| SESSION PATCH · stale tab cannot resurrect or overwrite | `test-final-phase.js` | a stale save keeps the stored sign-out; a guest save keeps a newer session; records are still written | PASS |
| SESSION PATCH · first save, daily re-seed, earlier-day tab | `test-final-phase.js` | first save writes as is; older/other-revision snapshot replaced; a later day's snapshot never overwritten | PASS |
| SESSION PATCH · tabs follow each other; session written only by session operations | `test-final-phase.js` | source checks: `storage` listener via `loadDemoState`, no write-back, `saveDemoState` called without session options | PASS |
| D-4 test, last expectation updated | `test-final-phase.js` | before: "a guest save with a remembered session erases it" (the defect itself). Now: the guest save keeps it, and `saveSessionNow(null)` clears it. The rest of the test is unchanged. | PASS |
| Scenario L (14 checks) | `final-phase/evidence/e2e_final.py` | two tabs, remember me on and off, sign-out from either tab, stale-tab change after sign-out, reload of both tabs, direct protected routes, sign-in as another account, records intact | 14 / 14 PASS |
| X17 | `artifacts/final-acceptance-testing/scripts/acceptance_extra_final.py` | the same two-tab sign-out and no-resurrection rule, as a supplementary acceptance check | PASS |

**Negative controls** (the new tests run against the code before the patch):
- unit: 4 failed (the 3 new tests and the updated D-4 expectation), 129 passed → `evidence/unit-negative-control-pre-patch-code.txt`;
- scenario L against the pre-patch build: 2 passed, then failed waiting for the second tab to follow the first → `evidence/e2e-L-negative-control-pre-patch-build.txt`.

### 6.2 Brief §2 checklist

| Requirement | Evidence |
|---|---|
| Logout invalidates the session | S1 after; L "signing out in tab 1 signs out the open tab 2"; X17 |
| Open tabs respond to sign-out | L (both directions, no reload); X17 |
| Stale memory cannot restore an invalidated session | S1 after; unit test 1; L "unrelated change … does not bring the session back" |
| Unrelated changes cannot overwrite a newer session | S2 after; unit test 1; L remember-me-off checks |
| Remember me correct | L remember me on (second tab signed in, reload keeps it) and off (new tab is a guest, guest saves do not sign tab 1 out, sign-out holds) |
| Reload keeps valid sessions, drops invalid ones | L "reloading both tabs keeps the valid session"; "after sign-out, reloads … go to sign-in"; existing unit tests of `restoreSessionUser` |
| New visitor stays a guest | existing D-2 tests (unit and E2E K); L remember-me-off new tab |
| Role switching gives no contradictory identity | L "both tabs show the same single identity"; "tab 2 cannot open the patient workspace" |
| Data stays intact | S3 after; L "records saved before the sign-outs are intact"; unit test 1 |

### 6.3 Full regression (patched build, served from the frozen copy)

Run on 2026-12-25 against the frozen copy of the patched source (Vite dev server, port 5182). Logs and JSON: `evidence/regression/`.

| Suite | Result | Before the patch (final phase) | Note |
|---|---|---|---|
| Unit (`test-final-phase.js`) | **133 / 133** | 130 / 130 | +3 session tests; 1 expectation updated (6.1) |
| Phase 2A browser suite | **16 / 16** | 16 / 16 | |
| Phase 2B.1 browser suite | **20 / 20** | 20 / 20 | |
| Phase 2B.2 browser suite | **21 / 22** | 21 / 22 | 7/21 fails by design: it forges a doctor identity in storage, which the D-2 session rules refuse; the same rule passes through real sign-ins in E2E K |
| Phase 2B Final browser suite | **30 / 31** | 30 / 31 | B2 fails by design, same reason; covered by E2E K |
| Phase 3B browser suite | **20 / 20** | 20 / 20 | |
| Phase 4 browser suite | **17 / 17** | 17 / 17 | |
| Original visual-QA E2E (scratch copy) | **20 / 20** | 20 / 20 | |
| Final-phase E2E A–L | **121 / 121** | 107 / 107 (A–K) | +14 checks in the new scenario L |
| Visual QA (EN/AR, 360–1440 px) | **558 / 558** | 558 / 558 | |
| Supplementary acceptance X1–X17 | **17 / 17** | 16 / 16 | +X17; run against the production build of the same source (port 5183) |
| Headed walkthrough (recorded, presentation pacing) | **56 / 56** | 56 / 56 | one live run, 1,222 s; see the acceptance report |

No test was weakened or skipped. The two by-design failures are unchanged from the previous freeze and their rules pass through legitimate sign-in (E2E scenario K, 8 checks).

### 6.4 Build and static checks

- Production build: OK. Entry JS 448.05 kB (gzip 142.15 kB), previously 447.21 kB (141.81 kB); CSS 168.89 kB unchanged.
- Undefined identifiers 0 (93 files); components defined inside components 0; `!important` count unchanged (26).

---

## 7. Freeze

- New manifest: `session-patch/FROZEN_MANIFEST.sha256` (frozen 2026-12-25T20:13:04Z, 122 files). Against the previous manifest exactly the 5 files above differ; the working copy equals the new manifest.
- The previous manifest (`final-phase/evidence/FROZEN_MANIFEST.sha256`), the previous source archive and the previous video are kept unchanged as history.
- New source archive, built from the frozen copy and verified against the manifest (122 files): `artifacts/backup/medmind-frontend-session-patch-freeze-20261225-2306.tar.gz` (SHA-256 `e542a8045a26fed591840e18a2396b86dc41806419a2f01642ce98e744d88e7c`).
- Freeze recommendation: `FRONTEND_FREEZE_RECOMMENDATION.md`.

---

## 8. Backend integration note

- Sessions become server-side: sign-out invalidates the token on the server, so every tab's next request fails with 401 and the existing unauthorized handler (`saveSessionNow(null)` → `/login?reason=session-expired`) signs it out.
- The `storage` listener can stay for instant cross-tab sign-out (or be replaced by a `BroadcastChannel`), but it is a convenience, not security.
- Records move to the API; the single local snapshot, the "last writer wins" behaviour and the daily re-seed go away. Concurrent edits need server-side versioning (e.g. ETags) where it matters (appointments, lab results).
