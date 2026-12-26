import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  CalendarDays, CalendarPlus, Video, FileText, MessageCircle, Stethoscope,
  FlaskConical, ChevronRight, Search, Clock, Headset, Hourglass, Info
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { providers, byId } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import useCurrentUser from '../../hooks/useCurrentUser'
import { Page, Btn, Notice, ScopeNote, Segmented, Modal, EmptyState, Badge } from '../../components/common/ui'
import ApptCards, { DateTile, apptTitle, statusText, isLabAppt } from '../../components/patient/ApptCards'
import TimePicker from '../../components/patient/TimePicker'
import { fmtDate, fmt12 } from '../../utils/format'
import { tone } from '../../utils/status'
import { TODAY } from '../../utils/slots'
import { nowTime } from '../../utils/dates'
import { mergeOrgs } from '../../utils/orgs'
import {
  upcomingFor, patientGroups, canPatientCancel, canPatientReschedule, slotsFor, targetOf, CANCEL_REASONS
} from '../../services/bookingService'
import { STAFF_CANCEL_REASONS } from '../../services/appointmentLifecycle'
import { escalationsForPatient, isActive as escActive, topicLabel, statusLabel as escStatusLabel, ESC_BADGE } from '../../services/escalationService'
import AIChatInterface from '../../components/chat/AIChatInterface'
import { patientReports, originOf, ORIGIN } from '../../services/recordAccess'
import { dayPartOf, dayPartMood } from '../../utils/dayPart'
import DaySky from '../../components/common/DaySky'
import Ember from '../../components/common/Ember'
import { doctors } from '../../data/mockProviders'
import { ReadinessChip, PolicyPreview } from '../../components/preparation/PrepParts'
import { readinessOf, prepTodo, READINESS } from '../../services/readiness'
import { planFor } from '../../services/preparationPolicy'
import { paymentAfterChange } from '../../services/paymentSimulation'

// Final phase: "Prepare for your visit" is linked wherever a confirmed visit with preparation steps is shown.
const prepareLink = a => `/patient/prepare/${a.id}`
const PREP_OPEN = [READINESS.REQUIRED, READINESS.PARTIAL, READINESS.ATTENTION]
const hasPrepPage = r => !!r && !!r.prep && r.state !== READINESS.NONE && r.state !== READINESS.CLOSED

/* P-07 Home — web adaptation (patient is a mobile app in V1; no web frame exists).
   Greeting + first name, one forest focus panel (the next appointment or request from the shared demo
   state, else newest released result), requests waiting for the front desk, quick actions, latest
   records, upcoming visits. Every appointment shown here comes from the same helpers as the
   appointments page and the assistant (services/bookingService), so cancelling, rescheduling or
   booking is reflected everywhere (Phase 2B.1). */
const greeting = (ar) => {
  const h = new Date().getHours()
  if (ar) return h < 12 ? 'صباح الخير' : 'مساء الخير'
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

const provName = (s, id) => mergeOrgs(providers, s).find(p => p.id === id)?.name || byId(providers, id)?.name || ''
const detailsLink = a => `/patient/appointments?tab=${a.status === 'Pending' ? 'requests' : 'upcoming'}&open=${a.id}`

export function PDash() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { patientId } = useCurrentUser()
  const me = byId(patients, patientId) || { name: s.user?.name || 'Patient' }
  const first = (me.name || '').split(' ')[0]

  const up = upcomingFor(s.appointments, patientId, TODAY)
  const pending = up.filter(a => a.status === 'Pending')
  // Same rule as Reports and the medical record: released results and notes the doctor released.
  const rel = patientReports(s, patientId)
    .filter(r => originOf(r) !== ORIGIN.UPLOAD)
    .sort((a, b) => b.date.localeCompare(a.date))
  const next = up[0]
  const newest = rel[0]
  const desk = escalationsForPatient(s.escalations || [], patientId).filter(escActive)
  // Confirmed visits that still need preparation (derived readiness, soonest first).
  const todo = prepTodo(s, patientId, { today: TODAY })
  const nextReady = next ? readinessOf(next, s, { today: TODAY }) : null

  const quick = [
    { to: '/patient/find-care', icon: Stethoscope, l: L('Find care', 'ابحث عن رعاية') },
    { to: '/patient/book', icon: CalendarPlus, l: L('Book a visit', 'احجز موعدًا') },
    { to: '/patient/reports', icon: FileText, l: L('Reports', 'التقارير') },
    // Phase 4: the assistant already has the Ask tab / Ask MedMind shortcut and the card below, so this slot
    // goes to video visits instead of a fourth way into the same screen.
    { to: '/patient/teleconsult', icon: Video, l: L('Video visits', 'الزيارات المرئية') }
  ]

  return (
    <div className="page-enter p-home">
      {/* P-07: greeting + first name, 44 × 44 icon button (search opens Find care) */}
      <header className="greet">
        <div>
          <p className="greet-hi">{greeting(ar)}</p>
          <h1>{first}</h1>
        </div>
        <Link to="/patient/find-care" className="icon-btn" aria-label={L('Search', 'بحث')}><Search size={20} aria-hidden="true" /></Link>
      </header>

      <div className="p-home-grid">
        <div className="p-home-main">
          {next ? (
            /* P-07-R1: next appointment (or pending request) with date tile */
            <section className="focus-panel nv" data-testid="dash-next" data-daypart={dayPartOf(next.time) || 'none'} aria-label={next.status === 'Pending' ? L('Your requested appointment', 'موعدك المطلوب') : L('Your next appointment', 'موعدك القادم')}>
              {/* Phase 3B: the card takes the visit's part of day (decorative; the time is written below). */}
              <div className="dp-layers head" aria-hidden="true">
                {['none', 'morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={(dayPartOf(next.time) || 'none') === l ? 'on' : ''} />)}
              </div>
              <DaySky part={dayPartOf(next.time)} time={next.time} />
              <p className="fp-label">{next.status === 'Pending' ? L('Your requested appointment', 'موعدك المطلوب') : L('Your next appointment', 'موعدك القادم')}</p>
              <div className="fp-appt">
                <DateTile date={next.date} ar={ar} onDark month />
                <div style={{ display: 'grid', gap: 4, minWidth: 0 }}>
                  <p className="fp-doc">{apptTitle(next, ar)}</p>
                  <p className="fp-sub">{provName(s, next.providerId)}{next.branch ? ` · ${next.branch}` : ''}</p>
                  <p className="fp-time"><Clock size={16} aria-hidden="true" /><bdi className="tn">{next.time}</bdi> · {next.visit === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}<span className="nv-part">{dayPartMood(dayPartOf(next.time), ar)}</span></p>
                  {next.status === 'Pending' && (
                    <p className="fp-sub" data-testid="dash-next-pending"><Hourglass size={14} aria-hidden="true" /> {L('Requested — waiting for the front desk to confirm', 'مطلوب — بانتظار تأكيد مكتب الاستقبال')}</p>
                  )}
                  {hasPrepPage(nextReady) && nextReady.state !== READINESS.AWAITING && (
                    <p className="fp-sub" data-testid="dash-next-prep"><ReadinessChip r={nextReady} ar={ar} testid="dash-next-readiness" /></p>
                  )}
                </div>
              </div>
              <div className="row fp-actions">
                {hasPrepPage(nextReady) && PREP_OPEN.includes(nextReady.state)
                  ? <Btn variant="onfocus" to={prepareLink(next)} data-testid="dash-next-prepare">{L('Prepare for your visit', 'استعد لزيارتك')}</Btn>
                  : next.visit === 'Online' && next.status === 'Confirmed'
                    ? <Btn variant="onfocus" to={`/patient/teleconsult/room/${next.id}`}><Video size={18} aria-hidden="true" />{L('Waiting room', 'غرفة الانتظار')}</Btn>
                    : <Btn variant="onfocus" to={detailsLink(next)}>{next.status === 'Pending' ? L('Request details', 'تفاصيل الطلب') : L('Appointment details', 'تفاصيل الموعد')}</Btn>}
                <Btn variant="onfocus2" to="/patient/appointments">{L('Appointments', 'مواعيدي')}</Btn>
              </div>
            </section>
          ) : newest ? (
            /* P-07: newest released result */
            <section className="focus-panel" aria-label={L('New result', 'نتيجة جديدة')}>
              <p className="fp-label">{L('New result', 'نتيجة جديدة')}</p>
              <p className="fp-doc" style={{ fontSize: 24 }}>{newest.name}</p>
              <p className="fp-sub">{byId(providers, newest.providerId)?.name} · <bdi>{fmtDate(newest.date)}</bdi></p>
              <div className="row fp-actions">
                <Btn variant="onfocus" to={`/patient/reports/${newest.id}`}>{L('View result', 'عرض النتيجة')}</Btn>
                <Btn variant="onfocus2" to="/patient/book">{L('Book a visit', 'احجز موعدًا')}</Btn>
              </div>
            </section>
          ) : (
            <section className="card" data-testid="dash-empty">
              <EmptyState
                icon={<CalendarDays size={28} />}
                title={L('No upcoming appointments', 'لا توجد مواعيد قادمة')}
                text={L('Find a provider or book a visit — your requests and appointments appear here.', 'ابحث عن مقدم خدمة أو احجز موعدًا — تظهر طلباتك ومواعيدك هنا.')}
                action={<div className="row" style={{ justifyContent: 'center' }}><Btn to="/patient/book">{L('Book a visit', 'احجز موعدًا')}</Btn><Btn o to="/patient/find-care">{L('Find care', 'ابحث عن رعاية')}</Btn></div>}
              />
            </section>
          )}

          {/* Final phase: confirmed visits with preparation still open (GP §3.3.3 reminders, in-app only) */}
          {todo.length > 0 && (
            <section className="card prep-card" data-testid="dash-prepare" aria-labelledby="dash-prepare-h">
              <h2 id="dash-prepare-h" className="h-sec" style={{ fontSize: 16 }}>{L('Prepare for your visit', 'استعد لزيارتك')}</h2>
              {todo.slice(0, 2).map(({ a, r }) => (
                <Link key={a.id} to={prepareLink(a)} className="list-row" data-testid="dash-prepare-row">
                  <span className="lead" aria-hidden="true"><CalendarDays size={18} /></span>
                  <span className="body">
                    <b>{apptTitle(a, ar)} · <bdi>{fmtDate(a.date)} {a.time}</bdi></b>
                    <span><ReadinessChip r={r} ar={ar} testid="dash-prepare-chip" /></span>
                  </span>
                  <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
                </Link>
              ))}
              {todo.length > 2 && <Link to="/patient/appointments" className="helper">{ar ? `و${todo.length - 2} زيارات أخرى` : `and ${todo.length - 2} more`}</Link>}
            </section>
          )}

          {/* Requests the patient is waiting on: bookings for the front desk to confirm, and front-desk help requests (Phase 2A) */}
          {(pending.length > 0 || desk.length > 0) && (
            <section className="card" data-testid="dash-waiting" aria-label={L('Waiting on the front desk', 'بانتظار مكتب الاستقبال')} style={{ display: 'grid', gap: 10 }}>
              <h2 className="h-sec" style={{ fontSize: 16 }}>{L('Waiting on the front desk', 'بانتظار مكتب الاستقبال')}</h2>
              {pending.length > 0 && (
                <Link to="/patient/appointments?tab=requests" className="list-row" data-testid="dash-pending">
                  <span className="lead" aria-hidden="true"><Hourglass size={18} /></span>
                  <span className="body">
                    <b>{ar ? `${pending.length} ${pending.length === 1 ? 'طلب حجز' : 'طلبات حجز'} قيد الانتظار` : `${pending.length} booking ${pending.length === 1 ? 'request' : 'requests'} pending`}</b>
                    <span>{L('Not confirmed yet. The front desk confirms or contacts you.', 'لم تُؤكَّد بعد. يؤكدها مكتب الاستقبال أو يتواصل معك.')}</span>
                  </span>
                  <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
                </Link>
              )}
              {desk.map(e => (
                <Link key={e.id} to="/patient/assistant" className="list-row" data-testid="dash-escalation">
                  <span className="lead" aria-hidden="true"><Headset size={18} /></span>
                  <span className="body">
                    <b>{L('Front-desk request', 'طلب لمكتب الاستقبال')} <bdi>{e.ref}</bdi></b>
                    <span>{topicLabel(e.topic, s.lang)} · {e.providerName}</span>
                  </span>
                  <Badge className={ESC_BADGE[e.status]}>{escStatusLabel(e.status, s.lang)}</Badge>
                </Link>
              ))}
            </section>
          )}

          <nav className="quick" aria-label={L('Quick actions', 'إجراءات سريعة')}>
            {quick.map(q => (
              <Link key={q.to} to={q.to}>
                <span className="qi" aria-hidden="true"><q.icon size={24} strokeWidth={1.75} /></span>
                {q.l}
              </Link>
            ))}
          </nav>
        </div>

        <section className="flat-section" aria-label={L('Latest records', 'أحدث السجلات')}>
          <div className="section-head">
            <h2>{L('Latest records', 'أحدث السجلات')}</h2>
            <Link to="/patient/reports">{L('All', 'الكل')}</Link>
          </div>
          {rel.length === 0 && <p className="mu">{L('No released results yet.', 'لا توجد نتائج صادرة بعد.')}</p>}
          {rel.slice(0, 3).map(r => (
            <Link key={r.id} to={`/patient/reports/${r.id}`} className="list-row">
              <span className="lead" aria-hidden="true">{r.type === 'Laboratory' ? <FlaskConical size={20} /> : <FileText size={20} />}</span>
              <span className="body">
                <b>{r.name}</b>
                <span>{byId(providers, r.providerId)?.name} · <bdi>{fmtDate(r.date)}</bdi></span>
              </span>
              <ChevronRight size={18} className="chev" aria-hidden="true" />
            </Link>
          ))}
        </section>
      </div>

      <div className={'home-lower' + (up.length > 1 ? '' : ' solo')}>
        {up.length > 1 && (
          <section className="flat-section" aria-label={L('Coming up', 'القادم')}>
            <div className="section-head"><h2>{L('Coming up', 'القادم')}</h2><Link to="/patient/appointments">{L('All', 'الكل')}</Link></div>
            <ApptCards ar={ar} rows={up.slice(1, 5)} actions={a => {
              const r = readinessOf(a, s, { today: TODAY })
              if (hasPrepPage(r) && PREP_OPEN.includes(r.state)) return <Btn size="s" o to={prepareLink(a)}>{L('Prepare', 'استعد')}</Btn>
              return a.visit === 'Online' && a.status === 'Confirmed'
                ? <Btn size="s" o to={`/patient/teleconsult/room/${a.id}`}><Video size={16} aria-hidden="true" />{L('Join', 'انضم')}</Btn>
                : <Btn size="s" o to={detailsLink(a)}>{L('Details', 'التفاصيل')}</Btn>
            }} />
          </section>
        )}
        <section className="ask-card" aria-labelledby="ask-card-h" data-testid="home-ask">
          <div className="ask-card-top"><Ember size="l" /><span><h2 id="ask-card-h">{L('Ask MedMind', 'اسأل MedMind')}</h2><small>{L('Demo assistant · answers from your MedMind data', 'مساعد تجريبي · يجيب من بياناتك في MedMind')}</small></span></div>
          <div className="ask-card-qs">
            {[
              next && L('When is my next visit?', 'متى زيارتي القادمة؟'),
              rel.length > 0 && L('What does my latest report say?', 'ماذا يذكر تقريري الأخير؟'),
              L('Book an appointment', 'أريد حجز موعد جديد')
            ].filter(Boolean).map(q => (
              <Link key={q} to={`/patient/assistant?ask=${encodeURIComponent(q)}`} className="ask-q">{q}<ChevronRight size={16} className="dir-icon" aria-hidden="true" /></Link>
            ))}
          </div>
          <p className="ask-card-note">{L('It never diagnoses. For anything else it hands you to the front desk.', 'لا يشخّص أبدًا. لأي أمر آخر يحوّلك إلى مكتب الاستقبال.')}</p>
        </section>
      </div>
    </div>
  )
}

/* P-25 / P-26 / P-27 / P-28 · Appointments — Upcoming (confirmed), Requests (pending front-desk
   confirmation), Past, Cancelled. Details show the status history; reschedule reuses the booking
   availability (same doctor or same test and branch) and goes back to the front desk as a request;
   cancel / withdraw needs a reason. All on local demo data (GAP-01). */
const TABS = ['upcoming', 'requests', 'past', 'cancelled']

export function Appointments() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [params, setParams] = useSearchParams()
  const tab = TABS.includes(params.get('tab')) ? params.get('tab') : 'upcoming'
  const openId = params.get('open')
  const { patientId } = useCurrentUser()
  const groups = patientGroups(s.appointments, patientId, TODAY)
  const [cancel, setCancel] = useState(null)
  const [resched, setResched] = useState(null)
  const [msg, setMsg] = useState(null)
  const detail = openId ? s.appointments.find(a => a.id === openId && a.patientId === patientId) : null

  const setTab = t => { const p = new URLSearchParams(params); p.set('tab', t); p.delete('open'); setParams(p, { replace: true }) }
  const openDetail = a => { const p = new URLSearchParams(params); p.set('open', a.id); setParams(p, { replace: true }) }
  const closeDetail = () => { const p = new URLSearchParams(params); p.delete('open'); setParams(p, { replace: true }) }

  const LBL = {
    upcoming: L('Upcoming', 'القادمة'),
    requests: L('Requests', 'الطلبات'),
    past: L('Past', 'السابقة'),
    cancelled: L('Cancelled', 'الملغاة')
  }
  const EMPTY = {
    upcoming: [L('No confirmed appointments coming up', 'لا توجد مواعيد مؤكدة قادمة'), groups.requests.length ? L('Your pending requests are under Requests.', 'طلباتك قيد الانتظار في «الطلبات».') : L('Book a visit and the front desk confirms it.', 'احجز موعدًا ويؤكده مكتب الاستقبال.')],
    requests: [L('No requests waiting', 'لا توجد طلبات قيد الانتظار'), L('Booking requests you send appear here until the front desk confirms them.', 'تظهر طلبات الحجز هنا حتى يؤكدها مكتب الاستقبال.')],
    past: [L('No past appointments', 'لا توجد مواعيد سابقة'), ''],
    cancelled: [L('No cancelled appointments', 'لا توجد مواعيد ملغاة'), '']
  }

  const actionsFor = (a, inModal) => {
    const upcoming = canPatientCancel(a, TODAY)
    const r = readinessOf(a, s, { today: TODAY })
    return (
      <>
        {!inModal && <Btn size="s" o onClick={() => openDetail(a)}>{L('Details', 'التفاصيل')}</Btn>}
        {hasPrepPage(r) && r.state !== READINESS.AWAITING && (
          <Btn size="s" o={!PREP_OPEN.includes(r.state)} to={prepareLink(a)} data-testid="appt-prepare">{PREP_OPEN.includes(r.state) ? L('Prepare', 'استعد') : L('Preparation', 'التحضير')}</Btn>
        )}
        {a.visit === 'Online' && a.status === 'Confirmed' && a.date >= TODAY && (
          <Btn size="s" to={`/patient/teleconsult/room/${a.id}`}><Video size={16} aria-hidden="true" /><span>{L('Join', 'انضم')}</span></Btn>
        )}
        {canPatientReschedule(a, TODAY) && (
          <Btn size="s" o onClick={() => { closeDetail(); setResched(a) }}>{L('Reschedule…', 'تغيير الموعد…')}</Btn>
        )}
        {upcoming && (
          <Btn o size="s" variant="danger" onClick={() => { closeDetail(); setCancel(a) }}>
            {a.status === 'Pending' ? L('Withdraw…', 'سحب الطلب…') : L('Cancel…', 'إلغاء…')}
          </Btn>
        )}
      </>
    )
  }

  return (
    <Page
      title={L('Appointments', 'مواعيدي')}
      actions={<Btn to="/patient/book"><CalendarPlus size={18} aria-hidden="true" /><span>{L('Book a visit', 'احجز موعدًا')}</span></Btn>}
    >
      {msg && (
        <Notice type={msg.type} title={msg.title}>
          {msg.text} <button type="button" className="btn ghost s" onClick={() => setMsg(null)}>{L('Dismiss', 'إخفاء')}</button>
        </Notice>
      )}

      <Segmented
        label={L('Appointments', 'المواعيد')}
        style={{ maxWidth: 640 }}
        options={TABS.map(k => ({ id: k, label: `${LBL[k]} ${groups[k].length}` }))}
        value={tab}
        onChange={setTab}
      />

      {tab === 'requests' && groups.requests.length > 0 && (
        <p className="helper"><Info size={14} aria-hidden="true" /> {L('These are requests, not confirmed appointments. The front desk confirms the time or contacts you.', 'هذه طلبات وليست مواعيد مؤكدة. يؤكد مكتب الاستقبال الموعد أو يتواصل معك.')}</p>
      )}

      {groups[tab].length === 0 ? (
        <div className="card" data-testid="appt-empty">
          <EmptyState compact title={EMPTY[tab][0]} text={EMPTY[tab][1] || undefined}
            action={tab === 'upcoming' || tab === 'requests'
              ? <div className="row" style={{ justifyContent: 'center' }}>
                  {tab === 'upcoming' && groups.requests.length > 0 && <Btn o size="s" onClick={() => setTab('requests')}>{L('View requests', 'عرض الطلبات')}</Btn>}
                  <Btn o size="s" to="/patient/book">{L('Book a visit', 'احجز موعدًا')}</Btn>
                </div>
              : null} />
        </div>
      ) : (
        <ApptCards ar={ar} rows={groups[tab]} actions={a => actionsFor(a, false)} extra={a => {
          const r = readinessOf(a, s, { today: TODAY })
          return hasPrepPage(r) && r.state !== READINESS.AWAITING ? <p className="ac-sub" data-testid="appt-readiness"><ReadinessChip r={r} ar={ar} testid="appt-readiness-chip" /></p> : null
        }} />
      )}

      <ScopeNote gap="GAP-01" title={L('Changing a booking', 'تعديل الحجز')}>
        {L(
          'In V1 the backend answers patient cancel and reschedule with a front-desk handoff. This demo applies them to local sample data so the flow can be reviewed: a new time goes back to the front desk as a request, and nothing is sent to the provider.',
          'في الإصدار الأول يرد الخادم على إلغاء المريض أو تغيير موعده بالتحويل إلى مكتب الاستقبال. يطبقها هذا العرض على البيانات التجريبية المحلية لمراجعة التدفق: يعود الموعد الجديد إلى مكتب الاستقبال كطلب، ولا يُرسل شيء إلى مقدم الخدمة.'
        )}
      </ScopeNote>

      {detail && <ApptDetails a={detail} ar={ar} s={s} onClose={closeDetail} actions={actionsFor(detail, true)} />}

      {cancel && (
        <CancelDialog
          a={cancel}
          ar={ar}
          onClose={() => setCancel(null)}
          onDone={(a, reason) => {
            const res = s.cancelAppointment(a.id, reason)
            if (!res.ok) return res
            setCancel(null)
            const pend = a.status === 'Pending'
            setMsg({
              type: 'success',
              title: pend ? L('Request withdrawn', 'تم سحب الطلب') : L('Appointment cancelled', 'تم إلغاء الموعد'),
              text: L(`${a.id} · ${fmtDate(a.date)} ${a.time} is now under Cancelled and the time is free again in this demo. No message is sent to the provider.`, `${a.id} · ${fmtDate(a.date)} ${a.time} أصبح ضمن «الملغاة» وأصبح الوقت متاحًا في هذا العرض. لا تُرسل رسالة إلى مقدم الخدمة.`)
            })
            return res
          }}
        />
      )}

      {resched && (
        <RescheduleDialog
          a={resched}
          ar={ar}
          s={s}
          onClose={() => setResched(null)}
          onDone={(a, date, time) => {
            const res = s.requestReschedule(a.id, date, time)
            if (!res.ok) return res
            setResched(null)
            setParams(new URLSearchParams({ tab: 'requests' }), { replace: true })
            setMsg({
              type: 'success',
              title: L('New time requested', 'تم طلب موعد جديد'),
              text: L(`${a.id}: ${fmtDate(a.date)} ${a.time} → ${fmtDate(date)} ${time}. It is Pending until the front desk confirms it.`, `${a.id}: ${fmtDate(a.date)} ${a.time} ← ${fmtDate(date)} ${time}. الحالة «قيد الانتظار» حتى يؤكدها مكتب الاستقبال.`)
            })
            return res
          }}
        />
      )}
    </Page>
  )
}

/* P-26 · Appointment details with status history. */
function ApptDetails({ a, ar, s, onClose, actions }) {
  const L = (en, x) => (ar ? x : en)
  // Front-desk cancellations use the staff reason codes (F-11, Phase 2B.2); the staff note stays internal.
  const byDesk = a.cancelledBy === 'front-desk'
  const reason = (byDesk ? STAFF_CANCEL_REASONS : CANCEL_REASONS).find(r => r.id === a.cancelReason)
  return (
    <Modal title={L('Appointment details', 'تفاصيل الموعد')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <div style={{ display: 'grid', gap: 14 }} data-testid="appt-details">
        <dl className="kv" style={{ margin: 0 }}>
          <div><dt>{L('Reference', 'المرجع')}</dt><dd><bdi>{a.id}</bdi></dd></div>
          <div><dt>{L('Status', 'الحالة')}</dt><dd className="text"><Badge tone={tone(a.status)}>{statusText(a.status, ar)}</Badge></dd></div>
          <div><dt>{isLabAppt(a) ? L('Test', 'التحليل') : L('Doctor', 'الطبيب')}</dt><dd className="text">{apptTitle(a, ar)}</dd></div>
          <div><dt>{L('Provider', 'مقدم الخدمة')}</dt><dd className="text">{provName(s, a.providerId)}{a.branch ? ` · ${a.branch}` : ''}</dd></div>
          <div><dt>{L('Visit type', 'نوع الزيارة')}</dt><dd className="text">{a.visit === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}</dd></div>
          <div><dt>{L('Date & time', 'التاريخ والوقت')}</dt><dd><bdi>{fmtDate(a.date)} · {a.time} ({fmt12(a.time)})</bdi></dd></div>
          {a.rescheduledFrom && <div><dt>{L('Previous time', 'الموعد السابق')}</dt><dd><bdi>{fmtDate(a.rescheduledFrom.date)} · {a.rescheduledFrom.time}</bdi></dd></div>}
          {reason && <div><dt>{L('Cancellation reason', 'سبب الإلغاء')}</dt><dd className="text">{ar ? reason.ar : reason.en}{byDesk ? ` · ${L('cancelled by the front desk', 'ألغاه مكتب الاستقبال')}` : ''}</dd></div>}
        </dl>
        {a.status === 'Pending' && (
          <Notice>{L('Not confirmed yet. The front desk confirms this time or contacts you. No reminder or notification is sent from this prototype.', 'لم يُؤكَّد بعد. يؤكد مكتب الاستقبال هذا الموعد أو يتواصل معك. لا يُرسل تذكير أو إشعار من هذا النموذج.')}</Notice>
        )}
        {a.visit === 'Online' && a.status === 'Pending' && (
          <p className="helper">{L('The online waiting room opens once the front desk confirms.', 'تُفتح غرفة الانتظار عن بُعد بعد تأكيد مكتب الاستقبال.')}</p>
        )}
        <ApptPrepSection a={a} s={s} ar={ar} />
        {(a.history || []).length > 0 && (
          <div>
            <h3 style={{ fontSize: 14, margin: '0 0 6px' }}>{L('History', 'السجل')}</h3>
            <ol style={{ margin: 0, paddingInlineStart: 18, display: 'grid', gap: 4, fontSize: 13 }}>
              {a.history.map((h, i) => (
                <li key={i}><b>{statusText(h.status, ar)}</b> · <bdi className="mono tn">{String(h.at).slice(0, 16).replace('T', ' ')}</bdi> · {h.by}{h.note ? ` — ${h.note}` : ''}</li>
              ))}
            </ol>
          </div>
        )}
        <div className="row">{actions}</div>
      </div>
    </Modal>
  )
}

/* Final phase · preparation inside the appointment details (GP §3.3.3): readiness and a link for a confirmed visit;
   for a request, what the provider will ask after confirmation; for a cancelled paid visit, that nothing is refunded
   automatically. Seeded and walk-in visits have no preparation record and show nothing extra. */
function ApptPrepSection({ a, s, ar }) {
  const L = (en, x) => (ar ? x : en)
  const r = readinessOf(a, s, { today: TODAY })
  if (a.status === 'Pending' && !r.prep) {
    const org = mergeOrgs(providers, s).find(o => o.id === a.providerId)
    return <PolicyPreview plan={planFor(a, org, doctors)} ar={ar} lab={isLabAppt(a)} testid="details-policy" />
  }
  if (!r.prep) return null
  const after = paymentAfterChange(a, s.payments)
  return (
    <div className="notice" style={{ display: 'grid', gap: 8 }} data-testid="details-prep">
      <span className="n-title">{L('Visit preparation', 'التحضير للزيارة')}</span>
      <span><ReadinessChip r={r} ar={ar} testid="details-readiness" /></span>
      {r.state === READINESS.AWAITING && <span>{L('Your completed steps are kept while the front desk confirms the new time.', 'تبقى خطواتك المكتملة محفوظة حتى يؤكد مكتب الاستقبال الموعد الجديد.')}</span>}
      {after === 'paid-before-cancellation' && <span data-testid="details-refund-note">{L('You paid in advance (simulation). MedMind does not refund automatically — refunds are decided by the provider.', 'دفعت مسبقًا (محاكاة). لا يسترد MedMind المبالغ تلقائيًا — يقرر مقدم الخدمة الاسترداد.')}</span>}
      {after === 'paid-kept-after-reschedule' && <span>{L('Your advance payment (simulation) stays with this booking — nothing is paid twice.', 'يبقى دفعك المسبق (محاكاة) مع هذا الحجز — لا يُدفع شيء مرتين.')}</span>}
      {r.state !== READINESS.CLOSED && r.state !== READINESS.NONE && (
        <span><Link to={prepareLink(a)} data-testid="details-prepare-link">{L('Open “Prepare for your visit”', 'افتح «استعد لزيارتك»')}</Link></span>
      )}
    </div>
  )
}

/* P-27 · Cancel / withdraw — explicit confirmation with a required reason. */
function CancelDialog({ a, ar, onClose, onDone }) {
  const L = (en, x) => (ar ? x : en)
  const [reason, setReason] = useState('')
  const [err, setErr] = useState('')
  const pend = a.status === 'Pending'
  const go = () => {
    if (!reason) { setErr(L('Choose a reason to continue.', 'اختر سببًا للمتابعة.')); return }
    const res = onDone(a, reason)
    if (res && !res.ok) setErr(L('This booking can no longer be changed here. Contact the front desk.', 'لم يعد بالإمكان تعديل هذا الحجز هنا. تواصل مع مكتب الاستقبال.'))
  }
  return (
    <Modal title={pend ? L('Withdraw this request?', 'سحب هذا الطلب؟') : L('Cancel this appointment?', 'إلغاء هذا الموعد؟')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <p className="mu" style={{ fontSize: 14.5, lineHeight: 1.65 }}>
        {apptTitle(a, ar)} · <bdi>{fmtDate(a.date)} {a.time}</bdi>. {L('The time is released for other patients in this demo.', 'يُتاح الوقت لمرضى آخرين في هذا العرض.')}
      </p>
      <label>
        {L('Reason', 'السبب')}
        <select value={reason} onChange={e => { setReason(e.target.value); setErr('') }} aria-invalid={!!err} aria-describedby={err ? 'cancel-err' : undefined}>
          <option value="">{L('Choose a reason', 'اختر السبب')}</option>
          {CANCEL_REASONS.map(r => <option key={r.id} value={r.id}>{ar ? r.ar : r.en}</option>)}
        </select>
      </label>
      {err && <p className="field-err" id="cancel-err" role="alert">{err}</p>}
      <div className="dialog-actions">
        <Btn o onClick={onClose}>{pend ? L('Keep request', 'الإبقاء على الطلب') : L('Keep appointment', 'الإبقاء على الموعد')}</Btn>
        <Btn variant="danger" onClick={go}>{pend ? L('Withdraw request', 'سحب الطلب') : L('Cancel appointment', 'إلغاء الموعد')}</Btn>
      </div>
    </Modal>
  )
}

/* P-28 · Reschedule — same doctor (or same test and branch), availability from the booking service;
   the current slot is shown but cannot be re-picked as "new". */
function RescheduleDialog({ a, ar, s, onClose, onDone }) {
  const L = (en, x) => (ar ? x : en)
  const [date, setDate] = useState(a.date)
  const [time, setTime] = useState('')
  const [err, setErr] = useState('')
  const all = mergeOrgs(providers, s)
  const getSlots = d => slotsFor(s, targetOf(a), d, { today: TODAY, now: nowTime(), providers: all, ignoreId: a.id })
  const go = () => {
    if (!time) return
    if (date === a.date && time === a.time) { setErr(L('That is your current time. Choose a different one.', 'هذا هو موعدك الحالي. اختر وقتًا مختلفًا.')); return }
    const res = onDone(a, date, time)
    if (res && !res.ok) {
      setTime('')
      setErr(res.error === 'patient-conflict'
        ? L(`You already have a booking at that time (${res.existing?.id}). Choose another time.`, `لديك حجز آخر في ذلك الوقت (${res.existing?.id}). اختر وقتًا آخر.`)
        : L('That time is no longer available. Choose another time.', 'لم يعد ذلك الوقت متاحًا. اختر وقتًا آخر.'))
    }
  }
  return (
    <Modal wide title={L('Choose a new time', 'اختر موعدًا جديدًا')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <div style={{ display: 'grid', gap: 12 }} data-testid="reschedule">
        <p className="mu" style={{ margin: 0 }}>
          {L('Current', 'الحالي')}: <bdi>{fmtDate(a.date)} · {a.time}</bdi>
          {date && time ? <> → <b>{L('New', 'الجديد')}: <bdi>{fmtDate(date)} · {time}</bdi></b></> : null}
        </p>
        {err && <p className="field-err" role="alert">{err}</p>}
        <TimePicker
          ar={ar}
          today={TODAY}
          title={L('Choose a new time', 'اختر موعدًا جديدًا')}
          subtitle={`${apptTitle(a, ar)} · ${provName(s, a.providerId)}`}
          branch={a.branch}
          getSlots={getSlots}
          targetKey={a.id}
          date={date}
          time={time}
          onDate={d => { setDate(d || ''); setTime(''); setErr('') }}
          onTime={t => { setTime(t); setErr('') }}
          onBack={onClose}
          onContinue={go}
          continueLabel={L('Request this time', 'اطلب هذا الموعد')}
          emptyAction={<Btn o size="s" onClick={onClose}>{L('Keep current time', 'الإبقاء على الموعد الحالي')}</Btn>}
        />
        <p className="helper">{L('The new time goes to the front desk as a request (Pending) until they confirm it.', 'يذهب الموعد الجديد إلى مكتب الاستقبال كطلب (قيد الانتظار) حتى يؤكده.')}</p>
      </div>
    </Modal>
  )
}

export function Assistant() {
  const s = useDemo()
  return (
    <Page
      title={s.lang === 'ar' ? 'المساعد الذكي' : 'AI assistant'}
      sub={s.lang === 'ar' ? 'محادثة تجريبية بالعربية والإنجليزية تعتمد على سجلاتك التجريبية ودليل مقدمي الخدمة. نموذج أولي خارج نطاق الإصدار الأول.' : 'Prototype chat in Arabic and English, using your demo records and the sample provider directory. Outside V1 scope.'}
    >
      {/* Phase 3B: the V1-scope and safety notes are consolidated into one limits line inside the workspace. */}
      <AIChatInterface />
    </Page>
  )
}

export function Messages() {
  const s = useDemo()
  return (
    <Page title={s.lang === 'ar' ? 'الرسائل' : 'Messages'}>
      <div className="card">
        <EmptyState
          icon={<MessageCircle size={28} />}
          title={s.lang === 'ar' ? 'المراسلة مع فريق الرعاية غير متاحة بعد' : 'Care-team messaging isn’t available yet'}
          text={s.lang === 'ar' ? 'الرسائل إلى طبيبك ليست جزءًا من هذا الإصدار، لذلك لا يمكن إرسال شيء من هنا. لأسئلة عن زيارة، تواصل مع مكتب استقبال مقدم الخدمة.' : 'Messages to your doctor are not part of this release, so nothing can be sent from here. For questions about a visit, contact the provider’s front desk.'}
          action={<Btn o to="/patient/appointments">{s.lang === 'ar' ? 'عرض المواعيد' : 'View appointments'}</Btn>}
        />
      </div>
    </Page>
  )
}
