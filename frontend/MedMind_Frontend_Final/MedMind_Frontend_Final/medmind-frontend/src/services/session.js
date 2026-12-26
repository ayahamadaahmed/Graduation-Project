// MedMind demo session rules (final frontend phase · D-2 / D-3).
//
// Plain JS, no React, unit-tested under Node. DemoContext owns the session state; this module decides:
//   - who may sign in (demo accounts or accounts registered in this browser) and with which password;
//   - what a stored session is allowed to become after a reload (re-resolved against the known accounts,
//     password stripped, ids taken from the account — never trusted from storage);
//   - the shape of the account object kept in the session (no password, no credential digest).
//
// THIS IS A CLIENT-SIDE SIMULATION, NOT SECURITY. Everything runs in the browser and is readable in
// localStorage. Registered passwords are kept only as a non-cryptographic digest so the plain text is not
// stored; that is a courtesy for a demo, not protection. A real deployment authenticates on the server
// (handover: FINAL_BACKEND_AND_AI_INTEGRATION_HANDOVER.md).

import { roleKeyOf } from './adminPolicy.js'

// Bumped when the meaning of a stored session changes. A stored demo snapshot without this marker comes from a
// build that started every browser signed in as the demo patient (D-2): its data is kept, its session is not.
export const AUTH_REV = 2

export const SESSION_ERRORS = Object.freeze({
  missing: 'missing',
  unknown: 'unknown-account',
  wrong: 'wrong-password',
  duplicate: 'email-taken',
  invalidEmail: 'invalid-email',
  weakPassword: 'weak-password'
})

const lower = v => String(v || '').trim().toLowerCase()
export const EMAIL_RE = /^\S+@\S+\.\S+$/
export const REGISTER_PASSWORD_MIN = 10

/** The account object a session may hold: everything except secrets. */
export function publicAccount(acc) {
  if (!acc) return null
  // eslint-disable-next-line no-unused-vars
  const { password, digest, ...rest } = acc
  return rest
}

/**
 * Demo-only digest of a registered password (FNV-1a, 32-bit, salted with the e-mail). It only avoids writing the
 * typed password into localStorage in plain text. It is NOT a password hash and offers no protection.
 */
export function demoDigest(email, password) {
  const text = `${lower(email)}\u0000${String(password || '')}`
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return 'fnv1a-demo:' + h.toString(16).padStart(8, '0')
}

/** A patient account registered in this browser, as a session account (no secrets). */
export function registeredAccount(cred, { users = [], patients = [] } = {}) {
  if (!cred || !cred.patientId) return null
  const email = lower(cred.email)
  const u = users.find(x => lower(x.email) === email)
  const p = patients.find(x => x.id === cred.patientId)
  const name = (p && p.name) || (u && u.name) || cred.name || ''
  return {
    roleKey: 'patient',
    role: 'Patient',
    name,
    email: cred.email,
    phone: (p && p.phone) || cred.phone || '',
    patientId: cred.patientId,
    staffId: null,
    orgId: null,
    registered: true,
    avatar: name.split(/\s+/).filter(Boolean).map(x => x[0]).join('').slice(0, 2).toUpperCase()
  }
}

/**
 * Credential check. Accepts a demo account with its demo password, or an account registered in this browser
 * with the password chosen at registration. Unknown accounts and wrong passwords are refused alike (the caller
 * shows one message for both, so the form does not reveal which e-mails exist).
 * ctx: { demoAccounts, credentials: { [email]: { email, digest, patientId } }, users, patients }
 */
export function checkCredentials(email, password, ctx = {}) {
  const key = lower(email)
  if (!key || !password) return { ok: false, error: SESSION_ERRORS.missing }
  const demo = (ctx.demoAccounts || []).find(a => lower(a.email) === key)
  if (demo) {
    if (String(password) !== String(demo.password)) return { ok: false, error: SESSION_ERRORS.wrong }
    return { ok: true, account: publicAccount(demo), source: 'demo' }
  }
  const cred = (ctx.credentials || {})[key]
  if (cred) {
    if (demoDigest(key, password) !== cred.digest) return { ok: false, error: SESSION_ERRORS.wrong }
    const account = registeredAccount(cred, ctx)
    return account ? { ok: true, account, source: 'registered' } : { ok: false, error: SESSION_ERRORS.unknown }
  }
  return { ok: false, error: SESSION_ERRORS.unknown }
}

/**
 * The session account after a platform-admin role change: the account list decides the workspace at sign-in
 * (existing behaviour, kept). Returns the account unchanged when no change applies.
 */
export function applyAccountRole(account, users = []) {
  if (!account) return null
  const acct = users.find(u => lower(u.email) === lower(account.email))
  const key = acct ? roleKeyOf(acct.role) : null
  return key && key !== account.roleKey ? { ...account, roleKey: key, role: acct.role } : account
}

/**
 * What a stored session may become after a reload. The stored user is matched by e-mail against the known
 * accounts; ids, role and tenant come from the account, never from storage. A stored role is kept only when it
 * is the account's own role or the role the platform admin has since given the account (so a signed-in user whose
 * role was changed keeps seeing "role changed" instead of silently switching workspace). Unknown → guest.
 */
export function restoreSessionUser(stored, ctx = {}) {
  if (!stored || typeof stored !== 'object' || !stored.email) return null
  // "Remember me" unticked: the session lives only as long as the browser tab that signed in (ctx.tabSession).
  if (stored.ephemeral && !ctx.tabSession) return null
  const key = lower(stored.email)
  const demo = (ctx.demoAccounts || []).find(a => lower(a.email) === key)
  let base = null
  if (demo) base = publicAccount(demo)
  else if ((ctx.credentials || {})[key]) base = registeredAccount(ctx.credentials[key], ctx)
  if (!base) return null
  const acct = (ctx.users || []).find(u => lower(u.email) === key)
  const listed = acct ? roleKeyOf(acct.role) : null
  const restored = stored.roleKey === base.roleKey ? base
    : listed && stored.roleKey === listed ? { ...base, roleKey: listed, role: acct.role }
      : base
  // Profile edits made in the session (phone) survive a reload; nothing else is taken from storage.
  const withPhone = typeof stored.phone === 'string' && stored.phone ? { ...restored, phone: stored.phone } : restored
  return stored.ephemeral ? { ...withPhone, ephemeral: true } : withPhone
}

export const sessionToken = (account, stamp = Date.now()) => (account ? `mock-jwt-token-${account.roleKey}-${stamp}` : null)

/**
 * Load-time migration of a stored demo snapshot (already known to be from today and this seed revision).
 * Keeps every record. Drops a session written by a build before AUTH_REV, and re-resolves any other stored
 * session through restoreSessionUser.
 */
export function migrateStoredSession(parsed, ctx = {}) {
  if (!parsed || typeof parsed !== 'object') return { user: null, token: null, authRev: AUTH_REV, migrated: false }
  if (parsed.authRev !== AUTH_REV) return { user: null, token: null, authRev: AUTH_REV, migrated: !!parsed.user }
  const user = restoreSessionUser(parsed.user, { ...ctx, credentials: parsed.credentials || {}, users: parsed.users || ctx.users || [], patients: parsed.patients || ctx.patients || [] })
  const token = user ? (typeof parsed.token === 'string' && parsed.token ? parsed.token : sessionToken(user)) : null
  return { user, token, authRev: AUTH_REV, migrated: !!parsed.user && !user }
}

/**
 * Patient self-registration (demo-only form, DEC-03 A). Validates the e-mail is new and the password is long
 * enough, and returns the credential record to store. The caller creates the patient record.
 */
export function buildRegistration(form = {}, ctx = {}) {
  const email = String(form.email || '').trim()
  const key = lower(email)
  if (!EMAIL_RE.test(email)) return { ok: false, error: SESSION_ERRORS.invalidEmail }
  if (String(form.password || '').length < REGISTER_PASSWORD_MIN) return { ok: false, error: SESSION_ERRORS.weakPassword }
  const taken = (ctx.demoAccounts || []).some(a => lower(a.email) === key) ||
    (ctx.users || []).some(u => lower(u.email) === key) ||
    !!(ctx.credentials || {})[key]
  if (taken) return { ok: false, error: SESSION_ERRORS.duplicate }
  return { ok: true, key, credential: { email, digest: demoDigest(key, form.password), createdAt: ctx.at || new Date().toISOString() } }
}

/** Where to go after sign-in: back to the protected page that sent the user here, if it is in their portal. */
export function landingFor(account, from) {
  if (!account) return '/login'
  const home = `/${account.roleKey}`
  const path = typeof from === 'string' ? from : from && typeof from.pathname === 'string' ? from.pathname + (from.search || '') : ''
  if (path && (path === home || path.startsWith(home + '/') || path.startsWith(home + '?'))) return path
  return home
}
