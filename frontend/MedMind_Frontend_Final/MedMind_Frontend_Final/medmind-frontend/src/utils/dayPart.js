// Part of day for a visit time (Phase 3B booking themes).
// Uses the same boundaries as the booking groups (services/bookingService TIME_GROUPS):
// morning before 12:00, afternoon 12:00–16:59, evening from 17:00. The device clock is never used,
// so the theme always describes the appointment, not the moment the patient is looking at it.
import { TIME_GROUPS } from '../services/bookingService.js'

export const DAY_PARTS = Object.freeze(['morning', 'afternoon', 'evening'])
const BY_GROUP = { m: 'morning', a: 'afternoon', e: 'evening' }

const minutes = t => {
  const m = /^(\d{1,2}):(\d{2})/.exec(String(t || ''))
  return m ? Number(m[1]) * 60 + Number(m[2]) : NaN
}

/** 'morning' | 'afternoon' | 'evening' for "HH:MM", or null for anything else. */
export function dayPartOf(time) {
  const v = minutes(time)
  if (Number.isNaN(v) || v < 0 || v >= 24 * 60) return null
  const g = TIME_GROUPS.find(x => v >= x.from && v < x.to)
  return g ? BY_GROUP[g.id] : null
}

const LABEL = {
  morning: ['Morning', 'الصباح'],
  afternoon: ['Afternoon', 'بعد الظهر'],
  evening: ['Evening', 'المساء']
}
const MOOD = {
  morning: ['Morning light', 'ضوء الصباح'],
  afternoon: ['Afternoon daylight', 'نور الظهيرة'],
  evening: ['Evening calm', 'هدوء المساء']
}
export const dayPartLabel = (part, ar = false) => (LABEL[part] ? LABEL[part][ar ? 1 : 0] : '')
export const dayPartMood = (part, ar = false) => (MOOD[part] ? MOOD[part][ar ? 1 : 0] : (ar ? 'اختر موعدًا لترى ضوءه' : 'Pick a time to see its light'))

/**
 * Position of the sun or moon on the sky arc for a time, in the 240 × 112 viewBox used by <DaySky>.
 * 06:00 sits on the left horizon and 21:00 on the right; times outside are clamped.
 */
export function skyPosition(time) {
  const v = minutes(time)
  const h = Number.isNaN(v) ? 9 : v / 60
  const t = Math.min(1, Math.max(0, (h - 6) / 15))
  const a = Math.PI * (1 - t)
  return { x: Math.round((120 + 100 * Math.cos(a)) * 10) / 10, y: Math.round((104 - 92 * Math.sin(a)) * 10) / 10 }
}
