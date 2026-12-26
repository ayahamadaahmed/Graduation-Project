import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bell, CalendarDays, LifeBuoy, FileText, FlaskConical, ShieldCheck, Check } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { useDialogFocus } from '../common/ui'
import { deriveNotifications, unreadOf, seenFor, categoryLabel, stampLabel } from '../../services/notificationService'
import { TODAY } from '../../utils/slots'

const CAT_ICON = { visits: CalendarDays, requests: LifeBuoy, records: FileText, lab: FlaskConical, admin: ShieldCheck }

/* In-app notification centre (Phase 3B, FR-17 frontend part).
   Items are derived from shared demo events for the signed-in role only (services/notificationService);
   read state is kept per account. It is not message delivery: nothing is sent by SMS, e-mail or push.
   Web: a popover under the bell. Phones: a bottom sheet. */
export function useNotifications() {
  const s = useDemo()
  const list = useMemo(() => deriveNotifications(s, s.actor, { lang: s.lang, today: TODAY }),
    [s.appointments, s.escalations, s.reports, s.notes, s.audit, s.preparation, s.payments, s.actor?.role, s.actor?.patientId, s.actor?.staffId, s.actor?.orgId, s.actor?.reviewer, s.lang]) // eslint-disable-line react-hooks/exhaustive-deps
  const seen = seenFor(s.notifSeen, s.user?.email)
  const unread = unreadOf(list, seen)
  return { list, unread, seen, markRead: s.markNotificationsRead }
}

function Panel({ asSheet, onClose, ar }) {
  const { list, unread, markRead } = useNotifications()
  const [filter, setFilter] = useState('all')
  const nav = useNavigate()
  const unreadIds = new Set(unread.map(n => n.id))
  const cats = [...new Set(list.map(n => n.cat))]
  const shown = list.filter(n => filter === 'all' ? true : filter === 'unread' ? unreadIds.has(n.id) : n.cat === filter)
  const L = (en, a) => (ar ? a : en)

  const open = n => {
    markRead([n.id])
    onClose()
    nav(n.to)
  }

  return (
    <>
      <div className="nc-head">
        <h2 id="nc-title">{L('Notifications', 'الإشعارات')}</h2>
        {unread.length > 0 && (
          <button type="button" className="btn ghost s" onClick={() => markRead(unread.map(n => n.id))}>
            <Check size={15} aria-hidden="true" />{L('Mark all as read', 'تحديد الكل كمقروء')}
          </button>
        )}
      </div>
      <div className="nc-tabs" role="group" aria-label={L('Filter notifications', 'تصفية الإشعارات')}>
        <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>{L('All', 'الكل')} · {list.length}</button>
        <button type="button" aria-pressed={filter === 'unread'} onClick={() => setFilter('unread')}>{L('Unread', 'غير مقروء')} · {unread.length}</button>
        {cats.length > 1 && cats.map(c => (
          <button key={c} type="button" aria-pressed={filter === c} onClick={() => setFilter(c)}>{categoryLabel(c, ar ? 'ar' : 'en')}</button>
        ))}
      </div>
      {shown.length === 0 ? (
        <div className="nc-empty" data-testid="nc-empty">
          <span className="ei"><Bell size={22} aria-hidden="true" /></span>
          <b>{filter === 'unread' ? L('You’re all caught up', 'لا توجد إشعارات جديدة') : L('No notifications yet', 'لا توجد إشعارات بعد')}</b>
          <span>{L('Updates about your visits, requests and records appear here.', 'تظهر هنا التحديثات الخاصة بزياراتك وطلباتك وسجلاتك.')}</span>
        </div>
      ) : (
        <ul className="nc-list" data-testid="nc-list">
          {shown.map(n => {
            const I = CAT_ICON[n.cat] || Bell
            const isNew = unreadIds.has(n.id)
            return (
              <li key={n.id} className={'nc-item' + (isNew ? ' unread' : '')} data-testid="nc-item" data-id={n.id}>
                <button type="button" className="nc-link" onClick={() => open(n)}>
                  <span className="nc-ic" aria-hidden="true"><I size={17} /></span>
                  <span style={{ minWidth: 0 }}>
                    <b>{n.title}</b>
                    {n.body && <span className="nc-body"><bdi>{n.body}</bdi></span>}
                    <span className="nc-meta">
                      {isNew && <><span className="nc-dot" aria-hidden="true" /><span className="sr-only">{L('Unread', 'غير مقروء')} · </span></>}
                      <span>{categoryLabel(n.cat, ar ? 'ar' : 'en')}</span>
                      <span aria-hidden="true">·</span>
                      <bdi className="mono">{stampLabel(n, TODAY, ar ? 'ar' : 'en')}</bdi>
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <p className="nc-foot">
        {L('In-app updates from this demo’s shared data. Nothing is sent by SMS, e-mail or push.', 'تحديثات داخل التطبيق من بيانات العرض المشتركة. لا يُرسل شيء عبر الرسائل القصيرة أو البريد أو الإشعارات الفورية.')}
      </p>
      {asSheet && <span className="sr-only">{L('Press Escape to close', 'اضغط Esc للإغلاق')}</span>}
    </>
  )
}

function Popover({ onClose, ar, anchor }) {
  const ref = useRef(null)
  useEffect(() => {
    const onDown = e => { if (ref.current && !ref.current.contains(e.target) && !anchor.current?.contains(e.target)) onClose() }
    const onKey = e => { if (e.key === 'Escape') { onClose(); anchor.current?.focus() } }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    // Move focus into the panel so keyboard users land on the list.
    const first = ref.current?.querySelector('button')
    first?.focus()
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // Phase 4: a non-modal popover closes when keyboard focus leaves it (Tab past the last item), so it never
  // stays open over content the user has moved on to. Focus going back to the bell keeps it open.
  const onBlur = e => {
    const to = e.relatedTarget
    if (to && !ref.current?.contains(to) && !anchor.current?.contains(to)) onClose()
  }
  return (
    <div ref={ref} className="nc-pop" role="dialog" aria-modal="false" aria-labelledby="nc-title" data-testid="notification-centre" onBlur={onBlur}>
      <Panel onClose={onClose} ar={ar} />
    </div>
  )
}

function SheetPanel({ onClose, ar }) {
  const ref = useDialogFocus(onClose)
  return (
    <div className="modal-overlay sheet-overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div ref={ref} className="sheet" role="dialog" aria-modal="true" aria-labelledby="nc-title" data-testid="notification-centre">
        <div className="grabber" aria-hidden="true" />
        <Panel asSheet onClose={onClose} ar={ar} />
      </div>
    </div>
  )
}

/** The bell button and its panel. `variant` = 'top' (web popover) or 'bar' (phone bottom sheet). */
export default function NotificationBell({ variant = 'top' }) {
  const { lang } = useDemo()
  const ar = lang === 'ar'
  const { unread } = useNotifications()
  const [open, setOpen] = useState(false)
  const btn = useRef(null)
  const n = unread.length
  const label = ar
    ? `الإشعارات${n ? ` (${n} غير مقروء)` : ''}`
    : `Notifications${n ? ` (${n} unread)` : ''}`
  return (
    <span className="tb-wrap">
      <button
        ref={btn}
        type="button"
        className={variant === 'top' ? 'tb-btn icon' : 'icon-btn ghost'}
        aria-label={label}
        title={ar ? 'الإشعارات' : 'Notifications'}
        aria-haspopup="dialog"
        aria-expanded={open}
        data-testid="notification-bell"
        onClick={() => setOpen(o => !o)}
      >
        <Bell size={19} strokeWidth={1.75} aria-hidden="true" />
        {n > 0 && <span className="tb-count" aria-hidden="true">{n > 9 ? '9+' : n}</span>}
      </button>
      {open && (variant === 'top'
        ? <Popover ar={ar} anchor={btn} onClose={() => setOpen(false)} />
        : <SheetPanel ar={ar} onClose={() => { setOpen(false); btn.current?.focus() }} />)}
    </span>
  )
}
