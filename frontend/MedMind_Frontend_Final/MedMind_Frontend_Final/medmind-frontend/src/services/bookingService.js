// MedMind patient booking — MOCK scheduling and request rules (Phase 2B.1, REC-11).
//
// Plain JS (no React) so the rules are unit-tested under Node, and so a real scheduling API can
// replace this module later without rewriting the screens. Nothing here talks to a server.
//
// What this module decides (all on local demo data):
//   - which slots a doctor (doctor-first / department-first) or a laboratory branch (test-first,
//     no doctor) offers on a date, and which of them are free and still in the future;
//   - which dates can be booked (today + 13 days, the handoff's 14-day range);
//   - whether a patient booking request is valid (free slot, not past, no clash with the patient's
//     own active bookings, not a repeat of an existing request);
//   - the request record that is saved in the shared demo state (status 'Pending');
//   - which patient actions (cancel, reschedule) an appointment allows.
//
// IMPORTANT: these checks run in one browser. They do not replace server-side validation and
// concurrency control (FR-13, FR-15): a real backend must re-check every slot on submit.
//
// Handoff references: P-20 / P-20-lab (slot picker, past slots hidden, range ≤ 14 days),
// P-21 (review, notes ≤ 2000, double-submit prevented), P-24 (front-desk handoff — nothing is
// confirmed by the patient app), P-27 (cancel needs a reason), P-28 (reschedule: same doctor or test),
// F-10 (front desk confirms pending bookings). Status enum: Confirmed · Pending · Completed ·
// Cancelled · No Show (doc 16).

import { offered as doctorOffered, m } from '../utils/slots.js'
import { shiftISO, dowOf, rangeISO } from '../utils/dates.js'

export const RANGE_DAYS = 14
export const NOTES_MAX = 2000
export const LAB_SLOT_MINUTES = 30

// Appointment statuses that hold a slot and count as "upcoming" for the patient.
export const ACTIVE_STATUSES = Object.freeze(['Pending', 'Confirmed', 'Checked In'])

export const CANCEL_REASONS = Object.freeze([
  { id: 'cant-attend', en: 'I can’t attend', ar: 'لا أستطيع الحضور' },
  { id: 'another-time', en: 'I need another time', ar: 'أحتاج موعدًا آخر' },
  { id: 'mistake', en: 'Booked by mistake', ar: 'حُجز عن طريق الخطأ' },
  { id: 'other', en: 'Another reason', ar: 'سبب آخر' }
])

const LAB_CATEGORIES = ['lab']
const HOSPITAL_CATEGORIES = ['general_hospital', 'specialized_hospital']

export const isLabProvider = p => !!p && LAB_CATEGORIES.includes(p.category)
export const isHospital = p => !!p && HOSPITAL_CATEGORIES.includes(p.category)

// Lab tests a patient can book: one per booking (V1). Collection logistics are not tests.
const NOT_A_TEST = /home sampling/i
// Tests the provider admin took off the menu (orgEdits.servicesOff) are not offered for NEW bookings.
export const labTestsOf = p => (isLabProvider(p) ? (p.services || []).filter(x => !NOT_A_TEST.test(x) && !(p.servicesOff || []).includes(x)) : [])

// ---------------------------------------------------------------------------
// Dates and times
// ---------------------------------------------------------------------------

export const bookableDates = today => rangeISO(today, RANGE_DAYS)

export const inRange = (date, today) => date >= today && date <= shiftISO(today, RANGE_DAYS - 1)

// Saturday-first weeks (doc 16 §6, doc 23): returns arrays of 7 ISO dates, Sat → Fri,
// covering every bookable date. Dates outside the range are still returned (shown disabled).
export function saturdayWeeks(today) {
  const days = bookableDates(today)
  const back = (dowOf(today) + 1) % 7 // days since the last Saturday (Sat = 6 → 0)
  let start = shiftISO(today, -back)
  const weeks = []
  while (start <= days[days.length - 1]) {
    weeks.push(rangeISO(start, 7))
    start = shiftISO(start, 7)
  }
  return weeks
}

// "Morning / Afternoon / Evening" are named by the time of day; the range shown next to a group is
// derived from the group's actual slots (DF-09), never a fixed label.
export const TIME_GROUPS = Object.freeze([
  { id: 'm', en: 'Morning', ar: 'صباحًا', from: 0, to: 12 * 60 },
  { id: 'a', en: 'Afternoon', ar: 'ظهرًا', from: 12 * 60, to: 17 * 60 },
  { id: 'e', en: 'Evening', ar: 'مساءً', from: 17 * 60, to: 24 * 60 }
])

export function groupSlots(slots) {
  return TIME_GROUPS.map(g => {
    const list = slots.filter(t => m(t) >= g.from && m(t) < g.to)
    return { ...g, slots: list, range: list.length ? `${list[0]}–${list[list.length - 1]}` : '' }
  }).filter(g => g.slots.length)
}

// ---------------------------------------------------------------------------
// Slots
// ---------------------------------------------------------------------------

// Lab branches book at branch level (no doctor). Hours come from the provider's published hours text
// in the sample directory ("Daily 07:00 - 23:00", "Sat-Thu 08:00 - 17:00"); Friday is closed for
// "Sat-Thu". If the hours can't be read, no slots are offered (the patient is sent to the front desk).
export function labHours(provider) {
  const txt = String(provider?.hours || '')
  const mm = txt.match(/(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})/)
  if (!mm) return null
  const start = Number(mm[1]) * 60 + Number(mm[2])
  let end = Number(mm[3]) * 60 + Number(mm[4])
  if (end === 0) end = 24 * 60
  const days = /sat\s*-\s*thu/i.test(txt) ? [6, 0, 1, 2, 3, 4] : [0, 1, 2, 3, 4, 5, 6]
  return { start, end, days }
}

const hhmm = n => `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`

export function labOffered(provider, date) {
  const h = labHours(provider)
  if (!h || !h.days.includes(dowOf(date))) return []
  const out = []
  for (let x = h.start; x + LAB_SLOT_MINUTES <= h.end; x += LAB_SLOT_MINUTES) out.push(hhmm(x))
  return out
}

// target: { kind: 'doctor', doctorId } | { kind: 'lab', providerId, branch }
const holds = (a, target, date, ignoreId) =>
  a.id !== ignoreId &&
  a.date === date &&
  ACTIVE_STATUSES.includes(a.status) &&
  (target.kind === 'lab'
    ? a.kind === 'lab' && a.providerId === target.providerId && a.branch === target.branch
    : a.doctorId === target.doctorId)

/**
 * Slots for a target on a date.
 * Returns { all, free } where `all` excludes past times and `free` additionally excludes held slots.
 * `ignoreId` lets a reschedule ignore the appointment being moved.
 */
export function slotsFor(s, target, date, { today, now, providers = [], ignoreId } = {}) {
  if (!target || !date || (today && !inRange(date, today))) return { all: [], free: [] }
  let all
  if (target.kind === 'lab') all = labOffered(providers.find(p => p.id === target.providerId), date)
  else if (target.doctorId) all = doctorOffered(s, target.doctorId, date)
  else all = []
  if (today && date === today && now) all = all.filter(t => t > now) // past slots hidden (P-20)
  const held = s.appointments.filter(a => holds(a, target, date, ignoreId)).map(a => a.time)
  return { all, free: all.filter(t => !held.includes(t)) }
}

export function firstFreeDate(s, target, opts) {
  for (const d of bookableDates(opts.today)) if (slotsFor(s, target, d, opts).free.length) return d
  return null
}

export function nextFree(s, target, opts) {
  const d = firstFreeDate(s, target, opts)
  return d ? { date: d, time: slotsFor(s, target, d, opts).free[0] } : null
}

export const targetOf = a =>
  a.kind === 'lab' ? { kind: 'lab', providerId: a.providerId, branch: a.branch } : { kind: 'doctor', doctorId: a.doctorId }

// ---------------------------------------------------------------------------
// Patient appointment views (shared by the dashboard, the appointments page and the assistant)
// ---------------------------------------------------------------------------

const byTime = (x, y) => (String(x.date) + x.time).localeCompare(String(y.date) + y.time)

export const isUpcoming = (a, today) => ACTIVE_STATUSES.includes(a.status) && String(a.date) >= today

export const upcomingFor = (list, patientId, today) =>
  list.filter(a => a.patientId === patientId && isUpcoming(a, today)).sort(byTime)

export function patientGroups(list, patientId, today) {
  const mine = list.filter(a => a.patientId === patientId)
  return {
    upcoming: mine.filter(a => isUpcoming(a, today) && a.status !== 'Pending').sort(byTime),
    requests: mine.filter(a => isUpcoming(a, today) && a.status === 'Pending').sort(byTime),
    past: mine.filter(a => ['Completed', 'No Show'].includes(a.status) || (ACTIVE_STATUSES.includes(a.status) && String(a.date) < today)).sort((x, y) => byTime(y, x)),
    cancelled: mine.filter(a => a.status === 'Cancelled').sort((x, y) => byTime(y, x))
  }
}

// P-26: cancelled or past → actions hidden. Checked-in visits are handled at the desk.
export const canPatientCancel = (a, today) => ['Pending', 'Confirmed'].includes(a.status) && String(a.date) >= today
export const canPatientReschedule = canPatientCancel

// ---------------------------------------------------------------------------
// Requests
// ---------------------------------------------------------------------------

const nextNumber = (list, prefix, base) =>
  list.reduce((mx, a) => {
    const n = Number(String(a.id || '').startsWith(prefix) ? String(a.id).slice(prefix.length) : NaN)
    return Number.isFinite(n) ? Math.max(mx, n) : mx
  }, base) + 1

/**
 * Validates a patient's booking request against the shared demo state.
 * input: { kind, patientId, providerId, branch, doctorId?, serviceName?, date, time, visit }
 */
export function validateRequest(s, input, { today, now, providers = [], ignoreId } = {}) {
  const { kind, patientId, providerId, doctorId, serviceName, date, time } = input || {}
  if (!patientId || !providerId || !date || !time) return { ok: false, error: 'missing' }
  if (kind === 'lab') {
    if (!serviceName) return { ok: false, error: 'missing-test' }
    if (doctorId) return { ok: false, error: 'lab-has-no-doctor' }
    // A new request must name a test the lab currently offers (a reschedule keeps the booked test).
    const lab = providers.find(p => p.id === providerId)
    if (!ignoreId && lab && !labTestsOf(lab).includes(serviceName)) return { ok: false, error: 'test-unavailable' }
  } else if (!doctorId) return { ok: false, error: 'missing-doctor' }
  if (!inRange(date, today) || (date === today && now && time <= now)) return { ok: false, error: 'past-slot' }

  const target = kind === 'lab' ? { kind: 'lab', providerId, branch: input.branch } : { kind: 'doctor', doctorId }
  // A repeat of a request the patient already has (same target, date and time): not a new booking.
  const same = s.appointments.find(a => a.id !== ignoreId && a.patientId === patientId && ACTIVE_STATUSES.includes(a.status) &&
    a.date === date && a.time === time && holds(a, target, date))
  if (same) return { ok: false, error: 'duplicate', existing: same }
  if (!slotsFor(s, target, date, { today, now, providers, ignoreId }).free.includes(time)) return { ok: false, error: 'slot-unavailable' }
  const clash = s.appointments.find(a => a.id !== ignoreId && a.patientId === patientId && ACTIVE_STATUSES.includes(a.status) && a.date === date && a.time === time)
  if (clash) return { ok: false, error: 'patient-conflict', existing: clash }
  return { ok: true }
}

export function buildRequest(s, input, opts = {}) {
  const v = validateRequest(s, input, opts)
  if (!v.ok) return v
  const at = opts.at || new Date().toISOString()
  const n = nextNumber(s.appointments, 'APT-', 20500)
  const id = 'APT-' + n
  const isLab = input.kind === 'lab'
  const record = {
    id,
    kind: isLab ? 'lab' : 'doctor',
    patientId: input.patientId,
    patientName: input.patientName || input.patientId,
    patientPhone: input.patientPhone || '',
    providerId: input.providerId,
    branch: input.branch || '',
    doctorId: isLab ? null : input.doctorId,
    specialty: isLab ? null : input.specialty || null,
    serviceName: isLab ? input.serviceName : null,
    visit: isLab ? 'In-person' : input.visit || 'In-person',
    date: input.date,
    time: input.time,
    symptoms: String(input.notes || '').trim().slice(0, NOTES_MAX),
    status: 'Pending',
    source: 'patient-app',
    requestedAt: at,
    encounter: '#ENC-' + (n - 20500 + 1100),
    teleconsultRoom: !isLab && input.visit === 'Online' ? `room-medmind-tele-${id.toLowerCase()}` : null,
    history: [{ status: 'Pending', at, by: 'Patient', note: 'Requested in the patient app' }]
  }
  return { ok: true, record }
}

// Patient cancel / withdraw (P-27: reason required).
export function applyCancel(a, { reason, by = 'Patient', today, at = new Date().toISOString() } = {}) {
  if (!a) return { ok: false, error: 'not-found' }
  if (a.status === 'Cancelled') return { ok: false, error: 'already-cancelled' }
  if (by === 'Patient' && !canPatientCancel(a, today)) return { ok: false, error: 'not-cancellable' }
  if (!CANCEL_REASONS.some(r => r.id === reason)) return { ok: false, error: 'reason-required' }
  const note = a.status === 'Pending' ? 'Request withdrawn' : 'Cancelled'
  return { ok: true, record: { ...a, status: 'Cancelled', cancelReason: reason, history: [...(a.history || []), { status: 'Cancelled', at, by, note }] } }
}

// Patient reschedule (P-28): same doctor or same lab test/branch; the change goes back to the front
// desk as a Pending request, so the patient app never confirms a time on its own.
export function applyReschedule(s, a, { date, time, today, now, providers = [], at = new Date().toISOString() } = {}) {
  if (!a) return { ok: false, error: 'not-found' }
  if (!canPatientReschedule(a, today)) return { ok: false, error: 'not-reschedulable' }
  if (a.date === date && a.time === time) return { ok: false, error: 'same-slot' }
  const v = validateRequest(s, { ...a, date, time, serviceName: a.serviceName }, { today, now, providers, ignoreId: a.id })
  if (!v.ok) return v
  return {
    ok: true,
    record: {
      ...a,
      date,
      time,
      status: 'Pending',
      rescheduledFrom: { date: a.date, time: a.time, status: a.status },
      history: [...(a.history || []), { status: 'Pending', at, by: 'Patient', note: `Reschedule requested from ${a.date} ${a.time}` }]
    }
  }
}

// Front desk confirms a pending booking (F-10 "Confirm (pending only)").
export function applyConfirm(a, { by = 'Front desk', at = new Date().toISOString() } = {}) {
  if (!a || a.status !== 'Pending') return { ok: false, error: 'not-confirmable' }
  return { ok: true, record: { ...a, status: 'Confirmed', history: [...(a.history || []), { status: 'Confirmed', at, by, note: 'Confirmed by the front desk' }] } }
}
