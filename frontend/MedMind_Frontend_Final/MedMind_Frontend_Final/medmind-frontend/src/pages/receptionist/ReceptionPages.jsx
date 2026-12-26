import { useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { TriangleAlert, Search, UserPlus, MapPin } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { byId, doctors, providers } from '../../data/mockProviders'
import { specialtyLabel } from '../../utils/labels'
import { TODAY } from '../../utils/slots'
import { Page, Btn, Notice, Table, Badge, Modal, ScopeNote, EmptyState, Segmented } from '../../components/common/ui'
import { fmtDate } from '../../utils/format'
import { tone } from '../../utils/status'
import { ESC_STATUS, ESC_BADGE, statusLabel, NOTE_MAX, topicLabel, escalationsForTenant, isActive, localStamp } from '../../services/escalationService'
import { deskDayOf, deskQueue, orgAppointments } from '../../services/appointmentLifecycle'
import { labTestsOf } from '../../services/bookingService'
import { statusText } from '../../components/patient/ApptCards'
import { useDesk, DeskActions, RequestDetails, StaffCancelDialog, StaffRescheduleDialog, WalkInDialog, outcomeText } from './DeskDialogs'
import { receptionPrepSummary } from '../../services/readiness'
import { ReadinessChip } from '../../components/preparation/PrepParts'

/* F-01 · Front desk home — web adaptation. Every number on this page is derived from the shared demo
   state for the signed-in receptionist's provider (Phase 2B.2): pending requests on any date, the desk
   day's bookings and arrivals, walk-ins and the assistant escalations. The day list itself needs the
   worklist contract (GAP-07); check-in / complete need GAP-08 — both run on local demo data here. */
export function Reception() {
  const { s, ar, L, orgId, patientName, whatFor, status, actor } = useDesk()
  // A laboratory's own front desk (Phase 2B Final): labs open daily, so the desk day is today, and lab
  // walk-ins (L-10) are blocked in V1 (GAP-07).
  const labDesk = !!actor?.labDesk
  const [q, setQ] = useState('')
  const [st, setSt] = useState('')
  const [branch, setBranch] = useState('')
  const [cancelling, setCancelling] = useState(null)
  const [moving, setMoving] = useState(null)
  const [detail, setDetail] = useState(null)
  const [walkin, setWalkin] = useState(false)
  const [msg, setMsg] = useState(null)
  const searchRef = useRef(null)

  const deskDay = labDesk ? TODAY : deskDayOf(TODAY)
  const queue = escalationsForTenant(s.escalations || [], orgId)
  const activeQueue = queue.filter(isActive)
  const orgAppts = orgAppointments(s.appointments, orgId)
  const pendingReqs = deskQueue(s.appointments, orgId, { view: 'pending', today: TODAY })
  const firstDay = orgAppts.map(a => a.date).filter(d => d >= TODAY).sort()[0] || TODAY
  const [day, setDay] = useState(orgAppts.some(a => a.date === deskDay) ? deskDay : firstDay)

  const branches = [...new Set(orgAppts.map(a => a.branch).filter(Boolean))].sort()
  const dayAppts = orgAppts.filter(a => a.date === day && (!branch || a.branch === branch))
  const rows = dayAppts
    .filter(a => (!st || a.status === st) && (!q || [patientName(a), a.patientId, a.id, a.encounter].filter(Boolean).some(x => String(x).toLowerCase().includes(q.toLowerCase()))))
    .sort((a, b) => a.time.localeCompare(b.time))

  // Desk-day figures (all from shared state).
  const desk = orgAppts.filter(a => a.date === deskDay)
  const n = sts => desk.filter(a => sts.includes(a.status)).length
  const expected = n(['Confirmed'])
  const waiting = n(['Checked In'])
  const done = n(['Completed'])
  const walkIns = desk.filter(a => a.walkIn && a.status !== 'Cancelled').length

  const fromApp = a => a.source === 'patient-app' && <span className="tag" style={{ marginInlineStart: 6 }}>{L('Patient app', 'من تطبيق المريض')}</span>
  const walkTag = a => a.walkIn && <span className="tag" style={{ marginInlineStart: 6 }}>{L('Walk-in', 'بدون موعد')}</span>
  const after = (r, a, to) => setMsg(outcomeText(r, to, a, ar, patientName(a)))
  const rowActions = a => <DeskActions a={a} onDetails={x => setDetail(x.id)} onCancel={setCancelling} onReschedule={setMoving} onDone={after} />
  const dayLong = new Date(day + 'T00:00:00').toLocaleDateString(ar ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'long', day: 'numeric', month: 'long' })
  const bookings = dayAppts.filter(a => a.status !== 'Cancelled').length
  const open = detail && s.appointments.find(a => a.id === detail)
  // A desk-day counter that filters the board below (pressed = filter on).
  const stat = (value, count, label, testId) => (
    <button type="button" className="kpi desk-stat" aria-pressed={day === deskDay && st === value} data-testid={testId}
      onClick={() => { setDay(deskDay); setSt(st === value && day === deskDay ? '' : value) }}>
      <span className="mu">{label}</span>
      <b className="tn">{count}</b>
    </button>
  )
  const walkInAction = labDesk ? (
    <span className="desk-note" data-testid="tile-lab-walkin" aria-disabled="true">
      <UserPlus size={18} aria-hidden="true" />
      <span><b>{L('Lab walk-ins', 'زوار المعمل بدون موعد')}</b> · {L('Not available in V1 (L-10, GAP-07). Lab bookings come from the patient app.', 'غير متاح في الإصدار الأول (L-10، GAP-07). تصل حجوزات المعمل من تطبيق المريض.')}</span>
    </span>
  ) : (
    <Btn onClick={() => setWalkin(true)}><UserPlus size={18} aria-hidden="true" /> {L('Register walk-in', 'تسجيل زائر بدون موعد')}</Btn>
  )

  return (
    <Page
      eyebrow={dayLong}
      title={ar ? 'الاستقبال' : 'Front desk'}
      actions={<>
        {walkInAction}
        {branches.length > 1 && (
        <label className="inline-select">
          <span>{L('Branch', 'الفرع')}</span>
          <span className="field-box">
            <MapPin size={18} className="lead" aria-hidden="true" />
            <select value={branch} onChange={e => setBranch(e.target.value)} aria-label={L('Branch', 'الفرع')}>
              <option value="">{L('All branches', 'كل الفروع')}</option>
              {branches.map(b => <option key={b} value={b}>{b}</option>)}
            </select>
          </span>
        </label>
        )}
      </>}
    >
      {msg && <Notice type={msg.type}>{msg.text} <button type="button" className="btn ghost s" onClick={() => setMsg(null)}>{L('Dismiss', 'إخفاء')}</button></Notice>}

      {/* Phase 4: one compact desk strip replaces the four action tiles and five KPI cards that repeated the
          same counts. Every counter is derived from shared state and acts as a filter or a link. */}
      <section className="desk-strip-wrap" aria-label={L('Desk day at a glance', 'يوم المكتب في لمحة')}>
        <div className="desk-strip" data-testid="desk-kpis">
          <Link className={'kpi desk-stat' + (pendingReqs.length ? ' is-due' : '')} to="/reception/requests" data-testid="tile-pending" aria-label={`${pendingReqs.length} ${L('pending requests on all dates · open the request queue', 'طلبات معلقة في كل التواريخ · فتح قائمة الطلبات')}`}>
            <span className="mu">{L('Pending requests (all dates)', 'طلبات معلقة (كل التواريخ)')}</span>
            <b className="tn">{pendingReqs.length}</b>
          </Link>
          {stat('Confirmed', expected, L('Confirmed · not arrived', 'مؤكد · لم يحضر بعد'), 'tile-expected-desk')}
          {stat('Checked In', waiting, L('Checked in · waiting', 'تم الحضور · ينتظر'), 'tile-waiting')}
          {stat('Completed', done, L('Completed', 'مكتمل'))}
          <div className="kpi desk-stat is-static">
            <span className="mu">{L('Walk-ins', 'بدون موعد')}</span>
            <b className="tn">{walkIns}</b>
          </div>
        </div>
        <Link className={'desk-esc-link' + (activeQueue.length ? ' is-due' : '')} to="/reception/escalations" data-testid="tile-escalations">
          <TriangleAlert size={18} aria-hidden="true" />
          <span><bdi className="tn">{activeQueue.length}</bdi> {activeQueue.length === 1 ? L('escalation needs assistance', 'تصعيد بانتظار المساعدة') : L('escalations need assistance', 'تصعيدات بانتظار المساعدة')}</span>
        </Link>
        <p className="helper desk-day-note">{L('Desk day', 'يوم المكتب')}: <bdi>{fmtDate(deskDay)}</bdi>{deskDay !== TODAY ? ` · ${L('the clinic is closed today; figures are for the next clinic day', 'العيادة مغلقة اليوم؛ الأرقام ليوم العيادة التالي')}` : ''}{labDesk ? ` · ${L('Laboratory desk: confirm, reschedule, cancel and check in lab bookings. Specimens and results are handled by lab staff.', 'مكتب المعمل: تأكيد حجوزات التحاليل وتغيير مواعيدها وإلغاؤها وتسجيل الحضور. العينات والنتائج يتولاها فريق المعمل.')}` : ''}</p>
      </section>

      <div className="desk-grid">
        <section className="card" style={{ display: 'grid', gap: 14, padding: 0 }} aria-label={L('Appointment board', 'لوحة المواعيد')}>
          {pendingReqs.length > 0 && (
            <div style={{ padding: '18px 18px 0' }}>
              <Notice title={L('Booking requests waiting for confirmation', 'طلبات حجز بانتظار التأكيد')}>
                <span data-testid="desk-pending">
                  {ar ? `${pendingReqs.length} طلب من تطبيق المريض (بيانات تجريبية).` : `${pendingReqs.length} ${pendingReqs.length === 1 ? 'request' : 'requests'} from the patient app (demo data).`}{' '}
                </span>
                <button type="button" className="btn o s" onClick={() => { setDay(pendingReqs[0].date); setSt('Pending'); setBranch('') }}>
                  {ar ? 'عرض أقرب طلب' : 'Show the next request'} · <bdi className="tn">{fmtDate(pendingReqs[0].date)}</bdi>
                </button>{' '}
                <Link to="/reception/requests" style={{ whiteSpace: 'nowrap' }}>{L('Open the request queue', 'فتح قائمة الطلبات')}</Link>
              </Notice>
            </div>
          )}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12, flexWrap: 'wrap', padding: '18px 18px 0' }}>
            <div>
              <h3>{ar ? 'حجوزات اليوم' : day === TODAY ? 'Today’s bookings' : 'Bookings'} · <bdi className="tn">{bookings}</bdi></h3>
              <p className="mu"><bdi>{fmtDate(day)}</bdi>{day === TODAY ? ` · ${L('today', 'اليوم')}` : day === deskDay ? ` · ${L('desk day', 'يوم المكتب')}` : ''}</p>
            </div>
            <div className="board-filters">
              <label>
                <span className="sr-only">{L('Day', 'اليوم')}</span>
                <input type="date" value={day} onChange={e => e.target.value && setDay(e.target.value)} aria-label={L('Day', 'اليوم')} style={{ minHeight: 44 }} />
              </label>
              <span className="field-box bf-search">
                <Search size={18} className="lead" aria-hidden="true" />
                <input ref={searchRef} aria-label={L('Search patient', 'البحث عن مريض')} value={q} onChange={e => setQ(e.target.value)} placeholder={L('Patient name', 'اسم المريض')} style={{ minHeight: 44 }} />
              </span>
              <select aria-label={L('Status', 'الحالة')} style={{ minHeight: 44 }} value={st} onChange={e => setSt(e.target.value)}>
                <option value="">{L('All statuses', 'كل الحالات')}</option>
                <option value="Pending">{L('Pending', 'معلق')}</option>
                <option value="Confirmed">{L('Confirmed', 'مؤكد')}</option>
                <option value="Checked In">{L('Checked In', 'تم الحضور')}</option>
                <option value="Completed">{L('Completed', 'مكتمل')}</option>
                <option value="Cancelled">{L('Cancelled', 'ملغى')}</option>
              </select>
            </div>
          </div>

          {rows.length === 0 ? (
            <EmptyState
              compact
              title={dayAppts.length ? L('No bookings match these filters.', 'لا توجد حجوزات تطابق هذه الفلاتر.') : L('No bookings on this day.', 'لا توجد حجوزات في هذا اليوم.')}
              action={day !== firstDay && orgAppts.some(a => a.date === firstDay) ? <Btn o size="s" onClick={() => setDay(firstDay)}>{L('Go to next day with bookings', 'الانتقال إلى أقرب يوم به حجوزات')}</Btn> : null}
            />
          ) : (
            <>
            {/* Phones: F-01 time rows with the desk actions underneath */}
            <div className="only-narrow desk-list">
              {rows.map(a => (
                <div key={a.id} className="desk-row">
                  <div className="tl-row">
                    <bdi className="tl-time tn">{a.time}</bdi>
                    <span className="tl-body"><b>{patientName(a)}</b><span>{whatFor(a)}</span></span>
                    <Badge tone={tone(a.status)}>{status(a)}</Badge>
                  </div>
                  {rowActions(a)}
                </div>
              ))}
            </div>
            <div className="tw only-wide" style={{ borderRadius: '0 0 16px 16px' }}>
              <table className="cards">
                <thead>
                  <tr>
                    <th scope="col">{L('Time', 'الوقت')}</th>
                    <th scope="col">{L('Patient', 'المريض')}</th>
                    <th scope="col">{L('Status', 'الحالة')}</th>
                    <th scope="col"><span className="sr-only">{L('Actions', 'الإجراءات')}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(a => (
                    <tr key={a.id} className="table-row-hover">
                      <td data-label={L('Time', 'الوقت')}><bdi className="mono tn">{a.time}</bdi></td>
                      <td data-label={L('Patient', 'المريض')} style={{ minWidth: 200 }}>
                        <span style={{ display: 'grid' }}>
                          <b>{patientName(a)}{fromApp(a)}{walkTag(a)}</b>
                          <span className="mu"><bdi className="mono">{a.encounter || a.id}</bdi> · {whatFor(a)}</span>
                        </span>
                      </td>
                      <td data-label={L('Status', 'الحالة')}><Badge tone={tone(a.status)}>{status(a)}</Badge></td>
                      <td data-label="" style={{ width: "42%" }}>
                        {rowActions(a)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            </>
          )}
        </section>

        <section className="card raised" style={{ display: 'grid', gap: 12, alignContent: 'start' }} aria-label={L('Escalations', 'التصعيدات')}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <div>
              <h3>{L('Escalations', 'التصعيدات')}</h3>
              <p className="mu">{L('Front-desk requests from the demo assistant', 'طلبات المساعد التجريبي لمكتب الاستقبال')}</p>
            </div>
            <Badge className={activeQueue.length ? 'warn' : 'success'}>{activeQueue.length ? `${activeQueue.length} ${L('active', 'نشط')}` : L('All resolved', 'تم حل الكل')}</Badge>
          </div>
          {activeQueue.length === 0 && <p className="mu">{L('No active requests for this facility.', 'لا توجد طلبات نشطة لهذه المنشأة.')}</p>}
          {activeQueue.slice(0, 3).map(esc => (
            <div key={esc.id} data-testid="dash-esc" style={{ border: '1px solid var(--border-subtle)', borderRadius: 14, padding: 14, background: 'var(--surface)', display: 'grid', gap: 6 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                <b>{topicLabel(esc.topic, s.lang)}</b>
                <Badge className={ESC_BADGE[esc.status]}>{statusLabel(esc.status, s.lang)}</Badge>
              </div>
              <span className="mu" style={{ fontWeight: 500, color: 'var(--text-primary)' }}>{esc.patientName} · <bdi className="mono">{esc.ref}</bdi></span>
              {esc.note && <p className="mu">{esc.note}</p>}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
                <span className="helper">{L('Received', 'وصل')} <bdi className="mono">{localStamp(esc.createdAt).time}</bdi>{esc.assignee ? ` · ${esc.assignee.name}` : ''}</span>
                <span style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap' }}>
                  {esc.topic === 'booking' && <Btn o size="s" to={`/reception/requests?view=all&q=${encodeURIComponent(esc.patientId)}`}>{L('Patient’s bookings', 'حجوزات المريض')}</Btn>}
                  {esc.status === ESC_STATUS.OPEN
                    ? <Btn o size="s" onClick={() => s.assignEscalation(esc.id)}>{L('Assign to me', 'إسناد إليّ')}</Btn>
                    : <Btn o size="s" to="/reception/escalations">{L('Resolve in queue', 'الحل من القائمة')}</Btn>}
                </span>
              </div>
            </div>
          ))}
          {activeQueue.length > 3 && <Btn o size="s" to="/reception/escalations">{L(`View all ${activeQueue.length} active requests`, `عرض كل الطلبات النشطة (${activeQueue.length})`)}</Btn>}
        </section>
      </div>

      <ScopeNote gap="GAP-07 · GAP-08" title={L('Day worklist and status changes', 'قائمة اليوم وتغييرات الحالة')}>
        {L(
          'The backend has no front-desk day list or check-in / complete / no-show contract yet. This board runs on local sample data; every change is checked against the demo role, provider and status rules in this browser only.',
          'لا يوجد في الخادم بعد قائمة يومية لمكتب الاستقبال ولا واجهة لتسجيل الحضور أو الإنهاء أو عدم الحضور. تعمل هذه اللوحة على بيانات نموذجية محلية، ويُتحقق من كل تغيير وفق قواعد الدور ومقدم الخدمة والحالة في هذا المتصفح فقط.'
        )}
      </ScopeNote>

      {open && <RequestDetails a={open} onClose={() => setDetail(null)} onCancel={a => { setDetail(null); setCancelling(a) }} onReschedule={a => { setDetail(null); setMoving(a) }} onDone={(r, a, to) => { after(r, a, to) }} />}
      {cancelling && <StaffCancelDialog a={cancelling} onClose={() => setCancelling(null)} onDone={(r, a) => { setCancelling(null); setMsg({ type: 'success', text: L(`${patientName(a)} · ${a.id} cancelled. The patient sees it under Cancelled.`, `تم إلغاء ${patientName(a)} · ${a.id}. يراه المريض ضمن «الملغاة».`) }) }} />}
      {moving && <StaffRescheduleDialog a={moving} onClose={() => setMoving(null)} onDone={(r, a, d, t) => { setMoving(null); setMsg({ type: 'success', text: L(`${patientName(a)} · ${a.id} moved to ${fmtDate(d)} ${t}.`, `تم نقل ${patientName(a)} · ${a.id} إلى ${fmtDate(d)} ${t}.`) }) }} />}
      {walkin && <WalkInDialog onClose={() => setWalkin(false)} onDone={r => { setWalkin(false); setDay(r.record.date); setSt(''); setMsg({ type: 'success', text: L(`Walk-in booked: ${r.record.patientName || r.record.patientId} · ${r.record.time} · reference ${r.record.id}. Read the reference to the patient.`, `تم حجز الزائر: ${r.record.patientName || r.record.patientId} · ${r.record.time} · المرجع ${r.record.id}. اقرأ المرجع للمريض.`) }) }} />}
    </Page>
  )
}

/* Appointment requests and bookings — dedicated front-desk queue (Phase 2B.2). Pending requests on any
   date are found without browsing day by day; filters for status, date, doctor / service and a search by
   patient name, patient ID, phone or reference. Scoped to the receptionist's provider. */
const VIEWS = ['pending', 'confirmed', 'checked-in', 'completed', 'cancelled', 'all']

export function Requests() {
  const { s, ar, L, orgId, patientName, patientPhone, whatFor, status } = useDesk()
  const [params, setParams] = useSearchParams()
  const view = VIEWS.includes(params.get('view')) ? params.get('view') : 'pending'
  const q = params.get('q') || ''
  const date = params.get('date') || ''
  const target = params.get('target') || ''
  const includePast = params.get('past') === '1'
  const openId = params.get('open')
  const [cancelling, setCancelling] = useState(null)
  const [moving, setMoving] = useState(null)
  const [msg, setMsg] = useState(null)

  const setP = patch => {
    const p = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k)))
    setParams(p, { replace: true })
  }
  const opts = { today: TODAY, q, date, target, includePast, patientName }
  const rows = deskQueue(s.appointments, orgId, { ...opts, view })
  const count = v => deskQueue(s.appointments, orgId, { today: TODAY, includePast, view: v, patientName }).length
  const facility = byId(providers, orgId)
  const orgDoctors = doctors.filter(d => d.providerId === orgId)
  const tests = labTestsOf(facility)
  const open = openId && s.appointments.find(a => a.id === openId && a.providerId === orgId)
  const after = (r, a, to) => setMsg(outcomeText(r, to, a, ar, patientName(a)))
  const LBL = {
    pending: L('Pending', 'قيد الانتظار'), confirmed: L('Confirmed', 'مؤكد'), 'checked-in': L('Checked in', 'تم الحضور'),
    completed: L('Completed', 'مكتمل'), cancelled: L('Cancelled', 'ملغى'), all: L('All', 'الكل')
  }
  const EMPTY = {
    pending: L('No pending requests — nothing waits for confirmation.', 'لا توجد طلبات معلقة — لا شيء بانتظار التأكيد.'),
    confirmed: L('No confirmed upcoming bookings match.', 'لا توجد حجوزات مؤكدة قادمة مطابقة.'),
    'checked-in': L('Nobody is checked in.', 'لا يوجد مرضى في الانتظار.'),
    completed: L('No completed visits match.', 'لا توجد زيارات مكتملة مطابقة.'),
    cancelled: L('No cancelled bookings match.', 'لا توجد حجوزات ملغاة مطابقة.'),
    all: L('No bookings match.', 'لا توجد حجوزات مطابقة.')
  }
  const filtered = q || date || target

  return (
    <Page title={L('Appointments & requests', 'المواعيد والطلبات')} sub={L(`Booking requests and appointments for ${facility?.name || 'this provider'}. Administrative details only.`, `طلبات الحجز والمواعيد لدى ${facility?.nameAr || facility?.name || 'هذا المقدم'}. بيانات إدارية فقط.`)}>
      {msg && <Notice type={msg.type}>{msg.text} <button type="button" className="btn ghost s" onClick={() => setMsg(null)}>{L('Dismiss', 'إخفاء')}</button></Notice>}

      <div className="only-wide">
        <Segmented
          label={L('Queue view', 'عرض القائمة')}
          value={view}
          onChange={v => setP({ view: v, open: '' })}
          options={VIEWS.map(v => ({ id: v, label: v === 'all' ? LBL[v] : `${LBL[v]} ${count(v)}` }))}
          style={{ maxWidth: 820 }}
        />
      </div>
      {/* Phones: six views do not fit a segmented control, so the same choice is a select */}
      <label className="only-narrow">
        {L('Queue view', 'عرض القائمة')}
        <select value={view} onChange={e => setP({ view: e.target.value, open: '' })}>
          {VIEWS.map(v => <option key={v} value={v}>{v === 'all' ? LBL[v] : `${LBL[v]} (${count(v)})`}</option>)}
        </select>
      </label>

      <div className="card filters" data-testid="req-filters">
        <label>
          {L('Patient name, patient ID, phone or reference', 'اسم المريض أو رقمه أو الهاتف أو المرجع')}
          <input value={q} onChange={e => setP({ q: e.target.value })} placeholder="APT-…, P-…, #ENC-…" />
        </label>
        <label>
          {L('Date', 'التاريخ')}
          <input type="date" value={date} onChange={e => setP({ date: e.target.value })} />
        </label>
        <label>
          {L('Doctor or service', 'الطبيب أو الخدمة')}
          <select value={target} onChange={e => setP({ target: e.target.value })}>
            <option value="">{L('All doctors and services', 'كل الأطباء والخدمات')}</option>
            {orgDoctors.map(d => <option key={d.id} value={d.id}>{d.name} · {specialtyLabel(d.specialty, ar)}</option>)}
            {tests.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, alignSelf: 'end' }}>
          <input type="checkbox" style={{ width: 'auto' }} checked={includePast} onChange={e => setP({ past: e.target.checked ? '1' : '' })} />
          {L('Include past dates', 'تضمين التواريخ السابقة')}
        </label>
        {filtered && <div style={{ display: 'flex', alignItems: 'flex-end' }}><Btn o size="s" onClick={() => setP({ q: '', date: '', target: '' })}>{L('Clear filters', 'مسح الفلاتر')}</Btn></div>}
      </div>

      <p className="mu" role="status" aria-live="polite" data-testid="req-count">{ar ? `${rows.length} نتيجة` : `${rows.length} ${rows.length === 1 ? 'result' : 'results'}`}</p>

      <Table
        rows={rows}
        caption={L('Appointment requests and bookings', 'طلبات الحجز والمواعيد')}
        empty={filtered ? L('Nothing matches these filters.', 'لا شيء يطابق هذه الفلاتر.') : EMPTY[view]}
        emptyAction={filtered ? <Btn o size="s" onClick={() => setP({ q: '', date: '', target: '' })}>{L('Clear filters', 'مسح الفلاتر')}</Btn> : view === 'pending' ? <Btn o size="s" onClick={() => setP({ view: 'confirmed' })}>{L('View confirmed bookings', 'عرض الحجوزات المؤكدة')}</Btn> : null}
        listRow={a => ({
          title: `${patientName(a)} · ${a.id}`,
          sub: `${fmtDate(a.date)} ${a.time} · ${whatFor(a)}`,
          trailing: <Badge tone={tone(a.status)}>{status(a)}</Badge>,
          onClick: () => setP({ open: a.id })
        })}
        cols={[
          { h: L('Reference', 'المرجع'), render: a => <span style={{ display: 'grid' }}><bdi className="mono" style={{ whiteSpace: 'nowrap' }}>{a.id}</bdi>{a.encounter && <span className="helper"><bdi className="mono">{a.encounter}</bdi></span>}</span> },
          { h: L('When', 'الموعد'), render: a => <bdi className="mono tn" style={{ whiteSpace: 'nowrap' }}>{fmtDate(a.date)} · {a.time}</bdi> },
          { h: L('Patient', 'المريض'), render: a => <span style={{ display: 'grid' }}><b>{patientName(a)}</b><span className="helper"><bdi className="mono">{a.patientId}</bdi>{patientPhone(a) ? <> · <bdi>{patientPhone(a)}</bdi></> : null}</span></span> },
          { h: L('Doctor or service', 'الطبيب أو الخدمة'), render: a => <span style={{ display: 'grid' }}>{whatFor(a)}<span className="helper">{a.branch} · {a.visit === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}</span></span> },
          { h: L('Status', 'الحالة'), render: a => {
            // Final phase: preparation readiness (administrative summary) for confirmed visits with steps.
            const prep = (s.preparation || {})[a.id] && ['Confirmed', 'Checked In'].includes(a.status) ? receptionPrepSummary(s, a, s.actor, { today: TODAY }) : null
            return <span style={{ display: 'grid', gap: 4, justifyItems: 'start' }}><Badge tone={tone(a.status)}>{status(a)}</Badge>{a.source === 'patient-app' && <span className="tag">{L('Patient app', 'من تطبيق المريض')}</span>}{a.walkIn && <span className="tag">{L('Walk-in', 'بدون موعد')}</span>}{prep && prep.state !== 'none' && <ReadinessChip r={prep} ar={ar} testid="desk-readiness" />}</span>
          } },
          { h: '', render: a => <DeskActions a={a} onDetails={x => setP({ open: x.id })} onCancel={setCancelling} onReschedule={setMoving} onDone={after} /> }
        ]}
      />

      <ScopeNote gap="GAP-01 · GAP-07" title={L('Local demo queue', 'قائمة تجريبية محلية')}>
        {L('Requests come from the patient app in this browser’s demo data. Confirming, moving or cancelling updates the patient’s and doctor’s views here only — no message or notification is sent, and nothing reaches a real provider system.',
          'تأتي الطلبات من تطبيق المريض ضمن بيانات هذا المتصفح التجريبية. التأكيد أو النقل أو الإلغاء يحدّث ما يراه المريض والطبيب هنا فقط — لا تُرسل رسائل أو إشعارات، ولا يصل شيء إلى نظام مقدم خدمة حقيقي.')}
      </ScopeNote>

      {open && <RequestDetails a={open} onClose={() => setP({ open: '' })} onCancel={a => { setP({ open: '' }); setCancelling(a) }} onReschedule={a => { setP({ open: '' }); setMoving(a) }} onDone={after} />}
      {cancelling && <StaffCancelDialog a={cancelling} onClose={() => setCancelling(null)} onDone={(r, a) => { setCancelling(null); setMsg({ type: 'success', text: L(`${patientName(a)} · ${a.id} cancelled. The patient sees it under Cancelled.`, `تم إلغاء ${patientName(a)} · ${a.id}. يراه المريض ضمن «الملغاة».`) }) }} />}
      {moving && <StaffRescheduleDialog a={moving} onClose={() => setMoving(null)} onDone={(r, a, d, t) => { setMoving(null); setMsg({ type: 'success', text: L(`${patientName(a)} · ${a.id} moved to ${fmtDate(d)} ${t}.`, `تم نقل ${patientName(a)} · ${a.id} إلى ${fmtDate(d)} ${t}.`) }) }} />}
    </Page>
  )
}

export function Escalations() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { orgId } = useCurrentUser()
  const facility = byId(providers, orgId)
  const [view, setView] = useState('active')
  const [detail, setDetail] = useState(null)      // record id
  const [resolving, setResolving] = useState(null) // record id
  const [note, setNote] = useState('')
  const [noteErr, setNoteErr] = useState('')
  const [toast, setToast] = useState('')

  // Only this facility's queue: requests sent to another provider are not visible here.
  const queue = escalationsForTenant(s.escalations || [], orgId)
  const rows = view === 'active' ? queue.filter(isActive) : view === 'resolved' ? queue.filter(e => !isActive(e)) : queue
  const find = id => queue.find(e => e.id === id)
  const open = detail && find(detail)
  const res = resolving && find(resolving)
  const time = iso => { const t = localStamp(iso); return t.date ? `${fmtDate(t.date)} · ${t.time}` : L('Not recorded', 'غير مسجل') }
  // The patient's bookings at THIS provider (administrative fields only), so a booking-related request
  // can lead to the real appointment operation. Resolving the request never changes an appointment.
  const bookingsOf = e => deskQueue(s.appointments, orgId, { view: 'all', today: TODAY, q: e.patientId }).filter(a => a.patientId === e.patientId && ['Pending', 'Confirmed', 'Checked In'].includes(a.status))

  const assign = e => {
    const r = s.assignEscalation(e.id)
    if (r?.ok) setToast(L(`${e.ref} assigned to you.`, `أُسند ${e.ref} إليك.`))
  }
  const startResolve = e => { setResolving(e.id); setNote(''); setNoteErr('') }
  const submitResolve = ev => {
    ev.preventDefault()
    if (!note.trim()) { setNoteErr(L('Add a short note for the patient before resolving.', 'أضف ملاحظة قصيرة للمريض قبل الحل.')); return }
    const r = s.resolveEscalation(resolving, note)
    if (r?.ok) { setToast(L(`${r.record.ref} resolved. The patient sees the status and your note in their assistant page.`, `تم حل ${r.record.ref}. يرى المريض الحالة وملاحظتك في صفحة المساعد.`)); setResolving(null) }
  }

  const actions = e => (
    <span style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap' }}>
      <Btn o size="s" onClick={() => setDetail(e.id)}>{L('View', 'عرض')}</Btn>
      {e.status === ESC_STATUS.OPEN && <Btn size="s" onClick={() => assign(e)}>{L('Assign to me', 'إسناد إليّ')}</Btn>}
      {e.status === ESC_STATUS.ASSIGNED && <Btn size="s" onClick={() => startResolve(e)}>{L('Resolve', 'حل')}</Btn>}
    </span>
  )

  return (
    <Page title={L('Escalations', 'التصعيدات')} sub={ar ? `طلبات أرسلها المرضى من المساعد التجريبي إلى مكتب الاستقبال${facility ? ' في ' + facility.name : ''}.` : `Front-desk requests patients sent from the demo assistant${facility ? ' to ' + facility.name : ''}.`}>
      <ScopeNote gap={L('V1 exclusion', 'خارج الإصدار الأول')} title={L('Prototype outside V1 scope', 'نموذج أولي خارج نطاق الإصدار الأول')}>
        {L('AI chat is not part of MedMind V1. This queue is shared demo data in this browser: requests a patient sends from the assistant appear here, and status changes show on the patient’s side. No message, call or notification is sent.', 'المحادثة الآلية ليست جزءًا من الإصدار الأول من MedMind. هذه القائمة بيانات عرض مشتركة في هذا المتصفح: تظهر هنا الطلبات التي يرسلها المريض من المساعد، وتظهر تغييرات الحالة لدى المريض. لا تُرسل أي رسالة أو مكالمة أو إشعار.')}
      </ScopeNote>

      {toast && <Notice type="success">{toast}</Notice>}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', margin: '12px 0' }}>
        <Segmented
          label={L('Queue view', 'عرض القائمة')}
          value={view}
          onChange={setView}
          options={[
            { id: 'active', label: `${L('Active', 'نشطة')} (${queue.filter(isActive).length})` },
            { id: 'resolved', label: L('Resolved', 'تم حلها') },
            { id: 'all', label: L('All', 'الكل') }
          ]}
        />
        <span className="helper">{L('Lifecycle: Open → Assigned → Resolved', 'المراحل: مفتوح ← مُسند ← تم الحل')}</span>
      </div>

      <Table
        rows={rows}
        empty={view === 'active' ? L('No active requests for this facility', 'لا توجد طلبات نشطة لهذه المنشأة') : L('No requests to show', 'لا توجد طلبات لعرضها')}
        caption={L('Front-desk requests', 'طلبات مكتب الاستقبال')}
        cols={[
          { h: L('Ref', 'المرجع'), render: e => <bdi className="mono" style={{ whiteSpace: 'nowrap' }}>{e.ref}</bdi> },
          { h: L('Patient', 'المريض'), render: e => <span><b>{e.patientName}</b><span className="helper" style={{ display: 'block' }}><bdi className="mono">{e.patientId}</bdi></span></span> },
          { h: L('Topic', 'الموضوع'), render: e => topicLabel(e.topic, s.lang) },
          { h: L('Note', 'الملاحظة'), render: e => e.note || <span className="mu">{L('No note', 'لا توجد ملاحظة')}</span> },
          { h: L('Received', 'وصل'), render: e => <span className="mono" style={{ whiteSpace: 'nowrap' }}><bdi>{time(e.createdAt)}</bdi></span> },
          { h: L('Status', 'الحالة'), render: e => <Badge className={ESC_BADGE[e.status]}>{statusLabel(e.status, s.lang)}</Badge> },
          { h: L('Assignee', 'المسؤول'), render: e => e.assignee?.name || <span className="mu">{L('Unassigned', 'غير مُسند')}</span> },
          { h: L('Action', 'الإجراء'), render: actions }
        ]}
        listRow={e => ({
          title: `${e.ref} · ${e.patientName}`,
          sub: `${topicLabel(e.topic, s.lang)} · ${time(e.createdAt)}${e.assignee ? ' · ' + e.assignee.name : ''}`,
          trailing: <Badge className={ESC_BADGE[e.status]}>{statusLabel(e.status, s.lang)}</Badge>,
          onClick: () => setDetail(e.id)
        })}
      />

      {open && (
        <Modal title={`${L('Request', 'الطلب')} ${open.ref}`} onClose={() => setDetail(null)}>
          <div style={{ display: 'grid', gap: 12 }}>
            <dl className="kv" style={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '6px 14px', margin: 0 }}>
              <dt className="mu">{L('Patient', 'المريض')}</dt><dd style={{ margin: 0 }}>{open.patientName} · <bdi className="mono">{open.patientId}</bdi></dd>
              <dt className="mu">{L('Facility', 'المنشأة')}</dt><dd style={{ margin: 0 }}>{open.providerName}</dd>
              <dt className="mu">{L('Topic', 'الموضوع')}</dt><dd style={{ margin: 0 }}>{topicLabel(open.topic, s.lang)}</dd>
              <dt className="mu">{L('Patient note', 'ملاحظة المريض')}</dt><dd style={{ margin: 0 }}>{open.note || L('No note', 'لا توجد ملاحظة')}</dd>
              <dt className="mu">{L('Channel', 'القناة')}</dt><dd style={{ margin: 0 }}>{L('Demo assistant', 'المساعد التجريبي')}</dd>
              <dt className="mu">{L('Status', 'الحالة')}</dt><dd style={{ margin: 0 }}><Badge className={ESC_BADGE[open.status]}>{statusLabel(open.status, s.lang)}</Badge></dd>
              {open.resolution && <><dt className="mu">{L('Resolution', 'الحل')}</dt><dd style={{ margin: 0 }}>{open.resolution.note}</dd></>}
            </dl>
            <p className="helper">{L('The conversation and the patient’s medical record are not shared with the front desk.', 'لا تُشارك المحادثة ولا السجل الطبي للمريض مع مكتب الاستقبال.')}</p>
            {/* Booking-related requests lead to the real appointment workflow (Phase 2B.2) */}
            <div data-testid="esc-bookings" style={{ display: 'grid', gap: 6 }}>
              <b style={{ fontSize: 13 }}>{L('This patient’s upcoming bookings here', 'حجوزات المريض القادمة هنا')}</b>
              {bookingsOf(open).length ? bookingsOf(open).map(a => (
                <div key={a.id} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                  <span><bdi className="mono">{a.id}</bdi> · <bdi>{fmtDate(a.date)} {a.time}</bdi> · <Badge tone={tone(a.status)}>{ar ? statusText(a.status, true) : a.status}</Badge></span>
                  <Btn o size="s" to={`/reception/requests?view=all&q=${encodeURIComponent(a.id)}&open=${a.id}`}>{L('Open booking', 'فتح الحجز')}</Btn>
                </div>
              )) : <span className="mu">{L('No upcoming bookings at this provider.', 'لا توجد حجوزات قادمة لدى هذا المقدم.')}</span>}
              <span className="helper">{L('To move or cancel a visit, open the booking and use Reschedule or Cancel there. Resolving this request does not change any appointment.', 'لنقل زيارة أو إلغائها افتح الحجز واستخدم «تغيير الموعد» أو «إلغاء». حل هذا الطلب لا يغيّر أي موعد.')}</span>
            </div>
            <div>
              <b style={{ fontSize: 13 }}>{L('History', 'السجل')}</b>
              <ol style={{ margin: '6px 0 0', paddingInlineStart: 18, display: 'grid', gap: 4, fontSize: 13 }}>
                {(open.history || []).map((h, i) => (
                  <li key={i}><b>{statusLabel(h.status, s.lang)}</b> · <bdi className="mono">{time(h.at)}</bdi> · {h.by?.name} ({h.by?.role})</li>
                ))}
              </ol>
            </div>
            <div className="dialog-actions">
              {open.status === ESC_STATUS.OPEN && <Btn onClick={() => assign(open)}>{L('Assign to me', 'إسناد إليّ')}</Btn>}
              {open.status === ESC_STATUS.ASSIGNED && <Btn onClick={() => { setDetail(null); startResolve(open) }}>{L('Resolve', 'حل')}</Btn>}
              <Btn o onClick={() => setDetail(null)}>{L('Close', 'إغلاق')}</Btn>
            </div>
          </div>
        </Modal>
      )}

      {res && (
        <Modal title={`${L('Resolve', 'حل')} ${res.ref}`} onClose={() => setResolving(null)}>
          <form onSubmit={submitResolve} style={{ display: 'grid', gap: 14 }} noValidate>
            <p className="mu">{res.patientName} · {topicLabel(res.topic, s.lang)}</p>
            <label>
              {L('Note for the patient', 'ملاحظة للمريض')}
              <textarea
                rows={3}
                maxLength={NOTE_MAX}
                value={note}
                aria-invalid={!!noteErr}
                aria-describedby="resolve-help"
                onChange={e => { setNote(e.target.value); if (noteErr) setNoteErr('') }}
              />
              {noteErr && <span className="field-err" role="alert">{noteErr}</span>}
              <span className="helper" id="resolve-help">{note.length}/{NOTE_MAX} · {L('Shown to the patient with the Resolved status. Don’t include clinical details.', 'تظهر للمريض مع حالة «تم الحل». لا تكتب تفاصيل سريرية.')} {L('Resolving does not change any appointment.', 'الحل لا يغيّر أي موعد.')}</span>
            </label>
            <div className="dialog-actions">
              <Btn type="submit">{L('Resolve request', 'حل الطلب')}</Btn>
              <Btn type="button" o onClick={() => setResolving(null)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
    </Page>
  )
}
