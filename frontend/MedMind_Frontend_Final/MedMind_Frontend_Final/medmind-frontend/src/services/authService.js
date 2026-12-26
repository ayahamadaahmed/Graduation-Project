// MedMind Authentication Service Adapter
// Proposed backend contracts:
// POST /api/v1/auth/token (OAuth2 password grant -> { access_token, token_type, role, user })
// POST /api/v1/auth/register (patient registration -> { status, patient_id, user })
// POST /api/v1/auth/forgot-password (reset dispatch -> { status })
// GET  /api/v1/auth/me (current session user)

import { apiPost, apiGet, setToken, USE_MOCK, delay } from './apiClient.js'
import { ALL_DEMO_ACCOUNTS } from '../data/mockAdmin.js'
import { checkCredentials } from './session.js'

// The session user shape the UI reads its identity from (hooks/useCurrentUser.js).
// Accepts either casing because the API may still answer in snake_case.
export const sessionUser = user => {
  if (!user) return null
  return {
    ...user,
    patientId: user.patientId ?? user.patient_id ?? null,
    staffId: user.staffId ?? user.staff_id ?? null,
    orgId: user.orgId ?? user.org_id ?? null
  }
}

export async function login(email, password) {
  if (USE_MOCK) {
    await delay(null, 300)
    // Same client-side check as the app's sign-in (services/session.js): unknown e-mail and wrong password are refused.
    // Registered demo accounts live in the demo state, so this adapter only knows the built-in demo accounts.
    const res = checkCredentials(email, password, { demoAccounts: ALL_DEMO_ACCOUNTS })
    if (!res.ok) throw new Error('The e-mail or password is incorrect.')
    const user = res.account
    const accessToken = `mock-jwt-${user.roleKey}-${Date.now()}`
    setToken(accessToken)
    return { accessToken, tokenType: 'Bearer', user: sessionUser(user) }
  }
  const res = await apiPost('/api/v1/auth/token', { username: email, password })
  setToken(res.accessToken)
  return { ...res, user: sessionUser(res.user) }
}

export async function register(formData) {
  if (USE_MOCK) {
    await delay(null, 400)
    return {
      status: 'success',
      patientId: 'P-' + Math.floor(1000 + Math.random() * 9000),
      message: 'Patient registered successfully in demo mode'
    }
  }
  const res = await apiPost('/api/v1/auth/register', formData)
  return { ...res, user: sessionUser(res.user) }
}

export async function forgotPassword(email) {
  if (USE_MOCK) {
    await delay(null, 300)
    return { status: 'success', message: 'Reset token dispatched to ' + email }
  }
  return apiPost('/api/v1/auth/forgot-password', { email })
}

// Demo mode has no server session to ask: the demo session lives in the demo state (context/DemoContext.jsx),
// so this adapter reports no user rather than a default account (final phase, D-2).
// The live app reads the session user from the login response or GET /api/v1/auth/me.
export async function getCurrentUser() {
  if (USE_MOCK) return null
  return sessionUser(await apiGet('/api/v1/auth/me'))
}

export async function logout() {
  setToken(null)
  return { status: 'signed-out' }
}
