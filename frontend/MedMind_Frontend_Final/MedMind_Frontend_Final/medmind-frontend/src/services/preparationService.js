// Pre-visit preparation WORKFLOW (final frontend phase · GP §3.3.3 Fig 3.9, §3.3.4 "Pre-Session Requirements").
//
// Plain JS, unit-tested. Follows the GP sequence: the appointment is confirmed → the system determines the
// preparation steps from the provider's policy and STORES them with the appointment → the patient completes them
// (acknowledge instructions, confirm details, a short form, a requested document, a simulated payment) → readiness
// is DERIVED (services/readiness.js), never kept as a flag.
//
// Stored state (demo): s.preparation = { [appointmentId]: PrepRecord }
//   PrepRecord = { apptId, patientId, providerId, visitKey, determinedAt, source, payment, items[], tasks{} }
//   tasks = { [itemId]: { done: true, at, by, data } } for 'instructions' | 'confirm-info' | 'form'.
//   The 'document' item is done when a patient upload is linked to it (derived from s.reports); the 'payment'
//   item from the simulated payment ledger s.payments (services/paymentSimulation.js).
//
// Decisions:
//   - The checklist is fixed when the visit is confirmed. Later changes to the provider's settings apply to visits
//     confirmed afterwards; an already confirmed visit keeps the steps it was given (the patient's to-do list does
//     not change under them).
//   - Re-confirmation after a patient reschedule keeps the same record and progress (no duplicate payment, no lost
//     acknowledgement). Visits created before this phase, and walk-ins registered at the desk, have no record:
//     "no preparation required" (never an artificial checklist).
//   - Acknowledging instructions records that the patient read them. It is not a medical check.

import { planFor } from './preparationPolicy.js'

export const OPEN_STATUSES = Object.freeze(['Confirmed', 'Checked In'])
export const FORM_NOTE_MAX = 300
export const PHONE_RE = /^(\+?20\d{10}|01\d{9})$/
export const COMPANION = Object.freeze(['no', 'yes'])

const clean = v => String(v == null ? '' : v).trim()
const phoneOk = v => PHONE_RE.test(clean(v).replace(/[\s-]/g, ''))

/**
 * The preparation record for a just-confirmed appointment. Idempotent: an existing record is returned unchanged
 * (re-confirmation after a reschedule), so nothing is duplicated or reset.
 * ctx: { orgs, doctors, existing, at }
 */
export function determinePreparation(a, { orgs = [], doctors = [], existing = null, at = new Date().toISOString() } = {}) {
  if (!a) return { ok: false, error: 'not-found' }
  if (existing) return { ok: true, record: existing, created: false }
  if (!OPEN_STATUSES.includes(a.status)) return { ok: false, error: 'not-confirmed' }
  const org = orgs.find(o => o.id === a.providerId) || null
  const plan = planFor(a, org, doctors)
  return {
    ok: true,
    created: true,
    record: {
      apptId: a.id,
      patientId: a.patientId,
      providerId: a.providerId,
      visitKey: plan.visitKey,
      determinedAt: at,
      source: plan.source,
      payment: plan.payment,
      items: plan.items,
      tasks: {}
    }
  }
}

/** Patient-side guard shared by task updates, document links and payments. */
export function checkPatientPrep(s, apptId, actor = {}) {
  const a = (s?.appointments || []).find(x => x.id === apptId)
  if (!a) return { ok: false, error: 'not-found' }
  if (actor.role !== 'patient') return { ok: false, error: 'role-not-allowed' }
  if (a.patientId !== actor.patientId) return { ok: false, error: 'not-your-appointment' }
  const prep = (s.preparation || {})[apptId]
  if (!prep) return { ok: false, error: 'no-preparation' }
  if (a.status === 'Pending') return { ok: false, error: 'awaiting-confirmation' }
  if (!OPEN_STATUSES.includes(a.status)) return { ok: false, error: 'prep-closed' }
  return { ok: true, appt: a, prep }
}

/**
 * Complete or update one patient task: 'instructions' (acknowledge once), 'confirm-info' (confirm the contact
 * details, optionally another phone for this visit) or 'form' (short administrative form). Validated here, not
 * only in the form. Returns { ok, record } (the updated PrepRecord) or { ok: false, error, field }.
 */
export function applyPrepTask(s, apptId, itemId, input = {}, actor = {}, { at = new Date().toISOString() } = {}) {
  const g = checkPatientPrep(s, apptId, actor)
  if (!g.ok) return g
  const item = (g.prep.items || []).find(i => i.id === itemId)
  if (!item) return { ok: false, error: 'not-requested' }
  const prev = (g.prep.tasks || {})[itemId]
  let data
  switch (item.type) {
    case 'instructions':
      if (input.acknowledged !== true) return { ok: false, error: 'acknowledge-required' }
      if (prev && prev.done) return { ok: false, error: 'already' }
      data = { acknowledged: true }
      break
    case 'confirm-info': {
      const phone = clean(input.phone)
      if (!phone) return { ok: false, error: 'phone-required', field: 'phone' }
      if (!phoneOk(phone)) return { ok: false, error: 'phone-invalid', field: 'phone' }
      data = { phone }
      break
    }
    case 'form': {
      const contactPhone = clean(input.contactPhone)
      if (!contactPhone) return { ok: false, error: 'phone-required', field: 'contactPhone' }
      if (!phoneOk(contactPhone)) return { ok: false, error: 'phone-invalid', field: 'contactPhone' }
      if (!COMPANION.includes(input.companion)) return { ok: false, error: 'companion-required', field: 'companion' }
      const note = clean(input.note)
      if (note.length > FORM_NOTE_MAX) return { ok: false, error: 'note-too-long', field: 'note' }
      data = { contactPhone, companion: input.companion, note }
      break
    }
    default:
      return { ok: false, error: 'not-a-task' } // documents and payments have their own operations
  }
  if (prev && prev.done && JSON.stringify(prev.data) === JSON.stringify(data)) return { ok: false, error: 'already' }
  const task = { done: true, at, by: actor.name || 'Patient', data, ...(prev && prev.done ? { updatedFrom: prev.at } : {}) }
  return { ok: true, record: { ...g.prep, tasks: { ...(g.prep.tasks || {}), [itemId]: task } } }
}

/**
 * A patient upload made for the 'document' step of an appointment. The document is shared with the appointment's
 * provider and linked to its encounter, so the treating clinician can open it before the visit (GP §3.3.4) under
 * the normal record-access rules. Reception and provider admins never get its content. It is never marked reviewed.
 * Returns { ok, link: { apptId, itemId }, providerId, encounter } or an error.
 */
export function checkPrepUpload(s, link, actor = {}) {
  if (!link || !link.apptId) return { ok: false, error: 'missing' }
  const g = checkPatientPrep(s, link.apptId, actor)
  if (!g.ok) return g
  const item = (g.prep.items || []).find(i => i.id === (link.itemId || 'document'))
  if (!item || item.type !== 'document') return { ok: false, error: 'not-requested' }
  return { ok: true, link: { apptId: g.appt.id, itemId: item.id }, providerId: g.appt.providerId, encounter: g.appt.encounter || '' }
}

/** Patient uploads linked to a preparation step of this appointment (owner's own uploads only). */
export const linkedDocuments = (s, apptId, patientId) =>
  (s?.reports || []).filter(r => r.source === 'patient' && r.linkedTo && r.linkedTo.apptId === apptId && (!patientId || r.patientId === patientId))
