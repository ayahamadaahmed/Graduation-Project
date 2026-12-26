import { todayISO, dowOf, rangeISO } from './dates.js'

// Today's local date, computed from new Date() at load time. Nothing in the app should hardcode a date.
export const TODAY = todayISO()
export { todayISO }

export const m = t => {
  const [h, x] = t.split(':').map(Number)
  return h * 60 + x
}
const t2 = n => String(Math.floor(n / 60)).padStart(2, '0') + ':' + String(n % 60).padStart(2, '0')
const p = n => String(n).padStart(2, '0')
export const dow = d => dowOf(d)
export const addDays = (d, n) => rangeISO(d, n)
export const age = dob => Math.floor((new Date(TODAY) - new Date(dob)) / 31557600000)
// Slots the doctor offers on a date, from enabled work rules minus breaks, unless the date is blocked.
export function offered(s, doctorId, date) {
  // A doctor profile set inactive by the provider admin offers no new slots (Phase 2B Final).
  if (s.doctorEdits?.[doctorId]?.status === 'Inactive') return []
  if (s.blocked.some(b => b.doctorId === doctorId && b.date === date)) return []
  const rs = s.availability.filter(r => r.doctorId === doctorId && r.enabled && r.days.includes(dow(date)))
  const brk = rs.filter(r => r.kind === 'break')
  const out = new Set()
  rs.filter(r => r.kind === 'work').forEach(r => {
    for (let x = m(r.start); x + r.duration <= m(r.end); x += r.duration)
      if (!brk.some(b => x < m(b.end) && x + r.duration > m(b.start))) out.add(t2(x))
  })
  return [...out].sort()
}
export const bookedTimes = (s, d, date) =>
  s.appointments.filter(a => a.doctorId === d && a.date === date && a.status !== 'Cancelled').map(a => a.time)
export const freeSlots = (s, d, date) => {
  const b = bookedTimes(s, d, date)
  return offered(s, d, date).filter(t => !b.includes(t))
}
// Future active appointments no longer covered by the doctor's availability.
// Pending patient requests hold their slot too (Phase 2B.1); lab bookings have no doctor and are skipped.
export const conflicts = s =>
  s.appointments
    .filter(a => a.doctorId && a.date > TODAY && ['Confirmed', 'Checked In', 'Pending'].includes(a.status) && !offered(s, a.doctorId, a.date).includes(a.time))
    .map(a => a.id)
export const nextSlot = (s, d, dates) => {
  for (const x of dates) {
    const f = freeSlots(s, d, x)
    if (f.length) return { date: x, time: f[0] }
  }
  return null
}
