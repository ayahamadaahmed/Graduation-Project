// In-app notifications (Phase 3B, FR-17 frontend part).
//
// Notifications are DERIVED from the shared demo state: appointment, escalation, lab-report and record
// history that already exists. Nothing new is stored except which notifications a person has read
// (`notifSeen[email]`, a list of ids). Because each id is built from the record id and the index of the
// history entry (for example `appt:APT-20470:2`), a reload or a re-render never creates a duplicate.
//
// Scope rules (mirror the 2B Final permission matrix):
//   patient   — only their own appointments, their own front-desk requests and records they may see
//               (released results, released notes). Never unreleased results or another patient's data.
//   reception — requests and status changes of their own organisation; assistant requests for that queue.
//   doctor    — their own schedule and their own AI documentation drafts.
//   lab       — their lab's bookings and results; second-review requests only for reviewers, never their own.
//   provider  — their organisation's booking activity (administrative view: no symptoms, no results).
//   admin     — refused actions recorded in the audit log.
// Notifications carry no clinical values: a title, a date or reference, and a link to the screen where
// the person's normal access rules apply.
//
// This is not message delivery. Nothing is sent by SMS, e-mail or push; a real backend would own both the
// events and the read state.

import { patientCanSee, originOf, ORIGIN, noteReleased } from './recordAccess.js'
import { isLabAppointment } from './labWorkflow.js'
import { readinessOf, READINESS, ITEM_STATE } from './readiness.js'
import { linkedDocuments } from './preparationService.js'
import { REQUIRED_LEVELS } from './preparationPolicy.js'

export const NOTIF_CATEGORIES = Object.freeze(['visits', 'requests', 'records', 'lab', 'admin'])
export const NOTIF_LIMIT = 40

const CAT_LABEL = {
  visits: ['Visits', 'الزيارات'],
  requests: ['Requests', 'الطلبات'],
  records: ['Records', 'السجلات'],
  lab: ['Lab', 'المختبر'],
  admin: ['Administration', 'الإدارة']
}
export const categoryLabel = (c, lang = 'en') => (CAT_LABEL[c] ? CAT_LABEL[c][lang === 'ar' ? 1 : 0] : c)

// "Sun 27 Dec · 10:30" with Western digits in both languages (doc 23).
export const fmtDay = (iso, lang = 'en') => {
  if (!iso) return ''
  const d = new Date(String(iso).slice(0, 10) + 'T12:00:00')
  if (Number.isNaN(d.getTime())) return String(iso)
  return d.toLocaleDateString(lang === 'ar' ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
}
const when = (a = {}, lang = 'en') => [fmtDay(a.date, lang), a.time].filter(Boolean).join(' · ')
const tr = (lang, en, ar) => (lang === 'ar' ? ar : en)

// Titles for appointment history entries, by audience.
function apptTitle(h, audience, lang) {
  const moved = /Rescheduled by the front desk/i.test(h.note || '')
  const resched = /Reschedule requested/i.test(h.note || '')
  if (audience === 'patient') {
    if (moved) return tr(lang, 'Your visit was moved', 'تم تغيير موعد زيارتك')
    switch (h.status) {
      case 'Confirmed': return tr(lang, 'Your visit is confirmed', 'تم تأكيد زيارتك')
      case 'Cancelled': return tr(lang, 'Your visit was cancelled', 'تم إلغاء زيارتك')
      case 'Checked In': return tr(lang, 'You are checked in', 'تم تسجيل وصولك')
      case 'Completed': return tr(lang, 'Your visit is complete', 'اكتملت زيارتك')
      case 'No Show': return tr(lang, 'Visit marked as not attended', 'سُجّلت الزيارة كغياب')
      default: return null
    }
  }
  if (audience === 'desk' || audience === 'provider') {
    if (h.status === 'Pending' && h.by === 'Patient') return resched ? tr(lang, 'Reschedule requested', 'طلب تغيير موعد') : tr(lang, 'New booking request', 'طلب حجز جديد')
    if (h.status === 'Cancelled' && h.by === 'Patient') return tr(lang, 'Cancelled by the patient', 'ألغاه المريض')
    return null
  }
  if (audience === 'doctor') {
    if (moved) return tr(lang, 'A visit in your schedule was moved', 'تم تغيير موعد زيارة في جدولك')
    switch (h.status) {
      case 'Confirmed': return tr(lang, 'Visit confirmed in your schedule', 'تأكدت زيارة في جدولك')
      case 'Checked In': return tr(lang, 'Patient checked in', 'وصل المريض')
      case 'Cancelled': return tr(lang, 'A visit in your schedule was cancelled', 'أُلغيت زيارة في جدولك')
      default: return null
    }
  }
  if (audience === 'lab') {
    if (h.status === 'Checked In') return tr(lang, 'Patient checked in for a test', 'وصل مريض لإجراء تحليل')
    if (h.status === 'Pending' && h.by === 'Patient') return tr(lang, 'New test booking request', 'طلب حجز تحليل جديد')
    return null
  }
  return null
}

const stampOf = h => (h && h.at) || ''

function fromAppointments(list, pick, audience, link, lang, nameFor) {
  const out = []
  for (const a of list) {
    if (!pick(a)) continue
    ;(a.history || []).forEach((h, i) => {
      // A patient is never notified about their own action.
      if (audience === 'patient' && h.by === 'Patient') return
      const title = apptTitle(h, audience, lang)
      if (!title) return
      const who = nameFor ? nameFor(a) : ''
      out.push({ id: `appt:${a.id}:${i}`, cat: 'visits', at: stampOf(h), title, body: [who, when(a, lang)].filter(Boolean).join(' · '), to: typeof link === 'function' ? link(a) : link, ref: a.id })
    })
  }
  return out
}

/**
 * All notifications for the signed-in actor, newest first.
 * @param {object} s     demo state
 * @param {object} actor actorOf(user): { role, email, orgId, staffId, patientId, reviewer, name }
 */
// The patient's appointment details (same deep link as the dashboard): requests tab while Pending.
export const apptDetailsLink = a => `/patient/appointments?tab=${a.status === 'Pending' ? 'requests' : a.status === 'Cancelled' ? 'cancelled' : ['Completed', 'No Show'].includes(a.status) ? 'past' : 'upcoming'}&open=${a.id}`

// Final phase: preparation and simulated-payment notifications for the patient, derived with stable ids
// (prep:<appt>:set, prep:<appt>:ready, prep:<appt>:reminder:<date>, pay:<attempt>) so nothing is duplicated.
// In-app only: nothing is sent by SMS, e-mail or push.
export function fromPreparation(s, pid, lang, today) {
  const out = []
  for (const a of s.appointments || []) {
    if (a.patientId !== pid) continue
    const prep = (s.preparation || {})[a.id]
    if (!prep) continue
    const r = readinessOf(a, s, { today })
    const actionable = r.items.some(i => i.level !== 'informational')
    const body = [when(a, lang)].filter(Boolean).join(' · ')
    if (actionable && r.state !== READINESS.CLOSED) {
      const steps = r.required
        ? tr(lang, `${r.required} required ${r.required === 1 ? 'step' : 'steps'}`, `${r.required} ${r.required === 1 ? 'خطوة مطلوبة' : 'خطوات مطلوبة'}`)
        : tr(lang, 'optional steps', 'خطوات اختيارية')
      out.push({ id: `prep:${a.id}:set`, cat: 'visits', at: prep.determinedAt, title: tr(lang, 'Prepare for your visit', 'استعد لزيارتك'), body: [steps, body].filter(Boolean).join(' · '), to: `/patient/prepare/${a.id}`, ref: a.id })
    }
    if (r.state === READINESS.READY && r.required > 0) {
      const tasks = prep.tasks || {}
      const stamps = r.items.filter(i => REQUIRED_LEVELS.includes(i.level) && i.state === ITEM_STATE.DONE).map(i => {
        if (i.type === 'payment') { const paid = (s.payments || []).find(p => p.apptId === a.id && p.outcome === 'succeeded'); return paid ? paid.at : '' }
        if (i.type === 'document') { const d = linkedDocuments(s, a.id, pid)[0]; return d ? ((d.history || [])[0] || {}).at || '' : '' }
        return (tasks[i.id] || {}).at || ''
      })
      out.push({ id: `prep:${a.id}:ready`, cat: 'visits', at: stamps.sort().pop() || prep.determinedAt, title: tr(lang, 'You are ready for your visit', 'أنت مستعد لزيارتك'), body, to: `/patient/prepare/${a.id}`, ref: a.id })
    }
    if (r.state === READINESS.ATTENTION && r.soon && today) {
      out.push({ id: `prep:${a.id}:reminder:${a.date}`, cat: 'visits', at: `${today}T08:00:00`, title: tr(lang, 'Reminder: finish preparing for your visit', 'تذكير: أكمل الاستعداد لزيارتك'), body, to: `/patient/prepare/${a.id}`, ref: a.id })
    }
  }
  for (const p of s.payments || []) {
    if (p.patientId !== pid) continue
    const ok = p.outcome === 'succeeded'
    out.push({
      id: `pay:${p.id}`, cat: 'visits', at: p.at,
      title: ok ? tr(lang, 'Advance payment recorded (simulation)', 'تم تسجيل الدفع المسبق (محاكاة)') : tr(lang, 'Simulated payment declined · nothing was charged', 'رُفض الدفع المحاكى · لم يُخصم أي مبلغ'),
      body: `${p.currency} ${p.amount}` + (ok && p.reference ? ` · ${p.reference}` : ''),
      to: `/patient/prepare/${p.apptId}`, ref: p.apptId
    })
  }
  return out
}

export function deriveNotifications(s, actor, { lang = 'en', today } = {}) {
  if (!s || !actor || !actor.role || actor.role === 'blocked') return []
  const appts = s.appointments || []
  let out = []

  switch (actor.role) {
    case 'patient': {
      const pid = actor.patientId
      if (!pid) return []
      // Final phase: each visit notification opens that appointment's details (FR-17 · "where to track").
      out = fromAppointments(appts, a => a.patientId === pid, 'patient', apptDetailsLink, lang)
      out.push(...fromPreparation(s, pid, lang, today))
      for (const e of s.escalations || []) {
        if (e.patientId !== pid) continue
        ;(e.history || []).forEach((h, i) => {
          if (i === 0) return
          const title = h.status === 'Assigned'
            ? tr(lang, `Front desk picked up request ${e.ref}`, `استلم الاستقبال الطلب ${e.ref}`)
            : h.status === 'Resolved' ? tr(lang, `Request ${e.ref} is resolved`, `تمت معالجة الطلب ${e.ref}`) : null
          if (title) out.push({ id: `esc:${e.id}:${i}`, cat: 'requests', at: stampOf(h), title, body: e.providerName || '', to: '/patient/assistant', ref: e.ref })
        })
      }
      for (const r of s.reports || []) {
        if (!patientCanSee(r, pid) || originOf(r) === ORIGIN.UPLOAD) continue
        const at = r.releasedAt || r.release?.at || stampOf([...(r.history || [])].reverse().find(h => /Released/i.test(h.status))) || r.date || ''
        out.push({ id: `rep:${r.id}`, cat: 'records', at, title: tr(lang, 'New in your record', 'جديد في سجلك'), body: r.name || r.title || r.id, to: `/patient/reports/${r.id}`, ref: r.id })
      }
      for (const n of s.notes || []) {
        if (n.patientId !== pid || !noteReleased(n)) continue
        out.push({ id: `note:${n.id}`, cat: 'records', at: n.release?.at || '', title: tr(lang, 'A visit note was released to you', 'تمت مشاركة ملاحظة زيارة معك'), body: n.encounter || '', to: '/patient/record', ref: n.id })
      }
      break
    }
    case 'reception': {
      const org = actor.orgId
      if (!org) return []
      const pName = a => a.patientName || a.patientId
      out = fromAppointments(appts, a => a.providerId === org, 'desk', '/reception/requests', lang, pName)
      for (const e of s.escalations || []) {
        if (e.tenantId !== org) continue
        const h0 = (e.history || [])[0]
        out.push({ id: `esc:${e.id}:0`, cat: 'requests', at: stampOf(h0) || e.createdAt, title: tr(lang, `Assistant request ${e.ref}`, `طلب من المساعد ${e.ref}`), body: e.patientName || '', to: '/reception/escalations', ref: e.ref })
      }
      break
    }
    case 'doctor': {
      const me = actor.staffId
      if (!me) return []
      out = fromAppointments(appts, a => a.doctorId === me, 'doctor', '/doctor/schedule', lang, a => a.patientName || a.patientId)
      for (const r of s.reports || []) {
        if (originOf(r) !== ORIGIN.AI || r.doctorId !== me || r.status !== 'Pending Review') continue
        out.push({ id: `ai:${r.id}`, cat: 'records', at: r.date || '', title: tr(lang, 'AI draft waiting for your review', 'مسودة ذكاء اصطناعي بانتظار مراجعتك'), body: r.encounter || r.id, to: `/doctor/ai-reports/${r.id}`, ref: r.id })
      }
      break
    }
    case 'lab': {
      const org = actor.orgId
      if (!org) return []
      out = fromAppointments(appts, a => a.providerId === org && isLabAppointment(a), 'lab', '/lab/bookings', lang, a => a.patientName || a.patientId)
      for (const r of s.reports || []) {
        if (r.providerId !== org || r.source !== 'provider') continue
        ;(r.history || []).forEach((h, i) => {
          let title = null
          let to = '/lab/queue'
          if (h.status === 'Under Review' && actor.reviewer && h.by !== actor.name) { title = tr(lang, 'Result waiting for second review', 'نتيجة بانتظار المراجعة الثانية'); to = `/lab/review/${r.id}` }
          else if (h.status === 'Draft' && /^Returned for correction/.test(h.note || '')) title = tr(lang, 'Result returned for correction', 'أُعيدت نتيجة للتصحيح')
          else if (h.status === 'Released') title = tr(lang, 'Result released to the patient', 'تمت مشاركة نتيجة مع المريض')
          if (title) out.push({ id: `lab:${r.id}:${i}`, cat: 'lab', at: stampOf(h), title, body: r.id, to, ref: r.id })
        })
      }
      break
    }
    case 'provider': {
      const org = actor.orgId
      if (!org) return []
      out = fromAppointments(appts, a => a.providerId === org, 'provider', '/provider/appointments', lang)
      break
    }
    case 'admin': {
      for (const e of s.audit || []) {
        if (e.result !== 'Blocked') continue
        out.push({ id: `audit:${e.id}`, cat: 'admin', at: e.at || '', time: e.time, title: tr(lang, 'Refused action recorded', 'تم تسجيل إجراء مرفوض'), body: `${e.user} · ${e.action}`.slice(0, 120), to: '/admin/audit', ref: String(e.id) })
      }
      break
    }
    default:
      return []
  }

  // Deduplicate by id (defensive), newest first, capped.
  const seen = new Set()
  return out
    .filter(n => (seen.has(n.id) ? false : (seen.add(n.id), true)))
    .sort((a, b) => String(b.at).localeCompare(String(a.at)))
    .slice(0, NOTIF_LIMIT)
}

/** Unread = derived ids the person has not marked as read. */
export const unreadOf = (list, seen = []) => {
  const set = new Set(seen || [])
  return list.filter(n => !set.has(n.id))
}

/** Read state stored per account e-mail; ids only, capped so local storage stays small. */
export const markSeen = (seenMap = {}, email, ids = []) => {
  if (!email) return seenMap
  const key = String(email).toLowerCase()
  const merged = [...new Set([...(seenMap[key] || []), ...ids])].slice(-400)
  return { ...seenMap, [key]: merged }
}

export const seenFor = (seenMap = {}, email) => (email ? seenMap[String(email).toLowerCase()] || [] : [])

/** Human time for a stamp: "Today 14:30", or the date. Times are shown as stored (demo data). */
export function stampLabel(n, today, lang = 'en') {
  if (!n) return ''
  if (n.time && !n.at) return n.time
  const at = String(n.at || '')
  const d = at.slice(0, 10)
  const t = at.length > 10 ? at.slice(11, 16) : ''
  if (d && d === today) return (lang === 'ar' ? 'اليوم' : 'Today') + (t ? ' · ' + t : '')
  return [fmtDay(d, lang), t].filter(Boolean).join(' · ')
}
