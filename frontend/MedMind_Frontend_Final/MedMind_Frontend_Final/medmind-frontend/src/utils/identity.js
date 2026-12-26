// Session identity resolution (plain JS, no React, so it is unit-testable).
//
// The ids come from the session user:
//   - demo mode: DEMO_ACCOUNTS carries patientId / staffId / orgId (data/mockAdmin.js)
//   - live mode: the login response or GET /api/v1/auth/me, mapped to camelCase by apiClient
//
// No session = a guest (final phase, D-2): no role, no patient, staff or tenant ids. Earlier builds
// treated a missing session as the demo patient, which gave every visitor that patient's record.
//
// When a signed-in demo session carries no ids at all, the demo fallbacks below keep the portals open
// instead of rendering an empty screen. They are never used to stand in for a live session:
// outside demo mode a missing id stays missing rather than showing another person's record.
import { DEMO_ACCOUNTS } from '../data/mockAdmin.js'
import { DEMO_PATIENT_ID, DEMO_DOCTOR_ID, DEMO_ORG_ID } from '../data/identity.js'
import { USE_MOCK } from '../services/apiClient.js'

export const FALLBACK_PATIENT_ID = DEMO_PATIENT_ID
export const FALLBACK_DOCTOR_ID = DEMO_DOCTOR_ID
export const FALLBACK_ORG_ID = DEMO_ORG_ID

export const GUEST_IDENTITY = Object.freeze({
  user: null, roleKey: 'guest', name: '', patientId: null, staffId: null, doctorId: null, orgId: null,
  isPatient: false, isDoctor: false, isStaff: false, isGuest: true
})

export function resolveIdentity(user) {
  if (!user || !user.roleKey) return GUEST_IDENTITY
  const roleKey = user.roleKey
  const account = DEMO_ACCOUNTS.find(a => a.roleKey === roleKey)
  const isPatient = roleKey === 'patient'
  const isStaff = !isPatient

  const patientId = user?.patientId || (isPatient ? account?.patientId ?? (USE_MOCK ? FALLBACK_PATIENT_ID : null) : null)
  const staffId = user?.staffId || (isStaff ? account?.staffId ?? (USE_MOCK ? FALLBACK_DOCTOR_ID : null) : null)
  const orgId = user?.orgId ?? account?.orgId ?? (isStaff && !account && USE_MOCK ? FALLBACK_ORG_ID : null)

  return {
    user: user || null,
    roleKey,
    name: user?.name || account?.name || '',
    patientId,
    staffId,
    // Convenience alias: the doctor portal scopes everything by the doctor's own staff id.
    doctorId: roleKey === 'doctor' ? staffId : null,
    orgId: orgId || null,
    isPatient,
    isDoctor: roleKey === 'doctor',
    isStaff,
    isGuest: false
  }
}
