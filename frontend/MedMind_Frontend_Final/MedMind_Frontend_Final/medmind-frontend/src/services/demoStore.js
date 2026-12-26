// Persistence of the shared demo state (localStorage). Plain JS, unit-tested with a fake storage.
//
// One key holds the whole demo (records, session, language). Rules:
//   - a snapshot from another day or seed revision is replaced by a fresh seed (only the language is kept),
//     so "today" in the sample data stays true (existing behaviour);
//   - a snapshot from today keeps every record; new state slices added by later builds start empty through the
//     merge with the seed, so nothing is discarded;
//   - the session inside it is migrated by services/session.js (legacy auto-signed-in sessions are dropped,
//     every other stored session is re-resolved against the known accounts);
//   - sign-in and sign-out write the session at once (saveSessionNow), so a reload or a new tab opened right
//     after signing in never sees the previous session;
//   - the stored session is authoritative: only saveSessionNow changes it. saveDemoState writes records and keeps
//     whatever session is stored, so a tab holding an older session in memory (another tab has since signed out,
//     or signed in) can never write that session back (session-stability patch, cross-tab);
//   - a tab started on an earlier day never overwrites a later day's snapshot.
//   Open tabs follow each other through the browser's "storage" event (DemoContext re-reads the snapshot with
//   loadDemoState, the same rules as a reload).

import { AUTH_REV, migrateStoredSession } from './session.js'

// v5: the seed is anchored on the real current date (Phase 2B), so a stored v4 snapshot is never reused.
export const STORAGE_KEY = 'medmind-demo-v5'
// Seed revision inside the same key: bumped only when the seed gains records (Phase 2B Final: lab bookings,
// results and staff accounts). New slices (preparation, payments, credentials) do NOT need a bump.
export const SEED_REV = '2bf-2'

const store = s => (s !== undefined ? s : typeof localStorage !== 'undefined' ? localStorage : null)

// "Remember me" unticked: a marker in sessionStorage (cleared when the tab closes) keeps the session for this tab.
export const TAB_SESSION_KEY = 'medmind-tab-session'
export function tabSessionAlive({ storage } = {}) {
  try {
    const ss = storage !== undefined ? storage : typeof sessionStorage !== 'undefined' ? sessionStorage : null
    return !!(ss && ss.getItem(TAB_SESSION_KEY))
  } catch (e) { return false }
}
export function markTabSession(on, { storage } = {}) {
  try {
    const ss = storage !== undefined ? storage : typeof sessionStorage !== 'undefined' ? sessionStorage : null
    if (!ss) return
    if (on) ss.setItem(TAB_SESSION_KEY, '1'); else ss.removeItem(TAB_SESSION_KEY)
  } catch (e) { /* storage unavailable */ }
}

/**
 * Returns { state, event } where event is 'fresh' | 'restored' | 'session-dropped' | 'reseeded' | 'unreadable'.
 * ctx: { demoAccounts, tabSession } used to re-resolve a stored session.
 */
export function loadDemoState(initialSeed, { today, storage, ctx = {} } = {}) {
  const ls = store(storage)
  try {
    const raw = ls ? ls.getItem(STORAGE_KEY) : null
    if (!raw) return { state: initialSeed, event: 'fresh' }
    const parsed = JSON.parse(raw)
    if (parsed && parsed.seedDate === today && parsed.seedRev === SEED_REV) {
      const session = migrateStoredSession(parsed, ctx)
      return { state: { ...initialSeed, ...parsed, ...session }, event: session.migrated ? 'session-dropped' : 'restored' }
    }
    return { state: { ...initialSeed, lang: parsed && parsed.lang === 'ar' ? 'ar' : 'en' }, event: 'reseeded' }
  } catch (e) {
    return { state: initialSeed, event: 'unreadable' }
  }
}

/** The stored snapshot, parsed, or null (missing or unreadable). Read at save time, never cached. */
function readStored(ls) {
  try {
    const raw = ls.getItem(STORAGE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch (e) { return null }
}

/**
 * Writes the records of the demo state. On a quota error, retries without embedded file previews.
 *
 * The session (user, token, authRev) is NOT taken from `s` when a snapshot of the same seed is stored: the stored
 * session is kept as it is. Sessions change only through saveSessionNow (sign-in, registration, sign-out, profile),
 * which writes them synchronously first. This is what stops a tab with an outdated session in memory from undoing
 * another tab's sign-out, or from erasing another tab's newer sign-in, when it saves an unrelated change. It also
 * covers "remember me" off: a tab that is a guest only because the stored session belongs to another tab keeps
 * that session in storage.
 *
 * - No snapshot stored yet (first visit, or after a demo reset): `s` is written as it is.
 * - Stored snapshot from a LATER seed day: nothing is written (this tab was opened on an earlier day and holds
 *   outdated sample data; the next reload re-seeds it). Returns true: there is nothing to save.
 * - Stored snapshot from an earlier day or another seed revision: replaced by `s` (the existing daily re-seed).
 * The second option `tabSession` of earlier builds is accepted and ignored: the rule above covers it.
 */
export function saveDemoState(s, { storage } = {}) {
  const ls = store(storage)
  if (!ls) return false
  const stored = readStored(ls)
  if (stored && typeof stored.seedDate === 'string' && typeof s.seedDate === 'string') {
    if (stored.seedDate > s.seedDate) return true
    if (stored.seedDate === s.seedDate && stored.seedRev === s.seedRev) {
      s = { ...s, user: stored.user || null, token: stored.user ? stored.token || null : null, authRev: stored.authRev !== undefined ? stored.authRev : s.authRev }
    }
  }
  try {
    ls.setItem(STORAGE_KEY, JSON.stringify(s))
    return true
  } catch (e) {
    try {
      ls.setItem(STORAGE_KEY, JSON.stringify({ ...s, reports: (s.reports || []).map(r => ({ ...r, fileUrl: '' })) }))
      return true
    } catch (err) {
      return false
    }
  }
}

/**
 * Writes only the session into the stored snapshot, synchronously. Used by sign-in, registration and sign-out so
 * the stored session matches the screen immediately (D-2 / session stability), not one render later.
 */
export function saveSessionNow(user, token, { storage } = {}) {
  const ls = store(storage)
  if (!ls) return false
  try {
    const raw = ls.getItem(STORAGE_KEY)
    if (!raw) return false
    const parsed = JSON.parse(raw)
    ls.setItem(STORAGE_KEY, JSON.stringify({ ...parsed, user: user || null, token: user ? token : null, authRev: AUTH_REV }))
    return true
  } catch (e) {
    return false
  }
}

export function clearDemoState({ storage } = {}) {
  const ls = store(storage)
  try { if (ls) ls.removeItem(STORAGE_KEY) } catch (e) { /* storage unavailable */ }
}
