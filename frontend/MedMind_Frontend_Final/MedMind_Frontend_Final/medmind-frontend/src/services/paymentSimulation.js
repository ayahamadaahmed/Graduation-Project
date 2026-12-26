// SIMULATED advance payment (final frontend phase). Plain JS, unit-tested.
//
// THIS IS NOT A PAYMENT. No gateway is contacted, no card or bank details are requested or stored, and no money
// moves. The patient chooses the outcome on a clearly labelled simulation sheet ("simulate a successful payment" /
// "simulate a declined payment") so both the success and the failure → retry paths can be demonstrated.
//
// Stored state (demo): s.payments = [PaymentAttempt]  — a ledger of attempts; nothing is overwritten.
//   PaymentAttempt = { id, apptId, patientId, providerId, amount, currency, outcome: 'succeeded' | 'failed',
//                      attemptNo, at, reference, simulated: true }
// The payment status of an appointment is DERIVED from the ledger: paid (a succeeded attempt exists), failed (the
// latest attempt failed and none succeeded) or unpaid.
//
// Rules: only the appointment's own patient; only after the front desk has confirmed it; only for an advance
// policy with a known amount; never twice (a second success is refused, also inside the state update). Cancelling
// or rescheduling never deletes an attempt and never refunds automatically: a refund is the provider's decision
// outside MedMind (documented as a backend dependency).

import { checkPatientPrep } from './preparationService.js'
import { isPayableOnline } from './preparationPolicy.js'

export const PAY_OUTCOME = Object.freeze({ SUCCEEDED: 'succeeded', FAILED: 'failed' })
export const PAY_STATUS = Object.freeze({ PAID: 'paid', FAILED: 'failed', UNPAID: 'unpaid' })

export const attemptsFor = (payments = [], apptId) => (payments || []).filter(p => p.apptId === apptId)

/** { status, paid, last, attempts } for one appointment. */
export function paymentStatusOf(payments = [], apptId) {
  const attempts = attemptsFor(payments, apptId)
  const paid = attempts.find(p => p.outcome === PAY_OUTCOME.SUCCEEDED) || null
  const last = attempts.length ? attempts[attempts.length - 1] : null
  const status = paid ? PAY_STATUS.PAID : last && last.outcome === PAY_OUTCOME.FAILED ? PAY_STATUS.FAILED : PAY_STATUS.UNPAID
  return { status, paid, last, attempts }
}

/** May the signed-in patient start a (simulated) payment for this appointment now? */
export function checkPayment(s, apptId, actor = {}) {
  const g = checkPatientPrep(s, apptId, actor)
  if (!g.ok) return g
  if (g.appt.status !== 'Confirmed') return { ok: false, error: 'prep-closed' }
  const item = (g.prep.items || []).find(i => i.type === 'payment')
  if (!item || !isPayableOnline(item)) return { ok: false, error: 'no-online-payment' }
  if (paymentStatusOf(s.payments, apptId).status === PAY_STATUS.PAID) return { ok: false, error: 'already-paid' }
  return { ok: true, appt: g.appt, prep: g.prep, item }
}

/**
 * Records one simulated attempt with the outcome the patient chose. Returns { ok, attempt } or an error.
 * Called again inside the state update, so a double click cannot record two successful payments.
 */
export function simulatePayment(s, apptId, outcome, actor = {}, { at = new Date().toISOString() } = {}) {
  if (!Object.values(PAY_OUTCOME).includes(outcome)) return { ok: false, error: 'outcome-invalid' }
  const c = checkPayment(s, apptId, actor)
  if (!c.ok) return c
  const attemptNo = attemptsFor(s.payments, apptId).length + 1
  const seq = (s.payments || []).length + 1
  return {
    ok: true,
    attempt: {
      id: `SIMPAY-${String(seq).padStart(4, '0')}`,
      apptId,
      patientId: c.appt.patientId,
      providerId: c.appt.providerId,
      amount: c.item.amount,
      currency: c.item.currency,
      outcome,
      attemptNo,
      at,
      reference: outcome === PAY_OUTCOME.SUCCEEDED ? `SIM-${apptId}-${attemptNo}` : null,
      simulated: true
    }
  }
}

/**
 * What happens to a payment when the visit changes: kept as it is. For a cancelled visit that was paid, the screen
 * says refunds are handled by the provider (MedMind does not refund automatically). Returns a code for the screens.
 */
export function paymentAfterChange(a, payments = []) {
  const st = paymentStatusOf(payments, a && a.id)
  if (!a || st.status !== PAY_STATUS.PAID) return null
  if (a.status === 'Cancelled') return 'paid-before-cancellation'
  if (a.rescheduledFrom || (a.history || []).some(h => /Reschedule/i.test(h.note || ''))) return 'paid-kept-after-reschedule'
  return null
}
