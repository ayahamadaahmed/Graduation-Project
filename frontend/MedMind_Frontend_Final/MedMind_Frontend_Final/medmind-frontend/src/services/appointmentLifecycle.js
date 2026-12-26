// MedMind appointment lifecycle — MOCK staff operations and transition rules (Phase 2B.2).
//
// Plain JS (no React) so every rule is unit-tested under Node. DemoContext applies these to the shared
// demo state (localStorage), which is what connects the patient, front-desk and doctor portals.
// Nothing here talks to a server, and none of it is production authorisation: a real backend must
// enforce the same role, tenant and status rules server-side.
//
// Status enum (doc 16): Confirmed · Pending · Completed · Cancelled · No Show. The app also uses
// "Checked In" (front-desk arrival). Doc 16 says the backend has no 'arrived' status and doc 17 F-10
// says arrived / completed / no-show need GAP-08 (no contract). The existing demo behaviour is kept and
// the conflict is reported (PHASE_2B2_IMPLEMENTATION_REPORT §6), not resolved here.
//
// Who may do what (documented in the handoff unless marked "existing demo behaviour"):
//   Pending    → Confirmed    front desk                       (F-10 "Confirm (pending only)")
//   Pending    → Cancelled    patient (own) · front desk       (P-27 · F-11, coded reason)
//   Confirmed  → Cancelled    patient (own) · front desk       (P-27 · F-11)
//   Confirmed  → Checked In   front desk, in-person, desk day  (existing demo behaviour · GAP-08)
//   Checked In → Completed    front desk                       (existing demo behaviour · GAP-08)
//   Checked In → Cancelled    front desk                       (existing demo behaviour; refused once a lab
//                                                               specimen has been collected — Phase 2B Final)
//   Lab bookings (kind 'lab', no doctor) follow the same rules at the LAB's own front desk (actor.labDesk):
//   confirm / cancel / reschedule / check in are front-desk jobs (doc 03 §3.3), never lab staff's.
//   Confirmed / Checked In → Completed   doctor, own ONLINE visit, by ending the video visit
//                                         (existing demo behaviour of the teleconsult room)
//   reschedule (Pending / Confirmed)  patient → back to Pending (P-28) · front desk → status kept (F-12)
// Completed, Cancelled and No Show are final. No role marks No Show in this demo (GAP-08, undecided).

import { ACTIVE_STATUSES, validateRequest, buildRequest } from './bookingService.js'
import { workdayOnOrAfter } from '../utils/dates.js'

export const FINAL_STATUSES = Object.freeze(['Completed', 'Cancelled', 'No Show'])

// Statuses that count as a real (or past) visit with the doctor — a Pending request is not one.
export const VISIT_STATUSES = Object.freeze(['Confirmed', 'Checked In', 'Completed', 'No Show'])
// Encounters a clinical note may be written for: the patient has actually arrived / been seen.
export const NOTE_STATUSES = Object.freeze(['Checked In', 'Completed'])

// F-11: coded staff cancellation reasons (reason code required, free text ≤ 500).
export const STAFF_CANCEL_REASONS = Object.freeze([
  { id: 'patient-asked', en: 'Patient asked to cancel', ar: 'طلب المريض الإلغاء' },
  { id: 'doctor-unavailable', en: 'Doctor unavailable', ar: 'الطبيب غير متاح' },
  { id: 'duplicate-booking', en: 'Duplicate booking', ar: 'حجز مكرر' },
  { id: 'not-reachable', en: 'Could not reach the patient to confirm', ar: 'تعذّر الوصول إلى المريض للتأكيد' },
  { id: 'other', en: 'Other reason', ar: 'سبب آخر' }
])
export const STAFF_TEXT_MAX = 500

// The desk works one clinic day: today, or — on Fridays / Saturdays when the clinic is closed — the
// next clinic day (the same anchor the demo seed uses). Arrival (check-in) is accepted for that day only.
export const deskDayOf = today => workdayOnOrAfter(today)
export const isDeskDay = (date, today) => date === today || date === deskDayOf(today)

const RULES = {
  Pending: { Confirmed: ['reception'], Cancelled: ['patient', 'reception'] },
  Confirmed: { 'Checked In': ['reception'], Cancelled: ['patient', 'reception'], Completed: ['doctor'] },
  'Checked In': { Completed: ['reception'], Cancelled: ['reception'] }
}

export const allowedTargets = (status, role) =>
  Object.entries(RULES[status] || {}).filter(([, roles]) => roles.includes(role)).map(([to]) => to)

/**
 * Can `actor` move appointment `a` to `to`? actor: { role: 'patient'|'reception'|'doctor', orgId,
 * staffId, patientId, name }. Returns { ok } or { ok: false, error }.
 */
export function checkTransition(a, to, actor = {}, { today } = {}) {
  if (!a) return { ok: false, error: 'not-found' }
  if (a.status === to) return { ok: false, error: 'already' }
  if (FINAL_STATUSES.includes(a.status)) return { ok: false, error: 'final-status' }
  const roles = (RULES[a.status] || {})[to]
  if (!roles) return { ok: false, error: 'invalid-transition' }
  if (!roles.includes(actor.role)) return { ok: false, error: 'role-not-allowed' }
  // Tenant and ownership scope (frontend demo only — not server-side isolation).
  if (actor.role === 'patient' && a.patientId !== actor.patientId) return { ok: false, error: 'not-your-appointment' }
  if (actor.role !== 'patient' && a.providerId !== actor.orgId) return { ok: false, error: 'other-provider' }
  if (actor.role === 'doctor' && a.doctorId !== actor.staffId) return { ok: false, error: 'not-your-patient' }
  // Status-specific rules.
  if (to === 'Checked In') {
    // Lab bookings are checked in at the laboratory's own front desk (Phase 2B Final), never at a clinic desk.
    if ((a.kind === 'lab' || !a.doctorId) && !actor.labDesk) return { ok: false, error: 'lab-not-checked-in-here' }
    if (a.visit === 'Online') return { ok: false, error: 'online-no-check-in' }
    if (today && !isDeskDay(a.date, today)) return { ok: false, error: 'not-desk-day' }
  }
  if (to === 'Completed' && actor.role === 'doctor' && a.visit !== 'Online') return { ok: false, error: 'in-person-completed-at-desk' }
  // A lab visit whose specimen has already been collected is not cancelled at the desk: the sample and any
  // result in progress would be orphaned (conservative demo rule, Phase 2B Final).
  if (to === 'Cancelled' && a.specimen && a.specimen.status && a.specimen.status !== 'Awaiting collection') return { ok: false, error: 'specimen-collected' }
  return { ok: true }
}

const entry = (status, actor, note, at) => ({ status, at, by: actor.name || actor.role, role: actor.role, note })

export function applyTransition(a, to, actor = {}, { today, at = new Date().toISOString(), note } = {}) {
  const v = checkTransition(a, to, actor, { today })
  if (!v.ok) return v
  const msg = note || {
    Confirmed: 'Confirmed by the front desk',
    'Checked In': 'Patient arrived · checked in at the front desk',
    Completed: actor.role === 'doctor' ? 'Video visit ended by the doctor' : 'Visit completed (recorded at the front desk)',
    Cancelled: 'Cancelled'
  }[to]
  return { ok: true, record: { ...a, status: to, history: [...(a.history || []), entry(to, actor, msg, at)] } }
}

// F-11 · Staff cancel with a coded reason (+ optional text ≤ 500).
export function applyStaffCancel(a, { code, text = '', actor = {}, today, at = new Date().toISOString() } = {}) {
  if (!STAFF_CANCEL_REASONS.some(r => r.id === code)) return { ok: false, error: 'reason-required' }
  if (String(text).length > STAFF_TEXT_MAX) return { ok: false, error: 'text-too-long' }
  const label = STAFF_CANCEL_REASONS.find(r => r.id === code).en
  const res = applyTransition(a, 'Cancelled', actor, { today, at, note: `Cancelled by the front desk · ${label}` })
  if (!res.ok) return res
  return { ok: true, record: { ...res.record, cancelReason: code, cancelNote: String(text).trim(), cancelledBy: 'front-desk' } }
}

// F-12 · Staff reschedule: reason required; same doctor (or same test and branch); the replacement is
// validated with the Phase 2B.1 booking rules; the status is kept (a confirmed visit stays confirmed,
// a pending request stays a request until it is confirmed).
export function applyStaffReschedule(s, a, { date, time, reason = '', actor = {}, today, now, providers = [], at = new Date().toISOString() } = {}) {
  if (!a) return { ok: false, error: 'not-found' }
  if (a.providerId !== actor.orgId || actor.role !== 'reception') return { ok: false, error: 'other-provider' }
  if (!['Pending', 'Confirmed'].includes(a.status)) return { ok: false, error: 'not-reschedulable' }
  if (String(a.date) < today) return { ok: false, error: 'not-reschedulable' }
  if (!String(reason).trim()) return { ok: false, error: 'reason-required' }
  if (String(reason).length > STAFF_TEXT_MAX) return { ok: false, error: 'text-too-long' }
  if (a.date === date && a.time === time) return { ok: false, error: 'same-slot' }
  const v = validateRequest(s, { ...a, kind: a.kind || 'doctor', date, time }, { today, now, providers, ignoreId: a.id })
  if (!v.ok) return v
  return {
    ok: true,
    record: {
      ...a,
      date,
      time,
      rescheduledFrom: { date: a.date, time: a.time, status: a.status },
      history: [...(a.history || []), entry(a.status, actor, `Rescheduled by the front desk from ${a.date} ${a.time} · ${String(reason).trim()}`, at)]
    }
  }
}

// Walk-in at the desk (F-04 → F-08 → F-09 adaptation). A known MedMind patient is booked by their id;
// someone without a MedMind profile gets a local walk-in id (creating patients at the desk is blocked
// in V1: GAP-14 / F-16), so the visit is never filed under another patient's record.
export const nextWalkInId = list => {
  const n = list.reduce((mx, a) => {
    const m = /^WI-(\d+)$/.exec(String(a.patientId || ''))
    return m ? Math.max(mx, Number(m[1])) : mx
  }, 0)
  return 'WI-' + String(n + 1).padStart(4, '0')
}

export function buildWalkIn(s, { patientId, patientName, patientPhone = '', doctorId, doctors = [], date, time, reason = '', actor = {}, today, now, providers = [], at = new Date().toISOString() } = {}) {
  if (actor.role !== 'reception') return { ok: false, error: 'role-not-allowed' }
  const doc = doctors.find(d => d.id === doctorId)
  if (!doc) return { ok: false, error: 'missing-doctor' }
  if (doc.providerId !== actor.orgId) return { ok: false, error: 'other-provider' }
  if (!patientId && !String(patientName || '').trim()) return { ok: false, error: 'missing-patient' }
  const pid = patientId || nextWalkInId(s.appointments)
  const base = buildRequest(s, {
    kind: 'doctor', patientId: pid, patientName: String(patientName || '').trim(), patientPhone,
    providerId: doc.providerId, branch: doc.branch, doctorId: doc.id, specialty: doc.specialty,
    visit: 'In-person', date, time, notes: reason
  }, { today, now, providers, at })
  if (!base.ok) return base
  return {
    ok: true,
    record: {
      ...base.record,
      status: 'Confirmed',
      source: 'front-desk',
      walkIn: true,
      unregistered: !patientId,
      history: [entry('Confirmed', actor, patientId ? 'Walk-in booked at the front desk' : 'Walk-in booked at the front desk · no MedMind profile (GAP-14)', at)]
    }
  }
}

// Front-desk view of an appointment: administrative fields only (no visit notes, no clinical data).
export const ADMIN_FIELDS = Object.freeze(['id', 'encounter', 'kind', 'patientId', 'patientName', 'patientPhone', 'providerId', 'branch',
  'doctorId', 'specialty', 'serviceName', 'visit', 'date', 'time', 'status', 'source', 'walkIn', 'unregistered', 'requestedAt',
  'rescheduledFrom', 'cancelReason', 'cancelledBy', 'history'])
export const adminView = a => Object.fromEntries(ADMIN_FIELDS.filter(k => k in a).map(k => [k, a[k]]))

// Queue helpers for the front desk (scoped to one provider).
export const orgAppointments = (list, orgId) => list.filter(a => a.providerId === orgId)
export const isActive = a => ACTIVE_STATUSES.includes(a.status)
const byWhen = (x, y) => (String(x.date) + x.time).localeCompare(String(y.date) + y.time)

export function deskQueue(list, orgId, { view = 'pending', today, q = '', date = '', target = '', includePast = false, patientName = a => a.patientName } = {}) {
  const needle = String(q).trim().toLowerCase()
  return orgAppointments(list, orgId).filter(a => {
    if (view === 'pending' && a.status !== 'Pending') return false
    if (view === 'confirmed' && a.status !== 'Confirmed') return false
    if (view === 'checked-in' && a.status !== 'Checked In') return false
    if (view === 'completed' && a.status !== 'Completed') return false
    if (view === 'cancelled' && a.status !== 'Cancelled') return false
    if (!includePast && view !== 'completed' && view !== 'cancelled' && String(a.date) < today) return false
    if (date && a.date !== date) return false
    if (target && !(a.doctorId === target || a.serviceName === target || a.specialty === target)) return false
    if (needle) {
      const hay = [a.id, a.encounter, a.patientId, a.patientPhone, patientName(a)].filter(Boolean).map(x => String(x).toLowerCase())
      if (!hay.some(x => x.includes(needle))) return false
    }
    return true
  }).sort(view === 'cancelled' || view === 'completed' ? (x, y) => byWhen(y, x) : byWhen)
}

// Doctor worklist for one day: own appointments at own provider only. Pending requests are returned
// separately (informational) and never as visits; cancelled ones are dropped from the worklist.
export function doctorDay(list, { staffId, orgId, day }) {
  const mine = list.filter(a => a.doctorId === staffId && (!orgId || a.providerId === orgId) && a.date === day).sort(byWhen)
  return {
    checkedIn: mine.filter(a => a.status === 'Checked In'),
    confirmed: mine.filter(a => a.status === 'Confirmed'),
    completed: mine.filter(a => a.status === 'Completed'),
    noShow: mine.filter(a => a.status === 'No Show'),
    pending: mine.filter(a => a.status === 'Pending'),
    cancelled: mine.filter(a => a.status === 'Cancelled'),
    visits: mine.filter(a => ['Checked In', 'Confirmed', 'Completed', 'No Show'].includes(a.status))
  }
}

// Does the doctor have a care relationship with this patient (a real visit, not a pending request)?
export const doctorVisitsWith = (list, { staffId, orgId, patientId }) =>
  list.filter(a => a.doctorId === staffId && a.patientId === patientId && (!orgId || a.providerId === orgId) && VISIT_STATUSES.includes(a.status))

// Validates the appointment context a chart was opened with (?appt=): it must belong to this doctor and
// this patient, otherwise it is ignored (prevents patient / appointment / encounter mismatches).
export function chartContext(list, { staffId, orgId, patientId, apptId }) {
  if (!apptId) return { ok: false, error: 'none' }
  const a = list.find(x => x.id === apptId)
  if (!a) return { ok: false, error: 'not-found' }
  if (a.doctorId !== staffId || (orgId && a.providerId !== orgId)) return { ok: false, error: 'not-your-appointment' }
  if (a.patientId !== patientId) return { ok: false, error: 'patient-mismatch' }
  if (!VISIT_STATUSES.includes(a.status)) return { ok: false, error: 'not-a-visit' }
  return { ok: true, appointment: a }
}

// A clinical note may only be attached to an encounter of this patient with this doctor that has
// actually taken place (checked in or completed).
export const noteEncounters = (list, ctx) => doctorVisitsWith(list, ctx).filter(a => NOTE_STATUSES.includes(a.status) && a.encounter)
export const noteEncounterOk = (list, ctx, encounter) => noteEncounters(list, ctx).some(a => a.encounter === encounter)
