import { Badge } from '../common/ui'
import { providers, doctors, byId } from '../../data/mockProviders'
import { specialtyLabel } from '../../utils/labels'
import { tone } from '../../utils/status'
import { Sunrise, Sun, Moon } from 'lucide-react'
import { dayPartOf } from '../../utils/dayPart'

const DP_ICON = { morning: Sunrise, afternoon: Sun, evening: Moon }

// Western numerals in both languages (doc 16 §6 / doc 23; audit U-06).
const loc = ar => (ar ? 'ar-EG-u-nu-latn' : 'en-GB')
const part = (iso, ar, opt) => new Date(iso + 'T00:00:00').toLocaleDateString(loc(ar), opt)

// Patient-facing status words. A Pending request is shown as a request awaiting the front desk, never
// as a confirmed appointment (Phase 2B.1).
const STATUS = {
  Pending: { en: 'Pending · front desk to confirm', ar: 'قيد الانتظار · بانتظار تأكيد الاستقبال' },
  Confirmed: { en: 'Confirmed', ar: 'مؤكد' },
  'Checked In': { en: 'Checked in', ar: 'تم تسجيل الحضور' },
  Completed: { en: 'Completed', ar: 'مكتمل' },
  Cancelled: { en: 'Cancelled', ar: 'ملغى' },
  'No Show': { en: 'No show', ar: 'لم يحضر' }
}
export const statusText = (status, ar) => (STATUS[status] ? (ar ? STATUS[status].ar : STATUS[status].en) : status)

// What the appointment is for: a doctor visit or a lab test (no doctor).
export const isLabAppt = a => a.kind === 'lab' || (!a.doctorId && !!a.serviceName)
export const apptTitle = (a, ar = false) => {
  if (isLabAppt(a)) return a.serviceName
  const d = byId(doctors, a.doctorId)
  return `${d?.name || ''} · ${specialtyLabel(d?.specialty || a.specialty || '', ar)}`
}

/* Date tile — P-25-R1 (58 wide, limestone-150, weekday / day) and P-07-R1 (66 wide, on the focus panel, + month). */
export function DateTile({ date, ar, onDark, month }) {
  return (
    <span className={'date-tile' + (onDark ? ' on-dark' : '')} aria-hidden="true">
      <span className="dt-wd">{part(date, ar, { weekday: 'short' })}</span>
      <b className="tn">{part(date, ar, { day: 'numeric' })}</b>
      {month && <span className="dt-wd">{part(date, ar, { month: 'short' })}</span>}
    </span>
  )
}

/* Appointment cards — P-25-R1: date tile · Mono time + status chip · doctor or test · provider · branch.
   Actions (details, reschedule, cancel, join) sit in the card footer. Optional `extra(a)` adds one line under the
   provider (final phase: the visit's preparation status). */
export default function ApptCards({ rows, ar, actions, extra }) {
  return (
    <div className="appt-cards">
      {rows.map(a => {
        const p = byId(providers, a.providerId)
        const act = actions && actions(a)
        const full = new Date(a.date + 'T00:00:00').toLocaleDateString(loc(ar), { weekday: 'long', day: 'numeric', month: 'long' })
        const title = apptTitle(a, ar)
        const dp = dayPartOf(a.time)
        const DpIcon = DP_ICON[dp]
        return (
          <article key={a.id} className="appt-card" data-status={a.status} data-daypart={dp || 'none'} aria-label={`${title}, ${full}, ${a.time}, ${statusText(a.status, ar)}`}>
            <DateTile date={a.date} ar={ar} />
            <div className="ac-body">
              <div className="ac-top">
                {DpIcon && <span className="ac-dp" aria-hidden="true"><DpIcon size={14} /></span>}
                <bdi className="ac-time tn">{a.time}</bdi>
                <Badge tone={tone(a.status)}>{statusText(a.status, ar)}</Badge>
              </div>
              <p className="ac-title">{title}</p>
              <p className="ac-sub">{p?.name}{a.branch ? ` · ${a.branch}` : ''} · {a.visit === 'Online' ? (ar ? 'عن بُعد' : 'Online') : (ar ? 'حضوري' : 'In-person')}</p>
              {extra && extra(a)}
              {act && <div className="ac-actions">{act}</div>}
            </div>
          </article>
        )
      })}
    </div>
  )
}
