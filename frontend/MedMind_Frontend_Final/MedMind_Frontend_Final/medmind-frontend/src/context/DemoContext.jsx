import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { seedAppointments } from '../data/mockAppointments'
import { seedReports } from '../data/mockReports'
import { seedAvailability } from '../data/mockAvailability'
import { seedUsers, ALL_DEMO_ACCOUNTS, REVIEWER_ADD_ON } from '../data/mockAdmin'
import { providers as initialProviders } from '../data/mockProviders'
import { patients as initialPatients } from '../data/mockPatients'
import { m, conflicts, freeSlots, TODAY } from '../utils/slots'
import { todayISO } from '../utils/dates'
import { DEMO_PATIENT_ID } from '../data/identity'
import { setFormatLang } from '../utils/format'
import { setToken, setUnauthorizedHandler } from '../services/apiClient'
import { buildRequest, applyCancel, applyReschedule, isLabProvider } from '../services/bookingService'
import { nowTime } from '../utils/dates'
import { mergeOrgs } from '../utils/orgs'
import { applyTransition as applyApptTransition, applyStaffCancel, applyStaffReschedule, buildWalkIn, noteEncounterOk } from '../services/appointmentLifecycle'
import { resolveIdentity } from '../utils/identity'
import { doctors as initialDoctors } from '../data/mockProviders'
import { buildEscalation, applyTransition, findActiveEscalation, seedEscalations, ESC_STATUS } from '../services/escalationService'
import {
  applyCollect, applyStartProcessing, buildResultDraft, applyDraftUpdate, applySubmit, applyReview, applyRelease,
  applyUploadReview, markResulted
} from '../services/labWorkflow'
import { staffAccess, originOf, ORIGIN, validateUpload, applyStaffUploadReview, applyAIRelease, applyNoteRelease } from '../services/recordAccess'
import {
  roleKeyOf, buildInvite, applyStatusChange, applyRoleChange, applyAddOn, validateBranch, checkBranchStatus, checkDoctorStatus,
  checkServiceToggle, checkReason
} from '../services/adminPolicy'
import { markSeen } from '../services/notificationService'
import { upsertConversation, removeConversation, clearConversations } from '../services/conversationService'
import { AUTH_REV, checkCredentials, applyAccountRole, sessionToken, buildRegistration, SESSION_ERRORS } from '../services/session'
import { determinePreparation, applyPrepTask, checkPrepUpload } from '../services/preparationService'
import { simulatePayment, PAY_OUTCOME } from '../services/paymentSimulation'
import { validatePrepSettings } from '../services/preparationPolicy'
import { SEED_REV, STORAGE_KEY, loadDemoState, saveDemoState, saveSessionNow, clearDemoState, tabSessionAlive, markTabSession } from '../services/demoStore'

const initialSeed = {
  // Day the demo state was seeded. Stored state from an earlier day is discarded so
  // "today's appointments" and the bookable dates stay true.
  seedDate: TODAY,
  seedRev: SEED_REV,
  // Session marker (services/session.js). Every browser starts as a guest: nobody is signed in until they
  // sign in with a demo account or an account registered in this browser (D-2).
  authRev: AUTH_REV,
  appointments: seedAppointments,
  reports: seedReports,
  notes: [],
  audit: [
    { id: 1, time: '09:00', user: 'System', role: 'Platform', action: 'Platform initialized', resource: 'Core services', result: 'Success' }
  ],
  user: null,
  token: null,
  // Demo-only credentials of patients registered in this browser: { [email]: { email, digest, patientId } }.
  // A non-cryptographic digest, never the typed password (services/session.js). Not security.
  credentials: {},
  availability: seedAvailability,
  blocked: [],
  users: seedUsers,
  patients: initialPatients,
  customOrgs: [],
  orgEdits: {},
  // Provider-admin changes to doctor profiles (Phase 2B Final): { [doctorId]: { status, reason, at, by } }.
  doctorEdits: {},
  // Front-desk requests raised from the patient assistant (Phase 2A). Shared by the patient and
  // reception portals through this demo state; nothing is sent outside the browser.
  escalations: seedEscalations(TODAY, 'pr1', initialProviders.find(p => p.id === 'pr1')?.name),
  // Phase 3B: which derived in-app notifications each account has read ({ [email]: [ids] }) and the
  // patient assistant's conversation history ({ [patientId]: [conversation] }). Local demo state only.
  notifSeen: {},
  conversations: {},
  // Final phase: pre-visit preparation records ({ [appointmentId]: PrepRecord }, stored when the front desk confirms
  // a visit) and the SIMULATED payment ledger (attempts; no money, no card data). Readiness is derived, not stored.
  preparation: {},
  payments: [],
  lang: 'en' // 'en' (LTR) or 'ar' (RTL)
}

const Ctx = createContext(null)
export const useDemo = () => useContext(Ctx)

const log = (st, action, resource, result = 'Success') => ({
  ...st,
  audit: [
    {
      id: Date.now() + Math.random(),
      at: new Date().toISOString(),
      time: new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' }),
      user: st.user?.name || 'Guest User',
      role: st.user?.role || 'Guest',
      // Tenant of the actor, so a provider console shows only its own organisation's activity.
      orgId: st.user?.orgId || null,
      action,
      resource: String(resource || '-'),
      result
    },
    ...st.audit
  ]
})

const ovl = (a, b) =>
  a.kind === b.kind &&
  a.doctorId === b.doctorId &&
  a.enabled &&
  b.enabled &&
  a.days.some(d => b.days.includes(d)) &&
  m(a.start) < m(b.end) &&
  m(b.start) < m(a.end)

const checkRule = (r, list, ignore) => {
  if (!r.days || !r.days.length) return 'Select at least one day'
  if (m(r.end) <= m(r.start)) return 'End time must be after start time'
  if (r.kind === 'work') {
    if (!(r.duration >= 10 && r.duration <= 120)) return 'Duration must be 10-120 minutes'
    if (m(r.end) - m(r.start) < r.duration) return 'Window is shorter than one appointment'
  }
  if (list.some(x => x.id !== ignore && ovl(x, r))) return 'Overlaps an existing ' + r.kind + ' rule'
  return null
}

export function DemoProvider({ children }) {
  // Records from today's snapshot are kept; the stored session is re-resolved against the known accounts, and a
  // session saved by an earlier build that signed every browser in automatically is dropped (services/demoStore).
  const [s, setS] = useState(() => {
    const { state, event } = loadDemoState(initialSeed, { today: TODAY, ctx: { demoAccounts: ALL_DEMO_ACCOUNTS, tabSession: tabSessionAlive() } })
    if (event === 'reseeded') console.info('MedMind demo data re-seeded for', TODAY)
    if (event === 'session-dropped') console.info('MedMind: the stored demo session was not restored. Sign in again.')
    return state
  })

  // The API client reads the token from localStorage; keep both in step.
  useEffect(() => {
    setToken(s.token)
  }, [s.token])

  // 401/403 from the API ends the session and sends the user back to the sign-in screen.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      saveSessionNow(null, null)
      setS(st => ({ ...st, user: null, token: null }))
      if (typeof window !== 'undefined') window.location.assign('/login?reason=session-expired')
    })
    return () => setUnauthorizedHandler(null)
  }, [])

  setFormatLang(s.lang)

  // Sync RTL / LTR document attributes when language changes
  useEffect(() => {
    const dir = s.lang === 'ar' ? 'rtl' : 'ltr'
    document.documentElement.dir = dir
    document.documentElement.lang = s.lang
  }, [s.lang])

  // Cross-tab consistency (session-stability patch). When another tab of this browser changes the stored demo
  // (sign-in, sign-out, or any record), this tab re-reads it through loadDemoState, the same rules as a reload:
  // records are taken over and the stored session is re-resolved for this tab ("remember me" off stays per tab).
  // A snapshot from another day or seed revision, or an unreadable one, is not taken over. The state taken over
  // is not written back (it came from storage), which also prevents tabs from echoing each other.
  const adopted = useRef(null)
  useEffect(() => {
    const onStorage = e => {
      if (e.key !== STORAGE_KEY || !e.newValue || e.storageArea !== window.localStorage) return
      const { state, event } = loadDemoState(initialSeed, { today: TODAY, ctx: { demoAccounts: ALL_DEMO_ACCOUNTS, tabSession: tabSessionAlive() } })
      if (event !== 'restored' && event !== 'session-dropped') return
      adopted.current = state
      setS(state)
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  // Saves records only; the stored session is changed solely by saveSessionNow (services/demoStore).
  useEffect(() => {
    if (s === adopted.current) return
    if (!saveDemoState(s)) console.error('MedMind: the demo state could not be saved in this browser.')
  }, [s])

  const upd = (fn, action, res, result) => setS(st => log(fn(st), action, res, result))

  const tryChange = (next, action, res) => {
    const before = conflicts(s)
    const nw = conflicts({ ...s, ...next }).filter(x => !before.includes(x))
    if (nw.length) {
      return {
        ok: false,
        error: 'This would leave booked appointments without availability (' + nw.join(', ') + '). Reschedule or cancel them first.'
      }
    }
    setS(st => log({ ...st, ...next }, action, res))
    return { ok: true }
  }

  // The signed-in demo user as an actor for the mock rules: role, tenant and ids from the demo identity,
  // plus two facts read from the current shared state (so an administrator's change applies at once):
  //   labDesk  — a receptionist whose organisation is a laboratory (lab bookings are checked in there);
  //   reviewer — lab staff holding the diagnostic_reviewer add-on on an active account (four-eyes release).
  const actorOf = (user, st = s) => {
    const id = resolveIdentity(user)
    const email = String(user?.email || '').toLowerCase()
    const acct = email ? (st.users || []).find(u => String(u.email || '').toLowerCase() === email) : null
    const org = id.orgId ? mergeOrgs(initialProviders, st).find(p => p.id === id.orgId) : null
    // Admin changes take effect on the next action, not only at the next sign-in: a suspended account, staff of a
    // suspended provider, or a session whose role was changed by the platform admin has no permissions.
    const acctKey = acct ? roleKeyOf(acct.role) : null
    const blocked = !user ? null
      : acct && acct.status !== 'Active' ? 'account-suspended'
        : org && id.roleKey !== 'patient' && org.status !== 'Active' ? 'provider-suspended'
          : acctKey && acctKey !== id.roleKey ? 'role-changed' : null
    return {
      role: blocked ? 'blocked' : id.roleKey, blocked, email, orgId: id.orgId, staffId: id.staffId, patientId: id.patientId, name: user?.name || id.name || id.roleKey,
      labDesk: id.roleKey === 'reception' && isLabProvider(org),
      reviewer: id.roleKey === 'lab' && !!acct && acct.status === 'Active' && (acct.addOns || []).includes(REVIEWER_ADD_ON)
    }
  }

  // Permission refusals are written to the audit trail as 'Blocked' (frontend demo only).
  const DENIED = ['role-not-allowed', 'other-provider', 'not-your-appointment', 'not-your-patient', 'not-your-report', 'not-your-note',
    'self-review-not-allowed', 'reviewer-role-required', 'no-access', 'platform-admin-allowlist', 'cannot-change-own-account', 'not-authorised',
    'role-escalation', 'patient-account-fixed', 'doctor-profile-required', 'last-platform-admin']

  // Validate against the current state, then again inside the update (a stale screen or a double click
  // cannot apply an operation twice). compute(st, actor) → { ok, ... }; apply(st, result) → next state.
  const mutate = (compute, apply, action, resource) => {
    const actor = actorOf(s.user)
    const res = compute(s, actor)
    if (!res.ok) {
      if (DENIED.includes(res.error)) setS(st => log(st, `Refused: ${action} (${res.error})`, typeof resource === 'function' ? '-' : resource, 'Blocked'))
      return res
    }
    setS(st => {
      const again = compute(st, actorOf(st.user, st))
      if (!again.ok) return st
      return log(apply(st, again), action, typeof resource === 'function' ? resource(again) : resource)
    })
    return res
  }
  const orgsOf = st => mergeOrgs(initialProviders, st)
  // A refused action is returned to the caller and written to the audit trail as Blocked.
  const refuse = (action, error, resource) => { setS(st => log(st, `Refused: ${action} (${error})`, resource, 'Blocked')); return { ok: false, error } }
  // Doctor schedule rules: the doctor edits their own (2B.2 behaviour; who should edit hours is DEC-06).
  const ownSchedule = doctorId => { const a = actorOf(s.user); return a.role === 'doctor' && !!doctorId && a.staffId === doctorId }
  // Teleconsult recording flags: only a participant of the visit (its patient or its doctor).
  const visitParticipant = id => { const a = actorOf(s.user); const ap = s.appointments.find(x => x.id === id); return !!ap && ((a.role === 'patient' && ap.patientId === a.patientId) || (a.role === 'doctor' && ap.doctorId === a.staffId)) }
  const putReport = (st, rec) => ({ ...st, reports: st.reports.map(r => (r.id === rec.id ? rec : r)) })
  // GP §3.3.3: when a visit is confirmed, its preparation steps are determined from the provider's policy and stored.
  // Idempotent — a visit confirmed again after a patient reschedule keeps its record, progress and payments.
  const withPreparation = (st, appt) => {
    const det = determinePreparation(appt, { orgs: mergeOrgs(initialProviders, st), doctors: initialDoctors, existing: (st.preparation || {})[appt.id] })
    if (!det.ok || !det.created) return st
    return log({ ...st, preparation: { ...(st.preparation || {}), [appt.id]: det.record } }, 'Pre-visit preparation steps set from the provider policy (demo)', appt.id)
  }
  const putAppt = (st, rec) => ({ ...st, appointments: st.appointments.map(a => (a.id === rec.id ? rec : a)) })
  // AI documentation drafts are decided only by the doctor who held the visit (AI can never sign).
  const aiGuard = reportId => {
    const me = actorOf(s.user)
    const r = s.reports.find(x => x.id === reportId)
    if (!r || originOf(r) !== ORIGIN.AI) return { ok: false, error: 'not-found' }
    if (me.role !== 'doctor' || r.doctorId !== me.staffId) {
      setS(st => log(st, 'Refused: AI draft decision (not-your-report)', reportId, 'Blocked'))
      return { ok: false, error: 'not-your-report' }
    }
    return { ok: true }
  }

  const api = {
    ...s,
    // The signed-in user as the mock rules see them (role, tenant, ids, labDesk, reviewer).
    actor: actorOf(s.user),

    // Language switcher
    toggleLang: () => {
      const next = s.lang === 'en' ? 'ar' : 'en'
      setS(st => ({ ...st, lang: next }))
    },
    setLang: lang => setS(st => ({ ...st, lang })),

    // Authentication (client-side simulation — services/session.js). Returns { ok, user } or
    // { ok: false, code, error }. `code` is stable for the screens; `error` is an English fallback.
    // Wrong password and unknown account get the same answer, so the form does not reveal which e-mails exist.
    loginWithCredentials: (email, password, { onlyRole, remember = true } = {}) => {
      const check = checkCredentials(email, password, { demoAccounts: ALL_DEMO_ACCOUNTS, credentials: s.credentials || {}, users: s.users || [], patients: s.patients || [] })
      if (!check.ok) {
        if (check.error === SESSION_ERRORS.missing) return { ok: false, code: 'missing', error: 'Enter your e-mail and password.' }
        setS(st => log(st, 'Sign-in refused: e-mail or password incorrect', String(email || '').trim().toLowerCase() || '-', 'Blocked'))
        return { ok: false, code: 'invalid-credentials', error: 'The e-mail or password is incorrect.' }
      }
      const found = check.account
      // The platform console accepts platform operators only (PA-08); checked after the password, so a wrong
      // password never reveals which role an e-mail belongs to.
      if (onlyRole && found.roleKey !== onlyRole) return { ok: false, code: 'role-not-allowed', error: 'This account cannot open this console.' }
      // Platform administration takes effect at sign-in (demo): a suspended account, or staff of a
      // suspended provider, cannot open a workspace (PA-03 "Staff sign-in is blocked").
      const acct = (s.users || []).find(u => String(u.email || '').toLowerCase() === found.email.toLowerCase())
      if (acct && acct.status !== 'Active') {
        setS(st => log(st, 'Sign-in refused: account suspended', found.email, 'Blocked'))
        return { ok: false, error: 'This account is suspended. Contact your administrator.', code: 'account-suspended' }
      }
      const org = found.orgId ? mergeOrgs(initialProviders, s).find(o => o.id === found.orgId) : null
      if (org && org.status !== 'Active') {
        setS(st => log(st, 'Sign-in refused: provider suspended', found.email, 'Blocked'))
        return { ok: false, error: 'Your organisation is suspended on MedMind. Staff sign-in is blocked until it is activated again.', code: 'provider-suspended' }
      }
      // The account's current role (a platform-admin role change) decides the workspace at sign-in.
      // "Remember me" unticked: the session ends with this browser tab (services/session.js).
      const role = applyAccountRole(found, s.users || [])
      const signedIn = remember ? role : { ...role, ephemeral: true }
      markTabSession(!remember)
      const token = sessionToken(signedIn)
      setToken(token)
      saveSessionNow(signedIn, token)
      setS(st => log({ ...st, user: signedIn, token, authRev: AUTH_REV }, 'Authenticated with credentials', found.email))
      return { ok: true, user: signedIn }
    },

    // Demo-only self-registration (DEC-03 A): creates a sample patient record and an account that can sign in
    // and out again in this browser. Refuses an e-mail that already has an account.
    registerPatient: formData => {
      const reg = buildRegistration(formData, { demoAccounts: ALL_DEMO_ACCOUNTS, users: s.users || [], credentials: s.credentials || {} })
      if (!reg.ok) return { ok: false, code: reg.error }
      const newId = 'P-' + (s.patients.reduce((mx, p) => { const n = /^P-(\d+)$/.exec(String(p.id)); return n ? Math.max(mx, Number(n[1])) : mx }, 1000) + 1)
      const newPatient = {
        id: newId,
        name: formData.name,
        nationalId: formData.nationalId || '30101010100000',
        dob: formData.dob,
        gender: formData.gender,
        bloodType: formData.bloodType || 'Unknown',
        governorate: formData.governorate || 'Cairo',
        district: formData.district || 'Downtown',
        phone: formData.phone,
        email: formData.email,
        orgIds: ['pr1'],
        allergies: formData.allergies ? [formData.allergies] : ['None recorded'],
        conditions: formData.conditions ? [formData.conditions] : [],
        medications: [],
        insurance: {
          provider: 'Egyptian Universal Health Insurance',
          policyNumber: 'UHI-NEW-' + Math.floor(10000 + Math.random() * 90000),
          status: 'Active'
        },
        history: [{ date: todayISO(), text: 'Account registered on MedMind platform' }]
      }

      const userAccount = {
        roleKey: 'patient',
        role: 'Patient',
        name: formData.name,
        email: reg.credential.email,
        phone: formData.phone,
        // The new patient's own record, so the portal opens on their EHR, not a demo patient's.
        patientId: newId,
        staffId: null,
        orgId: null,
        registered: true,
        avatar: formData.name.split(' ').map(x => x[0]).join('').slice(0, 2).toUpperCase()
      }
      const credential = { ...reg.credential, patientId: newId }
      const nextUserId = list => 'U-' + (list.reduce((mx, u) => { const n = /^U-(\d+)$/.exec(String(u.id)); return n ? Math.max(mx, Number(n[1])) : mx }, 0) + 1)

      const token = sessionToken(userAccount)
      setToken(token)
      saveSessionNow(userAccount, token)
      setS(st => {
        // Re-checked inside the update: a double submit cannot create two accounts for one e-mail.
        if ((st.credentials || {})[reg.key]) return st
        return log({
          ...st,
          patients: [...st.patients, newPatient],
          users: [...st.users, {
            id: nextUserId(st.users),
            name: formData.name,
            email: reg.credential.email,
            role: 'Patient',
            orgId: null,
            status: 'Active',
            last: 'Just now'
          }],
          credentials: { ...(st.credentials || {}), [reg.key]: credential },
          user: userAccount,
          token,
          authRev: AUTH_REV
        }, 'Patient self-registration (demo)', newId)
      })

      return { ok: true, user: userAccount, patient: newPatient }
    },

    logout: () => {
      setToken(null)
      saveSessionNow(null, null)
      markTabSession(false)
      setS(st => log({ ...st, user: null, token: null }, 'User logged out', 'Session terminated'))
    },

    // Profile edits change the signed-in user's own session only (phone). Nothing happens without a session.
    updateUserProfile: updates => {
      if (!s.user) return { ok: false, error: 'not-signed-in' }
      const phone = typeof updates?.phone === 'string' ? updates.phone.trim().slice(0, 30) : undefined
      // The session is stored only through saveSessionNow, so the edited session is written there first.
      if (phone !== undefined) saveSessionNow({ ...s.user, phone }, s.token)
      setS(st => (st.user ? log({ ...st, user: { ...st.user, ...(phone !== undefined ? { phone } : {}) } }, 'Profile updated', st.user.email) : st))
      return { ok: true }
    },

    // Appointment Booking & Management
    // (The unchecked legacy writers book / setStatus / rescheduleAppointment were removed in Phase 2B Final:
    // no screen used them and they bypassed the booking and lifecycle rules.)

    // Patient booking request (Phase 2B.1). Saved as 'Pending': the patient app never confirms a booking;
    // the front desk confirms it (F-10). Re-validated inside the state update so a double submit or a
    // slot taken in the meantime cannot create a second record. Local demo only — not a server check.
    requestBooking: input => {
      const me = actorOf(s.user)
      if (me.role !== 'patient' || !input || input.patientId !== me.patientId) return refuse('booking request', 'not-your-appointment', input?.patientId)
      const opts = { today: TODAY, now: nowTime(), providers: mergeOrgs(initialProviders, s) }
      const res = buildRequest(s, input, opts)
      if (!res.ok) return res
      let saved = res
      setS(st => {
        const again = buildRequest(st, input, opts)
        if (!again.ok) { saved = again; return st }
        saved = again
        return log({ ...st, appointments: [...st.appointments, again.record] }, 'Booking request saved (patient app, demo)', again.record.id)
      })
      return res
    },

    cancelAppointment: (id, reason, by = 'Patient') => {
      // A patient may only change their own appointments (demo scoping, Phase 2B.2).
      if (by === 'Patient' && s.appointments.find(a => a.id === id)?.patientId !== actorOf(s.user).patientId) return { ok: false, error: 'not-your-appointment' }
      const res = applyCancel(s.appointments.find(a => a.id === id), { reason, by, today: TODAY })
      if (!res.ok) return res
      setS(st => {
        const cur = st.appointments.find(a => a.id === id)
        const again = applyCancel(cur, { reason, by, today: TODAY })
        if (!again.ok) return st
        return log({ ...st, appointments: st.appointments.map(a => (a.id === id ? again.record : a)) }, by === 'Patient' ? 'Appointment cancelled by patient (demo)' : 'Appointment cancelled', id)
      })
      return res
    },

    requestReschedule: (id, date, time) => {
      if (s.appointments.find(a => a.id === id)?.patientId !== actorOf(s.user).patientId) return { ok: false, error: 'not-your-appointment' }
      const opts = { date, time, today: TODAY, now: nowTime(), providers: mergeOrgs(initialProviders, s) }
      const res = applyReschedule(s, s.appointments.find(a => a.id === id), opts)
      if (!res.ok) return res
      setS(st => {
        const again = applyReschedule(st, st.appointments.find(a => a.id === id), opts)
        if (!again.ok) return st
        return log({ ...st, appointments: st.appointments.map(a => (a.id === id ? again.record : a)) }, 'Reschedule requested by patient (demo)', `${id} to ${date} ${time}`)
      })
      return res
    },

    // Front desk confirms a pending request (F-10). Goes through the lifecycle rules, so a cancelled,
    // already-confirmed or another provider's appointment cannot be confirmed (Phase 2B.2).
    confirmAppointment: id => api.staffTransition(id, 'Confirmed'),

    // ---- Phase 2B.2: role- and tenant-checked appointment operations (local demo only) -------------
    // Every operation is validated against the current state, then validated again inside the state
    // update (so a stale screen or a double click cannot apply it twice). Not server-side authorisation.
    staffTransition: (id, to) => {
      const actor = actorOf(s.user)
      const opts = { today: TODAY }
      const res = applyApptTransition(s.appointments.find(a => a.id === id), to, actor, opts)
      if (!res.ok) return res
      setS(st => {
        const again = applyApptTransition(st.appointments.find(a => a.id === id), to, actor, opts)
        if (!again.ok) return st
        const next = log({ ...st, appointments: st.appointments.map(a => (a.id === id ? again.record : a)) }, `Appointment ${to} (${actor.role}, demo)`, id)
        return to === 'Confirmed' ? withPreparation(next, again.record) : next
      })
      return res
    },

    staffCancel: (id, code, text) => {
      const actor = actorOf(s.user)
      const opts = { code, text, actor, today: TODAY }
      const res = applyStaffCancel(s.appointments.find(a => a.id === id), opts)
      if (!res.ok) return res
      setS(st => {
        const again = applyStaffCancel(st.appointments.find(a => a.id === id), opts)
        if (!again.ok) return st
        return log({ ...st, appointments: st.appointments.map(a => (a.id === id ? again.record : a)) }, 'Appointment cancelled by the front desk (demo)', id)
      })
      return res
    },

    staffReschedule: (id, date, time, reason) => {
      const actor = actorOf(s.user)
      const opts = { date, time, reason, actor, today: TODAY, now: nowTime(), providers: mergeOrgs(initialProviders, s) }
      const res = applyStaffReschedule(s, s.appointments.find(a => a.id === id), opts)
      if (!res.ok) return res
      setS(st => {
        const again = applyStaffReschedule(st, st.appointments.find(a => a.id === id), opts)
        if (!again.ok) return st
        return log({ ...st, appointments: st.appointments.map(a => (a.id === id ? again.record : a)) }, 'Appointment rescheduled by the front desk (demo)', `${id} to ${date} ${time}`)
      })
      return res
    },

    registerWalkIn: input => {
      const actor = actorOf(s.user)
      const opts = { ...input, doctors: initialDoctors, actor, today: TODAY, now: nowTime(), providers: mergeOrgs(initialProviders, s) }
      const res = buildWalkIn(s, opts)
      if (!res.ok) return res
      setS(st => {
        const again = buildWalkIn(st, opts)
        if (!again.ok) return st
        return log({ ...st, appointments: [...st.appointments, again.record] }, 'Walk-in booked at the front desk (demo)', again.record.id)
      })
      return res
    },

    // Online Teleconsultation Suite
    updateRecordingConsent: (appointmentId, consentStatus) =>
      !visitParticipant(appointmentId) ? refuse('recording consent', 'not-your-appointment', appointmentId) : upd(
        st => ({
          ...st,
          appointments: st.appointments.map(a =>
            a.id === appointmentId ? { ...a, recordingConsent: consentStatus } : a
          )
        }),
        'Recording consent updated: ' + consentStatus,
        appointmentId
      ),

    setRecordingStatus: (appointmentId, recordingStatus) =>
      !visitParticipant(appointmentId) ? refuse('recording status', 'not-your-appointment', appointmentId) : upd(
        st => ({
          ...st,
          appointments: st.appointments.map(a =>
            a.id === appointmentId ? { ...a, recordingStatus } : a
          )
        }),
        'Recording state changed to ' + recordingStatus,
        appointmentId
      ),

    // AI Clinical Documentation & Doctor Approval
    approveAIDraft: (reportId, doctorSignoff) => {
      const guard = aiGuard(reportId)
      if (!guard.ok) return guard
      upd(
        st => ({
          ...st,
          reports: st.reports.map(r =>
            // A decision is final in this demo: an approved or rejected draft is not re-decided.
            r.id === reportId && r.status !== 'Approved' && r.status !== 'Rejected'
              ? {
                  ...r,
                  status: 'Approved',
                  doctorApproval: {
                    approvedBy: doctorSignoff.name || 'Dr. Salma Hassan',
                    approvedAt: new Date().toISOString(),
                    // Demo reference only; not a cryptographic signature.
                    digitalSignature: 'SIG-DEMO-' + Math.floor(100000 + Math.random() * 900000),
                    // Only what the clinician wrote. Nothing is pre-filled on their behalf (REC-04).
                    doctorNotes: (doctorSignoff.notes || '').trim(),
                    checklist: doctorSignoff.checklist || null
                  },
                  history: [...(r.history || []), { status: 'Approved', at: new Date().toISOString(), by: doctorSignoff.name || 'Clinician', version: r.version || 1 }]
                }
              : r
          )
        }),
        'AI Clinical Documentation Approved by Physician',
        reportId
      )
      return { ok: true }
    },

    // Releasing an approved AI note to the patient is a separate, explicit doctor action (doc 01 §6.4
    // "Clinical notes write, sign, review, release"). Approved ≠ Released.
    releaseAIDraft: reportId => mutate(
      (st, actor) => applyAIRelease(st.reports.find(r => r.id === reportId), actor),
      (st, res) => putReport(st, res.record),
      'Approved AI note released to the patient (demo)', reportId),

    rejectAIDraft: (reportId, reason) => {
      const guard = aiGuard(reportId)
      if (!guard.ok) return guard
      upd(
        st => ({
          ...st,
          reports: st.reports.map(r =>
            // A decision is final in this demo: an approved or rejected draft is not re-decided.
            r.id === reportId && r.status !== 'Approved' && r.status !== 'Rejected'
              ? {
                  ...r,
                  status: 'Rejected',
                  rejectionReason: reason,
                  rejectedAt: new Date().toISOString(),
                  history: [...(r.history || []), { status: 'Rejected', at: new Date().toISOString(), by: st.user?.name || 'Clinician', version: r.version || 1, note: reason }]
                }
              : r
          )
        }),
        'AI Clinical Documentation Rejected',
        reportId,
        'Rejected'
      )
      return { ok: true }
    },

    updateSOAPNote: (reportId, soapUpdates) => {
      const guard = aiGuard(reportId)
      if (!guard.ok) return guard
      if (['Approved', 'Rejected'].includes(s.reports.find(r => r.id === reportId)?.status)) return { ok: false, error: 'decided' }
      upd(
        st => ({
          ...st,
          reports: st.reports.map(r =>
            r.id === reportId
              ? {
                  ...r,
                  soap: { ...r.soap, ...soapUpdates },
                  version: (r.version || 1) + 1,
                  status: 'Under Review',
                  history: [...(r.history || []), { status: 'Edited', at: new Date().toISOString(), by: st.user?.name || 'Clinician', version: (r.version || 1) + 1 }]
                }
              : r
          )
        }),
        'SOAP Note Updated by Doctor',
        reportId
      )
      return { ok: true }
    },

    // ---- Laboratory (Phase 2B Final, WP A) — lab staff of the booking's own lab only --------------------
    labCollect: (apptId, input) => mutate(
      (st, actor) => applyCollect(st.appointments, st.appointments.find(a => a.id === apptId), actor, input),
      (st, res) => putAppt(st, res.record),
      'Specimen collected (lab, demo)', apptId),

    labStartProcessing: apptId => mutate(
      (st, actor) => applyStartProcessing(st.appointments.find(a => a.id === apptId), actor),
      (st, res) => putAppt(st, res.record),
      'Specimen processing started (lab, demo)', apptId),

    // L-06 Save draft: a new result for a booking, or an edit of an existing draft.
    labSaveDraft: ({ apptId, reportId, results, comment }) => mutate(
      (st, actor) => reportId
        ? applyDraftUpdate(st.reports.find(r => r.id === reportId), actor, { results, comment })
        : buildResultDraft(st, st.appointments.find(a => a.id === apptId), actor, { results, comment }),
      (st, res) => (reportId ? putReport(st, res.record) : { ...st, reports: [...st.reports, res.record] }),
      'Lab result draft saved (demo)', res => res.record.id),

    labSubmit: reportId => mutate(
      (st, actor) => applySubmit(st.reports.find(r => r.id === reportId), actor),
      (st, res) => {
        const actor = actorOf(st.user, st)
        const a = st.appointments.find(x => x.id === res.record.appointmentId)
        const next = putReport(st, res.record)
        return a ? putAppt(next, markResulted(a, actor)) : next
      },
      'Lab result submitted for review (demo)', reportId),

    labReview: (reportId, decision, reason) => mutate(
      (st, actor) => applyReview(st.reports.find(r => r.id === reportId), actor, { decision, reason }),
      (st, res) => putReport(st, res.record),
      decision === 'approve' ? 'Lab result reviewed · not released (demo)' : 'Lab result returned for correction (demo)', reportId),

    labRelease: reportId => mutate(
      (st, actor) => applyRelease(st.reports.find(r => r.id === reportId), actor),
      (st, res) => putReport(st, res.record),
      'Lab result released to the patient (demo)', reportId),

    // Patient uploads addressed to this lab: staff record that they inspected the document (never "Released").
    labUploadReview: (reportId, to, note) => mutate(
      (st, actor) => applyUploadReview(st.reports.find(r => r.id === reportId), actor, { to, note }),
      (st, res) => putReport(st, res.record),
      'Patient upload inspected by lab staff (demo)', reportId),

    // A treating doctor records that they read a patient upload (care relationship required).
    reviewReport: (id, { reviewNote, status }) => mutate(
      (st, actor) => applyStaffUploadReview(st, st.reports.find(r => r.id === id), actor, { note: reviewNote, status }),
      (st, res) => putReport(st, res.record),
      'Patient upload review saved (doctor, demo)', id),

    // Patient upload (P-30 adaptation): own record only; type, size, title, date and links are re-checked here.
    // Final phase: an upload made for a preparation step (r.prepLink = { apptId, itemId }) is shared with that
    // appointment's provider and linked to its encounter and step — never marked reviewed.
    uploadReport: upload => {
      const actor = actorOf(s.user)
      let link = null
      if (upload && upload.prepLink) {
        const c = checkPrepUpload(s, upload.prepLink, actor)
        if (!c.ok) return null
        link = c
      }
      // The record that is validated is the record that is saved (provider and encounter come from the appointment).
      const r = link ? { ...upload, providerId: link.providerId, encounter: link.encounter } : upload
      const v = validateUpload(s, r, actor, { today: TODAY })
      if (!v.ok) return null
      const { prepLink, ...fields } = r // eslint-disable-line no-unused-vars
      const id = 'R-' + (s.reports.reduce((mx, x) => { const m = /^R-(\d+)$/.exec(String(x.id)); return m ? Math.max(mx, Number(m[1])) : mx }, 0) + 1)
      upd(
        st => ({
          ...st,
          reports: [
            ...st.reports,
            {
              ...fields,
              ...(link ? { linkedTo: link.link } : {}),
              id,
              name: r.title,
              type: r.category === 'Laboratory Test' ? 'Laboratory' : r.category === 'Radiology / Imaging' ? 'Radiology' : 'Other',
              source: 'patient',
              patientId: actor.patientId,
              status: 'Uploaded by Patient',
              uploadedAt: new Date().toISOString().split('T')[0],
              results: [],
              notes: '',
              history: [{ status: 'Uploaded by Patient', at: new Date().toISOString(), by: s.user?.name || 'Patient', role: 'patient', note: 'Uploaded by the patient (not verified)' }]
            }
          ]
        }),
        'Report uploaded by patient',
        id
      )
      return id
    },

    // ---- Pre-visit preparation (final phase · GP §3.3.3) -------------------------------------------------------
    // The patient completes their own steps; validated against the current state and again inside the update.
    completePrepTask: (apptId, itemId, input) => mutate(
      (st, actor) => applyPrepTask(st, apptId, itemId, input, actor),
      (st, res) => ({ ...st, preparation: { ...(st.preparation || {}), [apptId]: res.record } }),
      'Pre-visit step completed by the patient (demo)', `${apptId} · ${itemId}`),

    // SIMULATED advance payment: the outcome is chosen on the simulation sheet. No gateway, no card data, no money.
    // A second successful payment is refused (also inside the update, so a double click cannot pay twice).
    simulatePrepPayment: (apptId, outcome) => mutate(
      (st, actor) => simulatePayment(st, apptId, outcome, actor),
      (st, res) => ({ ...st, payments: [...(st.payments || []), res.attempt] }),
      outcome === PAY_OUTCOME.SUCCEEDED ? 'Simulated advance payment recorded (no money moved)' : 'Simulated advance payment declined (no money moved)', apptId),

    // Provider admin: the preparation and payment policy of their own organisation, per visit type. Applies to visits
    // confirmed after saving; already confirmed visits keep their steps.
    savePrepSettings: (visitKey, input) => mutate(
      (st, actor) => {
        const org = orgsOf(st).find(o => o.id === actor.orgId)
        const v = validatePrepSettings(actor, org, visitKey, input)
        return v.ok ? { ...v, org } : v
      },
      (st, res) => ({ ...st, orgEdits: { ...st.orgEdits, [res.org.id]: { ...st.orgEdits[res.org.id], preparation: { ...((st.orgEdits[res.org.id] || {}).preparation || {}), [visitKey]: res.value } } } }),
      'Visit preparation settings saved: ' + visitKey, visitKey),

    // Clinical Notes
    // A new note must belong to a checked-in / completed encounter of this patient with this doctor
    // (Phase 2B.2) — prevents patient / doctor / encounter mismatches. Demo-only check.
    saveNote: n => {
      const me = actorOf(s.user)
      if (me.role !== 'doctor' || n.doctorId !== me.staffId) return { ok: false, error: 'not-your-patient' }
      if (n.doctorId && !noteEncounterOk(s.appointments, { staffId: n.doctorId, patientId: n.patientId }, n.encounter)) return { ok: false, error: 'encounter-mismatch' }
      const id = 'N-' + (s.notes.reduce((mx, x) => { const m = /^N-(\d+)$/.exec(String(x.id)); return m ? Math.max(mx, Number(m[1])) : mx }, 0) + 1)
      upd(
        st => ({
          ...st,
          notes: [...st.notes, { ...n, id, date: todayISO(), release: { status: 'not_released' } }]
        }),
        'Clinical note created',
        n.patientId
      )
      return { ok: true, id }
    },

    updateNote: (id, n) => {
      const me = actorOf(s.user)
      const cur = s.notes.find(x => x.id === id)
      if (!cur || me.role !== 'doctor' || cur.doctorId !== me.staffId) return { ok: false, error: 'not-your-note' }
      if (cur.release?.status === 'released') return { ok: false, error: 'released-note-locked' }
      upd(
        st => ({ ...st, notes: st.notes.map(x => (x.id === id ? { ...x, ...n, id: x.id, doctorId: x.doctorId, patientId: x.patientId, release: x.release } : x)) }),
        'Clinical note updated',
        id
      )
      return { ok: true }
    },

    releaseNote: id => mutate(
      (st, actor) => applyNoteRelease(st.notes.find(x => x.id === id), actor),
      (st, res) => ({ ...st, notes: st.notes.map(x => (x.id === id ? res.record : x)) }),
      'Clinical note released to the patient (demo)', id),

    // Doctor Availability Rules
    addRule: r => {
      if (!ownSchedule(r?.doctorId)) return refuse('availability rule', 'not-authorised', r?.doctorId)
      const e = checkRule(r, s.availability)
      if (e) return { ok: false, error: e }
      return tryChange(
        { availability: [...s.availability, { ...r, id: 'AV-' + Date.now(), enabled: true }] },
        'Doctor availability rule added',
        r.doctorId
      )
    },

    updateRule: (id, patch) => {
      const old = s.availability.find(x => x.id === id)
      if (!old || !ownSchedule(old.doctorId) || (patch?.doctorId && patch.doctorId !== old.doctorId)) return refuse('availability rule', 'not-authorised', id)
      const nr = { ...old, ...patch }
      const e = checkRule(nr, s.availability, id)
      if (e) return { ok: false, error: e }
      return tryChange(
        { availability: s.availability.map(x => (x.id === id ? nr : x)) },
        'Doctor availability rule updated',
        old.doctorId
      )
    },

    removeRule: id =>
      !ownSchedule(s.availability.find(x => x.id === id)?.doctorId) ? refuse('availability rule', 'not-authorised', id) : tryChange(
        { availability: s.availability.filter(x => x.id !== id) },
        'Doctor availability rule removed',
        id
      ),

    blockDate: b => {
      if (!ownSchedule(b?.doctorId)) return refuse('block date', 'not-authorised', b?.doctorId)
      if (s.blocked.some(x => x.doctorId === b.doctorId && x.date === b.date)) {
        return { ok: false, error: 'This date is already blocked' }
      }
      const bk = s.appointments.filter(
        a => a.doctorId === b.doctorId && a.date === b.date && ['Confirmed', 'Checked In', 'Pending'].includes(a.status)
      )
      if (bk.length) {
        return {
          ok: false,
          error:
            'Booked appointments exist on this date (' +
            bk.map(a => a.id).join(', ') +
            '). Reschedule or cancel them first.'
        }
      }
      return tryChange(
        { blocked: [...s.blocked, { ...b, id: 'BL-' + Date.now() }] },
        'Doctor date blocked',
        b.doctorId
      )
    },

    unblock: id => !ownSchedule(s.blocked.find(x => x.id === id)?.doctorId) ? refuse('unblock date', 'not-authorised', id) : tryChange({ blocked: s.blocked.filter(x => x.id !== id) }, 'Date unblocked', id),

    // Multi-tenant Facilities & Orgs — platform admin only (PA-02 / PA-03), checked here, not only in the UI.
    setOrgStatus: (id, status) => mutate(
      (st, actor) => actor.role !== 'admin' ? { ok: false, error: 'not-authorised' }
        : !['Active', 'Suspended'].includes(status) ? { ok: false, error: 'invalid-transition' }
          : status === 'Suspended' ? { ok: false, error: 'reason-required' } : { ok: true },
      st => ({ ...st, orgEdits: { ...st.orgEdits, [id]: { ...st.orgEdits[id], status } } }),
      'Organization status changed to ' + status, id),

    // PA-03: suspending needs a reason; it is kept with the organisation and in the audit trail.
    suspendOrg: (id, reason) => mutate(
      (st, actor) => actor.role !== 'admin' ? { ok: false, error: 'not-authorised' } : checkReason(reason),
      (st, res) => ({ ...st, orgEdits: { ...st.orgEdits, [id]: { ...st.orgEdits[id], status: 'Suspended', suspendReason: res.reason } } }),
      'Organization suspended: ' + String(reason || '').trim(), id),

    editOrg: (id, patch) => mutate(
      (st, actor) => actor.role !== 'admin' ? { ok: false, error: 'not-authorised' } : !String(patch?.name || '').trim() ? { ok: false, error: 'name-required' } : { ok: true },
      st => ({ ...st, orgEdits: { ...st.orgEdits, [id]: { ...st.orgEdits[id], name: String(patch.name).trim(), location: patch.location ?? st.orgEdits[id]?.location, phone: patch.phone ?? st.orgEdits[id]?.phone } } }),
      'Organization details edited', id),

    createOrg: o => {
      if (actorOf(s.user).role !== 'admin') { setS(st => log(st, 'Refused: create provider (not-authorised)', '-', 'Blocked')); return null }
      const n = s.customOrgs.length + 1
      const id = 'pr' + (100 + n)
      const newOrg = {
        ...o,
        id,
        tenantId: 'TNT-' + (300 + n),
        status: 'Active',
        branches: [{ id: 'b' + id, name: o.location + ' Main Branch' }],
        specialties: o.specialties || ['Internal Medicine'],
        services: o.services || ['Outpatient Consultation'],
        visits: ['In-person', 'Online'],
        hours: o.hours || 'Daily 09:00 - 21:00',
        next: 'Today',
        availableToday: true
      }
      upd(
        st => ({ ...st, customOrgs: [...st.customOrgs, newOrg] }),
        'Healthcare organization created',
        id
      )
      return id
    },

    // Accounts (WP C / WP D) — services/adminPolicy decides; every refusal is audited as Blocked.
    inviteStaff: input => mutate(
      (st, actor) => buildInvite(st, actor, orgsOf(st).find(o => o.id === actor.orgId), input),
      (st, res) => ({ ...st, users: [...st.users, res.record] }),
      'Staff invitation prepared (demo — no e-mail sent)', res => `${res.record.id} · ${res.record.role}`),

    setAccountStatus: (userId, to, reason) => mutate(
      (st, actor) => applyStatusChange(st, actor, st.users.find(u => u.id === userId), to, reason),
      (st, res) => ({ ...st, users: st.users.map(u => (u.id === userId ? res.record : u)) }),
      'Account status changed to ' + to, userId),

    changeUserRole: (userId, role, reason) => mutate(
      (st, actor) => applyRoleChange(st, actor, st.users.find(u => u.id === userId), role, reason, orgsOf(st)),
      (st, res) => ({ ...st, users: st.users.map(u => (u.id === userId ? res.record : u)) }),
      'User role changed to ' + role, userId),

    setReviewerAddOn: (userId, on) => mutate(
      (st, actor) => applyAddOn(st, actor, st.users.find(u => u.id === userId), on, orgsOf(st), { addOn: REVIEWER_ADD_ON }),
      (st, res) => ({ ...st, users: st.users.map(u => (u.id === userId ? res.record : u)) }),
      on ? 'Diagnostic reviewer add-on assigned' : 'Diagnostic reviewer add-on removed', userId),

    // Organisation configuration (provider admin, own organisation). Stored as orgEdits so patient discovery,
    // booking and the platform console all read the same merged organisation.
    addBranch: input => mutate(
      (st, actor) => {
        const org = orgsOf(st).find(o => o.id === actor.orgId)
        const v = validateBranch(actor, org, input)
        if (!v.ok) return v
        const ids = new Set((org.branches || []).map(b => b.id))
        let n = (org.branches || []).length + 1
        while (ids.has(`${org.id}-b${n}`)) n++
        return { ok: true, org, record: { id: `${org.id}-b${n}`, name: v.name, address: v.address, phone: v.phone, status: 'Active', addedBy: actor.name } }
      },
      (st, res) => ({ ...st, orgEdits: { ...st.orgEdits, [res.org.id]: { ...st.orgEdits[res.org.id], branches: [...(res.org.branches || []), res.record] } } }),
      'Branch added (demo rule · DEC-08 open)', res => res.record.name),

    updateBranch: (branchId, input) => mutate(
      (st, actor) => {
        const org = orgsOf(st).find(o => o.id === actor.orgId)
        const v = validateBranch(actor, org, input, { editingId: branchId })
        return v.ok ? { ...v, org } : v
      },
      (st, res) => ({ ...st, orgEdits: { ...st.orgEdits, [res.org.id]: { ...st.orgEdits[res.org.id], branches: res.org.branches.map(b => (b.id === branchId ? { ...b, address: res.address, phone: res.phone } : b)) } } }),
      'Branch details edited', branchId),

    setBranchStatus: (branchId, to) => mutate(
      (st, actor) => {
        const org = orgsOf(st).find(o => o.id === actor.orgId)
        const v = checkBranchStatus(st, actor, org, branchId, to, TODAY, initialDoctors)
        return v.ok ? { ...v, org } : v
      },
      (st, res) => ({ ...st, orgEdits: { ...st.orgEdits, [res.org.id]: { ...st.orgEdits[res.org.id], branches: res.org.branches.map(b => (b.id === branchId ? { ...b, status: to } : b)) } } }),
      'Branch status changed to ' + to, branchId),

    setDoctorStatus: (doctorId, to, reason) => mutate(
      (st, actor) => checkDoctorStatus(st, actor, initialDoctors.find(d => d.id === doctorId), to, reason, TODAY),
      (st, res) => ({ ...st, doctorEdits: { ...(st.doctorEdits || {}), [doctorId]: { status: to, reason: res.reason, at: new Date().toISOString(), by: st.user?.name } } }),
      'Doctor profile status changed to ' + to, doctorId),

    setServiceOffered: (name, on) => mutate(
      (st, actor) => {
        const org = orgsOf(st).find(o => o.id === actor.orgId)
        const v = checkServiceToggle(st, actor, org, name, on, TODAY)
        return v.ok ? { ...v, org } : v
      },
      (st, res) => {
        const off = new Set(res.org.servicesOff || [])
        if (on) off.delete(name); else off.add(name)
        return { ...st, orgEdits: { ...st.orgEdits, [res.org.id]: { ...st.orgEdits[res.org.id], servicesOff: [...off] } } }
      },
      (on ? 'Service offered again: ' : 'Service no longer offered for new bookings: ') + name, name),

    // Front-desk escalations (REC-03). Returns { ok, record, duplicate?, error? } synchronously.
    // The duplicate check runs again inside the state update, so rapid repeated submissions
    // cannot create two active requests for the same patient and provider queue.
    createEscalation: input => {
      const res = buildEscalation(s.escalations || [], input)
      if (!res.ok) return res
      setS(st => {
        const list = st.escalations || []
        if (findActiveEscalation(list, res.record.patientId, res.record.tenantId)) return st
        return log({ ...st, escalations: [...list, res.record] }, 'Front-desk request created from assistant (demo queue)', res.record.ref)
      })
      return res
    },

    assignEscalation: id => {
      const rec = (s.escalations || []).find(e => e.id === id)
      const actor = { id: s.user?.staffId || s.user?.email, name: s.user?.name, role: s.user?.role }
      const res = applyTransition(rec, ESC_STATUS.ASSIGNED, actor)
      if (!res.ok) return res
      setS(st => {
        const cur = (st.escalations || []).find(e => e.id === id)
        if (!cur || cur.status !== ESC_STATUS.OPEN) return st
        return log({ ...st, escalations: st.escalations.map(e => (e.id === id ? res.record : e)) }, 'Front-desk request assigned', id)
      })
      return res
    },

    resolveEscalation: (id, note) => {
      const rec = (s.escalations || []).find(e => e.id === id)
      const actor = { id: s.user?.staffId || s.user?.email, name: s.user?.name, role: s.user?.role }
      const res = applyTransition(rec, ESC_STATUS.RESOLVED, actor, { note })
      if (!res.ok) return res
      setS(st => {
        const cur = (st.escalations || []).find(e => e.id === id)
        if (!cur || cur.status !== ESC_STATUS.ASSIGNED) return st
        return log({ ...st, escalations: st.escalations.map(e => (e.id === id ? res.record : e)) }, 'Front-desk request resolved', id)
      })
      return res
    },

    logEvent: (action, res, result) => upd(st => st, action, res, result),

    // In-app notifications (Phase 3B): only the read state is stored, per signed-in account.
    markNotificationsRead: ids => {
      const email = s.user?.email
      if (!email || !Array.isArray(ids) || !ids.length) return { ok: false }
      setS(st => (st.user?.email === email ? { ...st, notifSeen: markSeen(st.notifSeen || {}, email, ids) } : st))
      return { ok: true }
    },

    // Assistant conversation history (Phase 3B). Always stored under the signed-in patient's own id, so a
    // screen can never write into, read or delete another patient's history. Not written to the audit log:
    // it is a local demo convenience, not a clinical record.
    saveConversation: conv => {
      const a = actorOf(s.user)
      if (a.role !== 'patient' || !a.patientId) return { ok: false, error: 'role-not-allowed' }
      setS(st => {
        const me = actorOf(st.user, st)
        if (me.role !== 'patient' || me.patientId !== a.patientId) return st
        return { ...st, conversations: upsertConversation(st.conversations || {}, me.patientId, conv) }
      })
      return { ok: true }
    },
    deleteConversation: id => {
      const a = actorOf(s.user)
      if (a.role !== 'patient' || !a.patientId) return { ok: false, error: 'role-not-allowed' }
      setS(st => ({ ...st, conversations: removeConversation(st.conversations || {}, a.patientId, id) }))
      return { ok: true }
    },
    clearConversationHistory: () => {
      const a = actorOf(s.user)
      if (a.role !== 'patient' || !a.patientId) return { ok: false, error: 'role-not-allowed' }
      setS(st => ({ ...st, conversations: clearConversations(st.conversations || {}, a.patientId) }))
      return { ok: true }
    },

    // Demo reset: fresh sample data and no session (everyone signs in again).
    reset: () => {
      clearDemoState()
      setToken(null)
      setS(initialSeed)
    }
  }

  return <Ctx.Provider value={api}>{children}</Ctx.Provider>
}
