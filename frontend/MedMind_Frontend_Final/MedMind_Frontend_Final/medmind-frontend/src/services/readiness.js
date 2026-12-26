// Appointment READINESS — derived, never stored (final frontend phase · GP §3.3.3.4 "validation and readiness").
//
// Plain JS, unit-tested. Readiness is computed every time from: the appointment status, its stored preparation
// record (services/preparationService.js), the patient's linked uploads (s.reports) and the simulated payment
// ledger (s.payments). There is no "ready" flag that could go stale.
//
// States:
//   none                   no preparation required (no record, or nothing to do)
//   required               preparation required, nothing done yet
//   partial                some required steps done
//   ready                  every required step done (optional ones may remain)
//   attention              action needed: a required step failed (declined simulated payment) or the visit is
//                          today / tomorrow with required steps still open (in-app reminder, GP §3.3.3.5)
//   awaiting-confirmation  a request (or a rescheduled visit) waiting for the front desk; progress is kept
//   closed                 the visit is completed or cancelled
// Only 'mandatory' and 'gating' items count. A 'gating' item (advance payment of an online consultation) must be
// done before the patient can join the call. Nothing here blocks check-in, lab work or any clinical action.
//
// Role views are separate selectors so each role sees only what it may see:
//   patient   everything about their own visit;
//   reception administrative summary + payment summary — no form answers, no document content;
//   doctor    preparation information (acknowledgements, form answers, linked documents they may open) — no payment;
//   lab       instruction / document status for lab bookings — no payment; never coupled to specimen or result.

import { LEVEL, REQUIRED_LEVELS, PAYMENT_POLICY } from './preparationPolicy.js'
import { linkedDocuments, OPEN_STATUSES } from './preparationService.js'
import { paymentStatusOf, PAY_STATUS } from './paymentSimulation.js'
import { shiftISO } from '../utils/dates.js'

export const READINESS = Object.freeze({
  NONE: 'none', REQUIRED: 'required', PARTIAL: 'partial', READY: 'ready', ATTENTION: 'attention',
  AWAITING: 'awaiting-confirmation', CLOSED: 'closed'
})

export const ITEM_STATE = Object.freeze({ DONE: 'done', TODO: 'todo', FAILED: 'failed', INFO: 'info' })

/** State of one checklist item. ctx: { prep, reports, payments, patientId } */
export function itemStateOf(item, ctx = {}) {
  if (!item) return ITEM_STATE.TODO
  if (item.level === LEVEL.INFO) return ITEM_STATE.INFO
  if (item.type === 'payment') {
    const st = paymentStatusOf(ctx.payments, ctx.prep && ctx.prep.apptId).status
    return st === PAY_STATUS.PAID ? ITEM_STATE.DONE : st === PAY_STATUS.FAILED ? ITEM_STATE.FAILED : ITEM_STATE.TODO
  }
  if (item.type === 'document') {
    const docs = linkedDocuments({ reports: ctx.reports || [] }, ctx.prep && ctx.prep.apptId, ctx.patientId)
    return docs.length ? ITEM_STATE.DONE : ITEM_STATE.TODO
  }
  const t = ((ctx.prep && ctx.prep.tasks) || {})[item.id]
  return t && t.done ? ITEM_STATE.DONE : ITEM_STATE.TODO
}

/**
 * Readiness of one appointment. s: demo state (appointments are not needed — the appointment is passed in).
 * Returns { state, required, done, optional, optionalDone, items[{…item, state}], canJoin, blockedBy, soon, prep }.
 */
export function readinessOf(a, s = {}, { today } = {}) {
  if (!a) return null
  const prep = (s.preparation || {})[a.id] || null
  const ctx = { prep, reports: s.reports || [], payments: s.payments || [], patientId: a.patientId }
  const items = prep ? (prep.items || []).map(i => ({ ...i, state: itemStateOf(i, ctx) })) : []
  const req = items.filter(i => REQUIRED_LEVELS.includes(i.level))
  const opt = items.filter(i => i.level === LEVEL.RECOMMENDED)
  const done = req.filter(i => i.state === ITEM_STATE.DONE).length
  const gating = items.filter(i => i.level === LEVEL.GATING)
  const blocked = gating.find(i => i.state !== ITEM_STATE.DONE) || null
  const soon = !!today && String(a.date) <= shiftISO(today, 1)
  const base = {
    required: req.length, done, optional: opt.length, optionalDone: opt.filter(i => i.state === ITEM_STATE.DONE).length,
    items, prep, soon, canJoin: !blocked, blockedBy: blocked ? blocked.id : null
  }
  if (['Completed', 'Cancelled', 'No Show'].includes(a.status)) return { ...base, state: READINESS.CLOSED, canJoin: false }
  if (a.status === 'Pending') return { ...base, state: READINESS.AWAITING, canJoin: false }
  if (!prep || items.every(i => i.level === LEVEL.INFO)) return { ...base, state: READINESS.NONE }
  if (done === req.length) return { ...base, state: READINESS.READY }
  if (req.some(i => i.state === ITEM_STATE.FAILED) || (soon && OPEN_STATUSES.includes(a.status))) return { ...base, state: READINESS.ATTENTION }
  return { ...base, state: done === 0 ? READINESS.REQUIRED : READINESS.PARTIAL }
}

/** Can the patient join this online consultation now? { ok } or { ok:false, reason }. Server must enforce too. */
export function joinCheck(a, s = {}, opts = {}) {
  const r = readinessOf(a, s, opts)
  if (!r) return { ok: false, reason: 'not-found' }
  if (a.visit !== 'Online') return { ok: false, reason: 'not-online' }
  if (!OPEN_STATUSES.includes(a.status)) return { ok: false, reason: 'not-open' }
  return r.canJoin ? { ok: true } : { ok: false, reason: 'advance-payment-required', item: r.blockedBy }
}

const payView = (prep, payments) => {
  const item = prep ? (prep.items || []).find(i => i.type === 'payment') : null
  if (!item) return null
  const st = paymentStatusOf(payments, prep.apptId)
  return { policy: item.policy, amount: item.amount, currency: item.currency, level: item.level, status: st.status, reference: st.paid ? st.paid.reference : null, attempts: st.attempts.length }
}

/** Patient view of their own appointment. Refuses another patient's appointment. */
export function patientPrepView(s, a, patientId, opts = {}) {
  if (!a || !patientId || a.patientId !== patientId) return null
  const r = readinessOf(a, s, opts)
  return { ...r, payment: payView(r.prep, s.payments), documents: linkedDocuments(s, a.id, patientId) }
}

/** Front desk: readiness and payment summary for own organisation. No form answers, no document content. */
export function receptionPrepSummary(s, a, actor = {}, opts = {}) {
  if (!a || actor.role !== 'reception' || a.providerId !== actor.orgId) return null
  const r = readinessOf(a, s, opts)
  return {
    state: r.state, required: r.required, done: r.done, soon: r.soon,
    items: r.items.filter(i => i.type !== 'payment').map(i => ({ id: i.id, type: i.type, level: i.level, state: i.state })),
    documentsProvided: linkedDocuments(s, a.id, a.patientId).length,
    payment: payView(r.prep, s.payments)
  }
}

/**
 * Treating doctor: preparation information for own appointment — acknowledgements, details/form answers and the
 * ids of linked documents (opened through the normal record-access rules). No payment information: readiness is
 * computed over the non-payment items, and a blocked join is reported without saying why.
 */
export function doctorPrepView(s, a, actor = {}, opts = {}) {
  if (!a || actor.role !== 'doctor' || a.doctorId !== actor.staffId || a.providerId !== actor.orgId) return null
  const r = readinessOf(a, s, opts)
  const items = r.items.filter(i => i.type !== 'payment')
  const req = items.filter(i => REQUIRED_LEVELS.includes(i.level))
  const tasks = (r.prep && r.prep.tasks) || {}
  return {
    hasPreparation: !!r.prep && items.length > 0,
    required: req.length,
    done: req.filter(i => i.state === ITEM_STATE.DONE).length,
    items: items.map(i => ({ id: i.id, type: i.type, level: i.level, state: i.state, at: tasks[i.id] ? tasks[i.id].at : null, data: i.type === 'form' || i.type === 'confirm-info' ? (tasks[i.id] || {}).data || null : null })),
    documentIds: linkedDocuments(s, a.id, a.patientId).map(d => d.id),
    patientCanJoin: a.visit === 'Online' ? r.canJoin : null
  }
}

/** Laboratory staff: instruction and document status of their own lab's bookings. No payment, no coupling. */
export function labPrepSummary(s, a, actor = {}, opts = {}) {
  if (!a || !['lab', 'reception'].includes(actor.role) || a.providerId !== actor.orgId) return null
  const r = readinessOf(a, s, opts)
  const items = r.items.filter(i => i.type !== 'payment')
  const req = items.filter(i => REQUIRED_LEVELS.includes(i.level))
  return {
    hasPreparation: !!r.prep && items.length > 0,
    required: req.length,
    done: req.filter(i => i.state === ITEM_STATE.DONE).length,
    items: items.map(i => ({ id: i.id, type: i.type, level: i.level, state: i.state })),
    documentsProvided: linkedDocuments(s, a.id, a.patientId).length
  }
}

/** The patient's confirmed visits that still need preparation, soonest first (dashboard and reminders). */
export function prepTodo(s, patientId, opts = {}) {
  return (s.appointments || [])
    .filter(a => a.patientId === patientId && OPEN_STATUSES.includes(a.status) && (!opts.today || String(a.date) >= opts.today))
    .map(a => ({ a, r: readinessOf(a, s, opts) }))
    .filter(x => [READINESS.REQUIRED, READINESS.PARTIAL, READINESS.ATTENTION].includes(x.r.state))
    .sort((x, y) => (x.a.date + x.a.time).localeCompare(y.a.date + y.a.time))
}

export const isAdvancePolicy = p => p === PAYMENT_POLICY.OPTIONAL || p === PAYMENT_POLICY.REQUIRED
