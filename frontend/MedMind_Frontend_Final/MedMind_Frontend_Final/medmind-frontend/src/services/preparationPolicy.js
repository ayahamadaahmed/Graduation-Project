// Pre-visit preparation and payment POLICY (final frontend phase · GP §3.3.3 / §3.3.4, FR-17 context).
//
// Plain JS, unit-tested. Decides, for one appointment, which preparation steps its provider asks for and how
// payment is handled — before anything is stored. services/preparationService.js stores the result when the
// front desk confirms the visit; services/readiness.js derives readiness from it.
//
// Scope decisions (documented in FINAL_IMPLEMENTATION_REPORT.md):
//   - The GP describes advance payment as part of pre-session preparation; the SRS has no payment requirement and
//     the handoff excluded payments (DEC-15). So payment is a PER-PROVIDER, PER-VISIT-TYPE policy, never one rule for
//     every appointment, and every payment is a labelled simulation (no gateway, no card data, no money).
//   - Amounts come only from fees already in the sample directory (doctor fee / online fee, EGP). Laboratory tests
//     have no prices in the sample data, so a lab visit is always "price confirmed by the lab" and cannot be paid
//     online. A missing fee is never invented: the policy falls back to "price pending".
//   - A REQUIRED advance payment exists only for online consultations, where it gates joining the call. It never
//     gates in-person check-in, laboratory work or any clinical action.
//   - No provider configuration → the conservative default (doctor visits: pay at the facility; lab: price
//     pending; no steps), which is how every visit behaved before this phase.

import { PREP_CONFIG } from '../data/mockPreparation.js'
import { isLabProvider } from './bookingService.js'

export const PAYMENT_POLICY = Object.freeze({
  AT_FACILITY: 'at-facility',
  OPTIONAL: 'optional-advance',
  REQUIRED: 'required-advance',
  PRICE_PENDING: 'price-pending',
  NONE: 'none'
})
export const PAYMENT_POLICIES = Object.freeze(Object.values(PAYMENT_POLICY))

// How much an item matters for readiness:
//   informational — nothing to do (for example "pay at the reception desk");
//   recommended   — optional; never counts against readiness;
//   mandatory     — counts towards readiness; blocks nothing;
//   gating        — mandatory AND required before joining an online consultation (advance payment only).
export const LEVEL = Object.freeze({ INFO: 'informational', RECOMMENDED: 'recommended', MANDATORY: 'mandatory', GATING: 'gating' })
export const REQUIRED_LEVELS = Object.freeze([LEVEL.MANDATORY, LEVEL.GATING])

// Step types a provider can ask for (no form builder: four fixed, minimal steps).
export const STEP_TYPES = Object.freeze(['confirm-info', 'form', 'instructions', 'document'])
export const STEP_LEVELS = Object.freeze(['off', 'recommended', 'mandatory'])
export const VISIT_KEYS = Object.freeze(['In-person', 'Online', 'Lab'])
export const INSTRUCTIONS_MAX = 400
export const DOC_LABEL_MAX = 80
export const CURRENCY = 'EGP'

/** 'Lab' for laboratory bookings, otherwise the visit type ('Online' | 'In-person'). */
export const visitKeyOf = a => (!a ? null : a.kind === 'lab' || !a.doctorId ? 'Lab' : a.visit === 'Online' ? 'Online' : 'In-person')

/** Visit types an organisation offers (labs: 'Lab'; others: their visit types). */
export const visitKeysOf = org => {
  if (!org) return []
  if (isLabProvider(org)) return ['Lab']
  return (org.visits || ['In-person']).filter(v => v === 'In-person' || v === 'Online')
}

const DEFAULT_PAYMENT = key => (key === 'Lab' ? PAYMENT_POLICY.PRICE_PENDING : PAYMENT_POLICY.AT_FACILITY)

function normalizeSteps(steps = {}) {
  const out = {}
  for (const t of STEP_TYPES) {
    const st = steps[t]
    if (!st || !STEP_LEVELS.includes(st.level) || st.level === 'off') continue
    const step = { level: st.level }
    if (t === 'instructions') {
      if (st.customText && String(st.customText).trim()) step.customText = String(st.customText).trim().slice(0, INSTRUCTIONS_MAX)
      else if (st.text && (st.text.en || st.text.ar)) step.text = { en: st.text.en || st.text.ar, ar: st.text.ar || st.text.en }
      else continue // instructions without any text are not shown
    }
    if (t === 'document') {
      if (st.customLabel && String(st.customLabel).trim()) step.customLabel = String(st.customLabel).trim().slice(0, DOC_LABEL_MAX)
      else if (st.label) step.label = { en: st.label.en || st.label.ar, ar: st.label.ar || st.label.en }
    }
    out[t] = step
  }
  return out
}

/**
 * The provider's policy for a visit type: provider-admin settings (org.preparation, merged from orgEdits) first,
 * then the sample configuration, then the conservative default.
 * Returns { payment, steps, source: 'provider-admin' | 'provider' | 'default' }.
 */
export function resolvePolicy(org, key) {
  if (!org || !VISIT_KEYS.includes(key)) return { payment: DEFAULT_PAYMENT(key), steps: {}, source: 'default' }
  const own = org.preparation && org.preparation[key]
  const sample = PREP_CONFIG[org.id] && PREP_CONFIG[org.id][key]
  const cfg = own || sample
  if (!cfg) return { payment: DEFAULT_PAYMENT(key), steps: {}, source: 'default' }
  const payment = PAYMENT_POLICIES.includes(cfg.payment) ? cfg.payment : DEFAULT_PAYMENT(key)
  return { payment, steps: normalizeSteps(cfg.steps), source: own ? 'provider-admin' : 'provider' }
}

/** Fee from the sample directory for this appointment, or null when none is listed (never invented). */
export function feeFor(a, doctors = []) {
  const key = visitKeyOf(a)
  if (!a || key === 'Lab') return null
  const d = doctors.find(x => x.id === a.doctorId)
  const fee = d ? (key === 'Online' ? d.onlineFee : d.fee) : null
  return Number.isFinite(fee) && fee > 0 ? fee : null
}

/**
 * The payment policy that actually applies to this appointment:
 *   - no known fee → 'price-pending' (except 'none', which needs no amount);
 *   - 'required-advance' outside online consultations → 'optional-advance' (defensive: settings validation already
 *     refuses it, and nothing may block in-person check-in or lab work).
 * Returns { policy, amount, currency, level }.
 */
export function effectivePayment(a, org, doctors = []) {
  const key = visitKeyOf(a)
  const { payment } = resolvePolicy(org, key)
  const amount = feeFor(a, doctors)
  let policy = payment
  if (policy === PAYMENT_POLICY.REQUIRED && key !== 'Online') policy = PAYMENT_POLICY.OPTIONAL
  if (policy !== PAYMENT_POLICY.NONE && policy !== PAYMENT_POLICY.PRICE_PENDING && amount == null) policy = PAYMENT_POLICY.PRICE_PENDING
  const level = policy === PAYMENT_POLICY.REQUIRED ? LEVEL.GATING : policy === PAYMENT_POLICY.OPTIONAL ? LEVEL.RECOMMENDED : LEVEL.INFO
  return { policy, amount: policy === PAYMENT_POLICY.PRICE_PENDING || policy === PAYMENT_POLICY.NONE ? null : amount, currency: CURRENCY, level }
}

/** Can the patient pay this item online (simulated)? Only advance policies with a known amount. */
export const isPayableOnline = p => !!p && (p.policy === PAYMENT_POLICY.OPTIONAL || p.policy === PAYMENT_POLICY.REQUIRED) && p.amount > 0

/**
 * The checklist the provider would ask for, before it is stored. Order: details, form, instructions, document,
 * payment. Used for the booking preview and, at confirmation, by preparationService.determinePreparation.
 */
export function planFor(a, org, doctors = []) {
  const key = visitKeyOf(a)
  const policy = resolvePolicy(org, key)
  const items = []
  for (const t of STEP_TYPES) {
    const st = policy.steps[t]
    if (!st) continue
    const item = { id: t, type: t, level: st.level === 'mandatory' ? LEVEL.MANDATORY : LEVEL.RECOMMENDED }
    if (t === 'instructions') {
      if (st.customText) item.customText = st.customText
      else { item.text = st.text; item.sample = policy.source === 'provider' }
    }
    if (t === 'document') {
      if (st.customLabel) item.customLabel = st.customLabel
      else if (st.label) item.label = st.label
    }
    items.push(item)
  }
  const pay = effectivePayment(a, org, doctors)
  items.push({ id: 'payment', type: 'payment', level: pay.level, policy: pay.policy, amount: pay.amount, currency: pay.currency })
  return { visitKey: key, source: policy.source, payment: pay, items }
}

/** True when the plan asks the patient to do something (any non-informational item). */
export const hasActions = plan => !!plan && (plan.items || []).some(i => i.level !== LEVEL.INFO)

/**
 * Provider-admin settings for one visit type of their own organisation (no form builder: payment policy, four step
 * levels, the instruction text and the document label). Returns { ok, value } or { ok: false, error, field }.
 */
export function validatePrepSettings(actor = {}, org, key, input = {}) {
  if (actor.role !== 'provider') return { ok: false, error: 'not-authorised' }
  if (!org || org.id !== actor.orgId) return { ok: false, error: 'other-provider' }
  if (org.status && org.status !== 'Active') return { ok: false, error: 'provider-suspended' }
  if (!visitKeysOf(org).includes(key)) return { ok: false, error: 'visit-type-not-offered' }
  const payment = input.payment
  if (!PAYMENT_POLICIES.includes(payment)) return { ok: false, error: 'payment-policy-invalid', field: 'payment' }
  if (payment === PAYMENT_POLICY.REQUIRED && key !== 'Online') return { ok: false, error: 'required-advance-online-only', field: 'payment' }
  if (key === 'Lab' && (payment === PAYMENT_POLICY.OPTIONAL || payment === PAYMENT_POLICY.REQUIRED || payment === PAYMENT_POLICY.AT_FACILITY)) {
    // Lab test prices are not part of the sample data; showing a payable amount would be invented.
    return { ok: false, error: 'lab-price-unknown', field: 'payment' }
  }
  const steps = {}
  for (const t of STEP_TYPES) {
    const st = (input.steps || {})[t] || { level: 'off' }
    if (!STEP_LEVELS.includes(st.level)) return { ok: false, error: 'step-level-invalid', field: t }
    if (st.level === 'off') continue
    const step = { level: st.level }
    if (t === 'instructions') {
      const text = String(st.customText || '').trim()
      if (!text) return { ok: false, error: 'instructions-required', field: 'instructions' }
      if (text.length > INSTRUCTIONS_MAX) return { ok: false, error: 'instructions-too-long', field: 'instructions' }
      step.customText = text
    }
    if (t === 'document') {
      const label = String(st.customLabel || '').trim()
      if (!label) return { ok: false, error: 'document-label-required', field: 'document' }
      if (label.length > DOC_LABEL_MAX) return { ok: false, error: 'document-label-too-long', field: 'document' }
      step.customLabel = label
    }
    steps[t] = step
  }
  return { ok: true, value: { payment, steps } }
}

/** The editable form of an organisation's current policy (sample texts become editable custom text). */
export function settingsFormOf(org, key, lang = 'en') {
  const p = resolvePolicy(org, key)
  const steps = {}
  for (const t of STEP_TYPES) {
    const st = p.steps[t]
    steps[t] = { level: st ? st.level : 'off' }
    if (t === 'instructions') steps[t].customText = st ? (st.customText || (st.text ? st.text[lang === 'ar' ? 'ar' : 'en'] : '')) : ''
    if (t === 'document') steps[t].customLabel = st ? (st.customLabel || (st.label ? st.label[lang === 'ar' ? 'ar' : 'en'] : '')) : ''
  }
  return { payment: p.payment, steps, source: p.source }
}
